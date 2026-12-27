// SPDX-License-Identifier: AGPL-3.0-or-later
// Marks an area whose file input takes a dropped file, while somebody drags one over it. Beside
// the area, the browser would leave the page and open the file.
// The listeners sit on the document, since htmx swaps the page without loading it again.
import { hasFile } from "./files.mjs";

const AREA = "[data-drop-area]";

function mark(area) {
    for (const each of document.querySelectorAll(AREA)) {
        each.toggleAttribute("data-over", each === area);
    }
}

document.addEventListener("dragover", (event) => {
    if (!document.querySelector(AREA) || !hasFile(event)) return;

    const field = event.target.closest?.(`${AREA} input[type=file]`);
    mark(field?.closest(AREA));
    if (field) return;

    event.preventDefault();
    event.dataTransfer.dropEffect = "none";
});

for (const name of ["dragleave", "drop"]) document.addEventListener(name, () => mark(null));
