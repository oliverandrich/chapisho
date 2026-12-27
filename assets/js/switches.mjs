// SPDX-License-Identifier: AGPL-3.0-or-later
// Sends a form marked with data-saves-itself as soon as somebody changes a switch or a choice in it.
// The listeners sit on the document, since htmx swaps the page without loading it again.
const FORM = "form[data-saves-itself]";

function send(form) {
    if (form.ariaBusy === "true") return;

    form.setAttribute("aria-busy", "true");
    form.requestSubmit();
}

document.addEventListener("change", ({ target }) => {
    const form = target.closest(FORM);
    if (form) send(form);
});

// Two requests at once could be stored in the wrong order. The answer replaces the form, so the
// next change waits for it. Keys arrive as clicks too.
document.addEventListener("click", (event) => {
    if (event.target.closest?.(FORM)?.ariaBusy === "true") event.preventDefault();
});

document.addEventListener("htmx:finally:request", ({ detail }) => {
    const form = detail.ctx.sourceElement;
    if (form?.matches?.(FORM)) form.removeAttribute("aria-busy");
});

// After a lost connection, the form shows what is stored.
document.addEventListener("htmx:error", ({ detail }) => {
    const form = detail.ctx?.sourceElement;
    if (form?.matches?.(FORM)) form.reset();
});

// On a slow connection, somebody may click before this module is there. Until the page is loaded,
// htmx may not have started, and the browser would replace the whole page.
function sendChanged() {
    for (const form of document.querySelectorAll(FORM)) {
        const inputs = [...form.querySelectorAll("input")];
        if (inputs.some((input) => input.checked !== input.defaultChecked)) send(form);
    }
}
if (document.readyState === "complete") sendChanged();
else window.addEventListener("load", sendChanged);
