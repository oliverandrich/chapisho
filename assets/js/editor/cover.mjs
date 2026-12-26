// SPDX-License-Identifier: AGPL-3.0-or-later
// The cover image above the title. The template draws it, so the page does not move while it loads.
import { el, gettext } from "./dom.mjs";
import { imageData, sendImage } from "./images.mjs";

/** A cover as the page sends it. An empty object stands for none. */
export const coverOf = ({ image = 0, alt = "", caption = "" }) =>
    image ? { image, alt, caption } : {};

/** Fill the section. `changed` runs after every change, `uploadEnded` after every upload. */
export function mountCover(section, { cover, changed, uploadEnded }) {
    const figure = section.querySelector("figure");
    const image = section.querySelector("img");
    const alt = section.querySelector("[data-alt]");
    const caption = section.querySelector("[data-caption]");
    const problem = section.querySelector("[data-problem]");
    const [add, replace, remove] = ["add", "replace", "remove"].map((name) =>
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
        for (const control of [add, replace, remove]) control.disabled = Boolean(preview);

        add.hidden = number > 0 || Boolean(preview);
        figure.hidden = !add.hidden;
        image.hidden = !src;
        if (src && image.getAttribute("src") !== src) {
            image.src = src;
            for (const side of ["width", "height"]) {
                if (stored && !preview) image[side] = stored[side];
                else image.removeAttribute(side);
            }
        }
        alt.hidden = caption.hidden = isMissing;
        if (isMissing) problem.textContent = gettext("This image no longer exists.");
    }

    const file = el("input", { type: "file", accept: "image/*", hidden: true });
    file.addEventListener("change", async () => {
        const [chosen] = file.files;
        file.value = "";
        if (!chosen) return;

        problem.textContent = "";
        preview = URL.createObjectURL(chosen);
        draw();
        let failure = "";
        try {
            number = await sendImage(chosen);
        } catch (error) {
            failure = error.message;
        }
        URL.revokeObjectURL(preview);
        preview = "";
        draw();
        if (failure) problem.textContent = failure;
        else changed();
        uploadEnded();
        // A disabled button loses the focus.
        if (document.activeElement === document.body)
            (add.hidden ? replace : add).focus({ preventScroll: true });
    });
    section.append(file);

    for (const control of [add, replace]) control.addEventListener("click", () => file.click());
    remove.addEventListener("click", () => {
        number = 0;
        alt.value = caption.value = problem.textContent = "";
        draw();
        add.focus();
        changed();
    });
    for (const field of [alt, caption]) field.addEventListener("input", changed);
    draw();

    return {
        draw,
        isUploading: () => Boolean(preview),
        value: () => coverOf({ image: number, alt: alt.value, caption: caption.value }),
    };
}
