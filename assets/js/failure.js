// SPDX-License-Identifier: AGPL-3.0-or-later
// Tells that a request of the studio got no usable answer. htmx only sends an event for it.
// The message is the <template id="failure"> of studio/base.html. Pages without it stay as htmx has them.
const clear = () => document.querySelector("[data-failure]")?.remove();

function report(source) {
    const template = document.getElementById("failure");
    if (!template) return;

    // These forms save each change at once, so they must show what is stored.
    source.closest("form[hx-trigger^=change]")?.reset();
    clear();
    const message = template.content.cloneNode(true);
    // A dialog covers the messages of the page.
    const content = source.closest("dialog")?.querySelector("[data-content]");
    if (content) content.before(message);
    else document.getElementById("messages").prepend(message);
}

document.addEventListener("htmx:before:request", clear);

// The connection failed, or the answer took too long.
document.addEventListener("htmx:error", ({ detail: { ctx } }) => {
    if (ctx) report(ctx.sourceElement);
});

// The server failed. Its page would replace the one with somebody's texts.
document.addEventListener("htmx:before:swap", (event) => {
    const { response, sourceElement } = event.detail.ctx;
    if (response.status < 500 || !document.getElementById("failure")) return;

    event.preventDefault();
    // select.js would load the page anew.
    event.stopImmediatePropagation();
    report(sourceElement);
});
