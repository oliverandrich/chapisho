// SPDX-License-Identifier: AGPL-3.0-or-later
// The section of the panel that shows and chooses the image for shared links.
import { data } from "./data.mjs";
import { button, el, gettext, icon } from "./dom.mjs";
import { imageData, sendImage } from "./images.mjs";

/** The numbers of the images in a text, also of those in galleries and behind videos. */
function* numbersIn(node) {
    if (node === null || typeof node !== "object") return;

    if (Number.isInteger(node.image) && node.image > 0) yield node.image;
    for (const child of Object.values(node)) yield* numbersIn(child);
}

const isLarge = ({ width, height }) => width >= data.card.width && height >= data.card.height;

/**
 * Fill the section.
 *
 * `field` holds the number of the chosen image, or nothing for the automatic one.
 * `state` returns the text, and `save` stores it, since the server draws what is stored.
 * `uploadEnded` runs after every upload, also after one that failed.
 */
export function mountCard(section, { field, state, save, uploadEnded }) {
    const example = section.querySelector("img");
    const choices = section.querySelector("[data-choices]");
    const problem = section.querySelector("[data-problem]");
    const uploaded = new Set();
    let latest = 0;
    let isUploading = false;

    async function showExample() {
        latest += 1;
        const mine = latest;
        await save();
        // Somebody chose another image meanwhile.
        if (mine !== latest) return;

        example.src = `${data.urls.card}?${new URLSearchParams({ image: field.value, at: Date.now() })}`;
    }

    function choose(number) {
        field.value = number;
        problem.textContent = "";
        showChoices();
        showExample();
    }

    function choice(label, content, number) {
        const isChosen = field.value === String(number);
        return button(label, content, () => choose(number), { "aria-pressed": String(isChosen) });
    }

    function showChoices() {
        // The chosen one may have left the text.
        const chosen = field.value ? [Number(field.value)] : [];
        const numbers = new Set([...chosen, ...uploaded, ...numbersIn(state())]);
        const known = [...numbers].filter((number) => imageData(number)?.src);
        const usable = known.filter((number) => isLarge(imageData(number)));
        const focused = [...choices.children].indexOf(document.activeElement);
        choices.replaceChildren(
            choice(gettext("Automatic"), gettext("Automatic"), ""),
            ...usable.map((number, index) =>
                choice(
                    `${gettext("Image")} ${index + 1}`,
                    el("img", { src: imageData(number).src, alt: "" }),
                    number,
                ),
            ),
            button(gettext("Upload an image"), icon("plus"), () => file.click()),
        );
        // The pressed button was replaced.
        choices.children[focused]?.focus();
    }

    const file = el("input", { type: "file", accept: "image/*", hidden: true });
    file.addEventListener("change", async () => {
        const [chosen] = file.files;
        file.value = "";
        if (!chosen) return;

        problem.textContent = "";
        isUploading = true;
        section.setAttribute("aria-busy", "true");
        try {
            const number = await sendImage(chosen);
            if (isLarge(imageData(number))) {
                uploaded.add(number);
                choose(number);
            } else {
                problem.textContent = gettext("This image is too small.");
            }
        } catch (error) {
            problem.textContent = error.message;
        } finally {
            isUploading = false;
            section.removeAttribute("aria-busy");
            uploadEnded();
        }
    });
    section.append(file);

    return {
        isUploading: () => isUploading,
        show: () => {
            showChoices();
            showExample();
        },
    };
}
