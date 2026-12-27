// SPDX-License-Identifier: AGPL-3.0-or-later
// Sends the picture of _round_picture.html as soon as somebody chooses or drops it.
// The listeners sit on the document, since htmx swaps the page without loading it again.
import { droppedFile, hasFile } from "./files.mjs";

const PLACE = "[data-round-picture]";
const isPresent = () => document.querySelector(PLACE) !== null;
const placeOf = ({ target }) => target.closest?.(PLACE);
const mark = (place) => {
    for (const each of document.querySelectorAll(PLACE)) {
        each.toggleAttribute("data-over", each === place);
    }
};

document.addEventListener("change", (event) => {
    const { target } = event;
    if (!target.matches(`${PLACE} input[type=file]`) || !target.files.length) return;

    placeOf(event).setAttribute("aria-busy", "true");
    target.form.requestSubmit();
});

// The answer replaces the place, so a second choice or a removal waits for it.
document.addEventListener("click", (event) => {
    if (placeOf(event)?.ariaBusy === "true") event.preventDefault();
});

document.addEventListener("dragover", (event) => {
    if (!isPresent() || !hasFile(event)) return;

    // Beside the circle too, the browser would leave the page and open the file.
    event.preventDefault();
    const place = placeOf(event);
    event.dataTransfer.dropEffect = place ? "copy" : "none";
    mark(place);
});

document.addEventListener("dragleave", () => mark(null));

document.addEventListener("drop", (event) => {
    if (!isPresent() || !hasFile(event)) return;

    event.preventDefault();
    mark(null);
    const place = placeOf(event);
    const chosen = droppedFile(event);
    if (!place || !chosen || place.ariaBusy === "true") return;

    // The field takes one file, and somebody may drop several.
    const single = new DataTransfer();
    single.items.add(chosen);
    const field = place.querySelector("input[type=file]");
    field.files = single.files;
    field.dispatchEvent(new Event("change", { bubbles: true }));
});

document.addEventListener("htmx:finally:request", ({ detail }) => {
    // After a lost connection the page stays, and the same file must count as a change.
    const place = detail.ctx.sourceElement?.closest?.(PLACE);
    if (!place) return;

    place.removeAttribute("aria-busy");
    place.querySelector("input[type=file]").value = "";
});

// After the swap, htmx names the new section as the source and not the form.
let isSent = false;
document.addEventListener("htmx:before:swap", ({ detail }) => {
    isSent = Boolean(detail.ctx.sourceElement?.closest?.(PLACE));
});
document.addEventListener("htmx:after:swap", () => {
    // The button that removes the picture goes with it, and the focus would be lost.
    if (isSent && document.activeElement === document.body) {
        document.querySelector(`${PLACE} input[type=file]`)?.focus({ preventScroll: true });
    }
    isSent = false;
});
