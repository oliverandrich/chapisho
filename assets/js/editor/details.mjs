// SPDX-License-Identifier: AGPL-3.0-or-later
// Opens the dialog of the media page for an image of the text.
// It saves at once, since the name, the description and the credit belong to the image.
import { csrfToken, data, request } from "./data.mjs";
import { button, el, gettext, icon } from "./dom.mjs";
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

/** Bring a button and its label up to date: `number` is their image, or 0. */
export function syncDetails([control, label], number) {
    const image = imageData(number);
    control.dataset.number = number;
    control.hidden = !image || Boolean(image.missing || image.isFixed);
    label.hidden = control.hidden || Boolean(image.alt);
}

/** Let both open the dialog of their image. */
export function mountDetails([control, label]) {
    control.addEventListener("click", () => open(Number(control.dataset.number)));
    label.addEventListener("click", () => {
        // The dialog gives the focus back, and the label is gone once the image has a description.
        control.focus();
        control.click();
    });
}

/** A button for the details of an image, and the label on an image that nobody has described. */
export function detailsButtons(className) {
    const text = gettext("Alt text missing");
    const controls = [
        button(gettext("Image details"), icon("pencil"), null, { className }),
        button(text, text, null, { className: "missing-label" }),
    ];
    mountDetails(controls);
    return controls;
}
