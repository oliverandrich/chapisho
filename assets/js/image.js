// SPDX-License-Identifier: AGPL-3.0-or-later
// The dialog of the media page for one image. htmx loads the form into it and sends it.
// The listeners sit on the document, since htmx swaps the page without loading it again.
const dialog = () => document.getElementById("image");
const isChanged = (form) =>
    "unsaved" in form.dataset ||
    [...form.elements].some(({ value, defaultValue = value }) => value !== defaultValue);

document.addEventListener("htmx:after:swap", ({ detail }) => {
    const image = dialog();
    if (!image) return;

    image.querySelector("[data-problem]").hidden = true;
    // htmx keeps a selector, such as the one of HX-Retarget, as it is.
    const { target } = detail.ctx;
    const place = typeof target === "string" ? document.querySelector(target) : target;
    if (image.contains(place) && !image.open) image.showModal();
    // The answer to a valid form is the list. An error comes back into the dialog.
    if (place?.id === "found" && image.open) image.close();
});

// Not the event `cancel` of the dialog. Browsers close it anyway if somebody presses the key again.
document.addEventListener("keydown", (event) => {
    if (event.key !== "Escape") return;

    const form = dialog()?.open && dialog().querySelector("form");
    if (form && isChanged(form)) event.preventDefault();
});

document.addEventListener("click", ({ target }) => {
    const image = dialog();
    if (!image?.open) return;

    // A click beside the dialog hits its backdrop. It must not cost somebody a text.
    const form = image.querySelector("form");
    const isBeside = target === image && !(form && isChanged(form));
    if (isBeside || target.closest("#image [data-close]")) image.close();
});
