// SPDX-License-Identifier: AGPL-3.0-or-later
// Sends a form marked with data-saves-itself as soon as somebody changes a switch or a choice in it.
import { sendingOnce, whenLoaded } from "./send_once.mjs";

const FORM = "form[data-saves-itself]";
const send = sendingOnce(FORM);

document.addEventListener("change", ({ target }) => {
    const form = target.closest(FORM);
    if (form) send(form);
});

// After a lost connection, the form shows what is stored.
document.addEventListener("htmx:error", ({ detail }) => {
    const form = detail.ctx?.sourceElement;
    if (form?.matches?.(FORM)) form.reset();
});

whenLoaded(() => {
    for (const form of document.querySelectorAll(FORM)) {
        const inputs = [...form.querySelectorAll("input")];
        if (inputs.some((input) => input.checked !== input.defaultChecked)) send(form);
    }
});
