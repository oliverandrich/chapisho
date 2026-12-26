// SPDX-License-Identifier: AGPL-3.0-or-later
// Opens the dialog of the media page for an image of the text.
// It saves at once, since the name, the description and the credit belong to the image.
import { csrfToken, data, request } from "./data.mjs";
import { button, el, gettext } from "./dom.mjs";
import { imageData, learn } from "./images.mjs";

const dialog = document.querySelector("#image");
const place = dialog.querySelector("[data-content]");
const problem = dialog.querySelector("[data-problem]");
let onEdited = () => {};
// The image that somebody asked for last. An answer about another one comes too late.
let wanted = 0;

/** Let `callback` run after a change of an image. */
export function whenEdited(callback) {
    onEdited = callback;
}

/** Show the form that the page of an image holds. */
function show(html) {
    const page = new DOMParser().parseFromString(html, "text/html");
    place.replaceChildren(page.querySelector("#image-details"));
    // Another page must not replace the text.
    for (const link of place.querySelectorAll("a")) link.target = "_blank";
}

async function open(number) {
    wanted = number;
    try {
        const response = await request(`${data.urls.details}${number}/`);
        const html = await response.text();
        if (number !== wanted) return;

        show(html);
    } catch ({ status }) {
        if (number !== wanted) return;

        const message =
            status === 404
                ? gettext("This image no longer exists.")
                : gettext("The server does not answer. Please try again in a moment.");
        place.replaceChildren(el("p", { className: "error-message", role: "alert" }, message));
    }
    problem.hidden = true;
    if (!dialog.open) dialog.showModal();
}

place.addEventListener("submit", async (event) => {
    event.preventDefault();
    const form = event.target;
    const number = wanted;
    const body = new FormData(form);
    // A login in another tab has changed the token.
    body.set("csrfmiddlewaretoken", csrfToken());
    problem.hidden = true;
    try {
        const headers = { Accept: "application/json" };
        const response = await request(form.action, { method: "POST", body, headers });
        if (response.headers.get("Content-Type").startsWith("application/json")) {
            learn(number, await response.json());
            onEdited();
            if (form.isConnected) dialog.close();
        } else {
            const html = await response.text();
            if (form.isConnected) show(html);
        }
    } catch {
        if (form.isConnected) problem.hidden = false;
    }
});

/** Bring a button up to date: `number` is its image, or 0. A dot stands for a missing description. */
export function syncDetails(control, number) {
    const image = imageData(number);
    const isUndescribed = Boolean(image) && !image.alt;
    control.dataset.number = number;
    control.hidden = !image || Boolean(image.missing || image.isFixed);
    control.toggleAttribute("data-undescribed", isUndescribed);
    control.title = isUndescribed
        ? `${gettext("Image details")} (${gettext("no description yet")})`
        : gettext("Image details");
    control.setAttribute("aria-label", control.title);
}

const openOwn = ({ currentTarget }) => open(Number(currentTarget.dataset.number));

/** A button for the details of an image, which syncDetails() names. */
export const detailsButton = (content, className) =>
    button(gettext("Image details"), content, openOwn, {
        className: `details-button ${className}`,
    });

/** The same for a button of the template. */
export const mountDetails = (control) => control.addEventListener("click", openOwn);
