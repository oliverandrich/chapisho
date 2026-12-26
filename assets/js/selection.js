// SPDX-License-Identifier: AGPL-3.0-or-later
// Selects rows of a list for the form in _selection.html. CSS shows that form while a box is checked.
// The listeners sit on the document, since htmx swaps the page without loading it again.
const boxes = () => [...document.querySelectorAll("input[form=selection]")];
const isBox = (element) => element.matches?.("input[form=selection]");
let last = null,
    kept = new Set();

/** Shows how many rows are selected, and how many of them can be deleted. */
function count() {
    const form = document.getElementById("selection");
    if (!form) return;

    const selected = boxes().filter((box) => box.checked);
    const deletable = selected.filter((box) => box.dataset.stays === undefined);
    for (const [name, { length }] of Object.entries({ selected, deletable }))
        for (const element of form.querySelectorAll(`[data-count=${name}]`))
            element.textContent = length;
    for (const button of form.querySelectorAll("[data-delete]")) button.disabled = !deletable.length;
}

document.addEventListener("click", ({ target, shiftKey }) => {
    const all = boxes();
    if (isBox(target)) {
        const [from, to] = [all.indexOf(last), all.indexOf(target)].sort((a, b) => a - b);
        if (shiftKey && from >= 0)
            for (const box of all.slice(from, to + 1)) box.checked = target.checked;
        last = target;
    } else if (target.closest("[data-select]")) {
        const isAll = target.closest("[data-select]").dataset.select === "all";
        for (const box of all) box.checked = isAll;
    } else {
        return;
    }
    count();
});

// Shift would also mark the text between the two boxes.
document.addEventListener("mousedown", (event) => {
    if (event.shiftKey && isBox(event.target)) event.preventDefault();
});

// Enter on a box would press the first button of the form, such as the one that deletes.
document.addEventListener("keydown", (event) => {
    const { key, target } = event;
    const field = key === "Enter" && target.closest("#selection [data-enter]");
    if (key === "Enter" && isBox(target)) event.preventDefault();
    // Enter in a field belongs to the button beside it.
    if (field && target.matches("input") && !event.isComposing) {
        event.preventDefault();
        field.querySelector("button").click();
    }
});

// A morph may reuse the box of one row for another row, which nobody selected.
document.addEventListener("htmx:before:swap", () => {
    kept = new Set(boxes().flatMap((box) => (box.checked ? [box.value] : [])));
});
document.addEventListener("htmx:after:swap", () => {
    for (const box of boxes()) box.checked &&= kept.has(box.value);
    count();
});

// The browser's way back may bring a page with its checked boxes.
addEventListener("pageshow", count);
