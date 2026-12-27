// SPDX-License-Identifier: AGPL-3.0-or-later
// Opens and closes the form of _add_form.html, which takes the place of a link with a plus icon.
// The listeners sit on the document, since htmx swaps the page without loading it again.
const PLACE = "[data-add-form]";
const CONTROLS = "input:not([type=hidden]), select, textarea";

const isEmpty = (place) => [...place.querySelectorAll(CONTROLS)].every(({ value }) => !value);

function open(place) {
    place.open = true;
    place.querySelector(CONTROLS).focus();
}

function close(place) {
    place.open = false;
    // A reset would bring back what the server refused.
    for (const control of place.querySelectorAll(CONTROLS)) {
        if (control.matches("select")) control.selectedIndex = 0;
        else control.value = "";
        control.removeAttribute("aria-invalid");
    }
    for (const error of place.querySelectorAll(".error-message")) error.remove();
    place.querySelector("summary").focus();
}

document.addEventListener("click", (event) => {
    const place = event.target.closest?.(PLACE);
    if (!place) return;

    if (event.target.closest("summary")) {
        // The browser would open it after this listener, too late for the focus.
        event.preventDefault();
        open(place);
    } else if (event.target.closest("[data-cancel]")) {
        close(place);
    }
});

document.addEventListener("keydown", (event) => {
    if (event.key !== "Escape") return;

    // Escape may be meant for the suggestions of the browser, so it discards no text.
    const place = event.target.closest?.(PLACE);
    if (place?.open && place.querySelector("[data-cancel]") && isEmpty(place)) close(place);
});
