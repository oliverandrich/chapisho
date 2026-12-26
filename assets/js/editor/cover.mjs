// SPDX-License-Identifier: AGPL-3.0-or-later
// The cover image above the title. The template draws it, so the page does not move while it loads.
import { el, gettext } from "./dom.mjs";
import { describe, imageData, sendImage } from "./images.mjs";
import { pickImages } from "./picker.mjs";

/** A cover as the page sends it. An empty object stands for none. */
export const coverOf = ({ image = 0, caption = "" }) => (image ? { image, caption } : {});

/** Fill the section. `changed` runs after every change, `uploadEnded` after every upload. */
export function mountCover(section, { cover, changed, uploadEnded }) {
    const figure = section.querySelector("figure");
    const image = section.querySelector("img");
    const alt = section.querySelector("[data-alt]");
    const caption = section.querySelector("[data-caption]");
    const problem = section.querySelector("[data-problem]");
    const [add, library, picture, remove] = ["add", "library", "picture", "remove"].map((name) =>
        section.querySelector(`[data-${name}]`),
    );
    let number = cover.image ?? 0;
    let preview = "";

    /** Show the stored image, or the chosen file during its upload. */
    function draw() {
        const stored = imageData(number);
        const src = preview || (stored?.src ?? "");
        const isMissing = number > 0 && !src;
        section.setAttribute("aria-busy", Boolean(preview));
        remove.disabled = Boolean(preview);

        figure.hidden = !number && !preview;
        add.parentElement.hidden = !figure.hidden;
        image.hidden = !src;
        if (src && image.getAttribute("src") !== src) {
            image.src = src;
            for (const side of ["width", "height"]) {
                if (stored && !preview) image[side] = stored[side];
                else image.removeAttribute(side);
            }
        }
        alt.hidden = caption.hidden = isMissing;
        alt.readOnly = !preview && Boolean(stored?.isFixed);
        // During the upload, the field keeps what somebody writes.
        if (!preview && alt.value !== (stored?.alt ?? "")) alt.value = stored?.alt ?? "";
        if (isMissing) problem.textContent = gettext("This image no longer exists.");
    }

    const file = el("input", { type: "file", accept: "image/*", hidden: true });
    file.addEventListener("change", () => {
        const [chosen] = file.files;
        file.value = "";
        if (chosen) upload(chosen);
    });
    section.append(file);

    async function upload(chosen) {
        // It described the image before.
        problem.textContent = alt.value = "";
        preview = URL.createObjectURL(chosen);
        draw();
        let failure = "";
        try {
            number = await sendImage(chosen);
            if (alt.value) describe(number, alt.value);
        } catch (error) {
            failure = error.message;
        }
        URL.revokeObjectURL(preview);
        preview = "";
        draw();
        if (failure) problem.textContent = failure;
        else changed();
        uploadEnded();
        // A hidden button loses the focus.
        if (document.activeElement === document.body)
            (figure.hidden ? add : picture).focus({ preventScroll: true });
    }

    // The text takes the files that somebody drops on it. All around it, they become the cover.
    const page = section.parentElement;
    const text = page.querySelector("#text");
    const takes = (event) => {
        const types = event.dataTransfer?.types ?? [];
        // An image that somebody drags within a page, such as in a gallery, brings its HTML along.
        const isFile = types.includes("Files") && !types.includes("text/html");
        // Lexical may have replaced the paragraph under the file, which is then outside the text.
        return isFile && !event.composedPath().includes(text);
    };
    const mark = (isOver) => section.toggleAttribute("data-over", isOver);
    page.addEventListener("dragover", (event) => {
        mark(takes(event));
        if (takes(event)) event.preventDefault();
    });
    page.addEventListener("dragleave", () => mark(false));
    page.addEventListener("drop", (event) => {
        mark(false);
        if (!takes(event)) return;

        // The browser would leave the page and open the file.
        event.preventDefault();
        const files = [...event.dataTransfer.files];
        const chosen = files.find(({ type }) => type.startsWith("image/")) ?? files[0];
        if (chosen && !preview) upload(chosen);
    });

    add.addEventListener("click", () => file.click());
    const pick = ([picked]) => {
        number = picked;
        problem.textContent = "";
        draw();
        picture.focus({ preventScroll: true });
        changed();
    };
    library.addEventListener("click", () => pickImages(pick));
    remove.addEventListener("click", () => {
        number = 0;
        caption.value = problem.textContent = "";
        draw();
        add.focus();
        changed();
    });
    caption.addEventListener("input", changed);
    alt.addEventListener("input", () => {
        if (!preview) describe(number, alt.value);
    });
    // People type before this script arrives.
    if (imageData(number) && !alt.readOnly && alt.value !== imageData(number).alt)
        describe(number, alt.value);
    draw();

    return {
        draw,
        isUploading: () => Boolean(preview),
        value: () => coverOf({ image: number, caption: caption.value }),
    };
}
