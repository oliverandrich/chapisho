// SPDX-License-Identifier: AGPL-3.0-or-later
// The dialog that offers the images of the media page.
import { data } from "./data.mjs";
import { gettext } from "./dom.mjs";
import { learn } from "./images.mjs";

const dialog = document.querySelector("#picker");
const search = dialog.querySelector("input[type=search]");
const list = dialog.querySelector("[data-images]");
const problem = dialog.querySelector("[data-problem]");
const several = dialog.querySelector("[data-several]");
const insert = dialog.querySelector("[data-insert]");

const home = dialog.parentElement;
// The numbers of the chosen images, in the order of the clicks.
let chosen = [];
let options = {};
let query = new URLSearchParams();
let request = null;
let pause;

/**
 * Let somebody choose images. `picked` gets their numbers, and runs only for a choice.
 *
 * `isSeveral` allows more than one. `refusal` returns why an image of this size does not fit, or nothing.
 */
export function pickImages(picked, { isSeveral = false, refusal = () => "" } = {}) {
    options = { picked, isSeveral, refusal };
    chosen = [];
    several.hidden = !isSeveral;
    search.value = "";
    list.replaceChildren();
    // A dialog outside an open panel would close it.
    (document.querySelector("[popover]:popover-open") ?? home).append(dialog);
    dialog.showModal();
    // On a phone, the keyboard would cover the images.
    if (matchMedia("(pointer: fine)").matches) search.focus();
    load(new URLSearchParams());
}

async function load(wanted) {
    query = wanted;
    request?.abort();
    request = new AbortController();
    const { signal } = request;
    list.setAttribute("aria-busy", "true");
    problem.textContent = "";
    try {
        const response = await fetch(`${data.urls.media}?${query}`, { signal });
        // Without a session, the answer is the page to sign in.
        if (!response.ok || response.redirected) throw new Error(String(response.status));

        const page = new DOMParser().parseFromString(await response.text(), "text/html");
        list.replaceChildren(...page.body.children);
        list.scrollTop = 0;
        mark();
    } catch {
        // Another request took over.
        if (signal.aborted) return;

        problem.textContent = gettext("The server does not answer. Please try again in a moment.");
    }
    list.removeAttribute("aria-busy");
}

function mark() {
    for (const tile of list.querySelectorAll("[data-image]")) {
        const reason = options.refusal(sizeOf(tile));
        tile.disabled = Boolean(reason);
        if (reason) tile.title = reason;
        if (!options.isSeveral) continue;

        const place = chosen.indexOf(Number(tile.dataset.image));
        tile.setAttribute("aria-pressed", String(place >= 0));
        tile.querySelector("[data-place]").textContent = place >= 0 ? place + 1 : "";
    }
    insert.textContent = `${gettext("Insert")} (${chosen.length})`;
    insert.disabled = !chosen.length;
}

const sizeOf = ({ dataset }) => ({
    width: Number(dataset.width),
    height: Number(dataset.height),
});

function finish() {
    dialog.close();
    options.picked(chosen);
}

list.addEventListener("click", (event) => {
    const link = event.target.closest("a");
    if (link) {
        // The links of the folders and pages hold the query for the next list.
        event.preventDefault();
        load(new URL(link.href).searchParams);
        return;
    }

    const tile = event.target.closest("[data-image]");
    if (!tile) return;

    const number = Number(tile.dataset.image);
    learn(number, { src: tile.dataset.src, alt: tile.dataset.alt, ...sizeOf(tile) });
    if (options.isSeveral) {
        chosen = chosen.includes(number)
            ? chosen.filter((other) => other !== number)
            : [...chosen, number];
        mark();
    } else {
        chosen = [number];
        finish();
    }
});

search.addEventListener("input", () => {
    clearTimeout(pause);
    pause = setTimeout(() => {
        const wanted = new URLSearchParams(query);
        wanted.delete("page");
        wanted.set("q", search.value);
        load(wanted);
    }, 250);
});
insert.addEventListener("click", finish);
dialog.querySelector("[data-close]").addEventListener("click", () => dialog.close());
// A click beside the dialog hits its backdrop.
dialog.addEventListener("click", (event) => {
    if (event.target === dialog) dialog.close();
});
dialog.addEventListener("close", () => {
    clearTimeout(pause);
    request?.abort();
});
