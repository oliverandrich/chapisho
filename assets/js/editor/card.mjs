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

const CHOICE =
    "grid h-12 min-w-12 place-items-center overflow-hidden rounded-lg border border-zinc-300 text-sm " +
    "aria-pressed:border-accent aria-pressed:outline aria-pressed:outline-accent " +
    "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent " +
    "dark:border-zinc-700 dark:aria-pressed:border-accent";

/**
 * Fill the section.
 *
 * `field` holds the number of the chosen image, and `drawn` is "on" for the title card.
 * Both are empty for the automatic choice.
 * `state` returns the text, and `save` stores it, since the server draws what is stored.
 * `uploadEnded` runs after every upload, also after one that failed.
 */
export function mountCard(section, { field, drawn, state, save, uploadEnded }) {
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

        example.src = `${data.urls.card}?${new URLSearchParams({ image: field.value, drawn: drawn.value, at: Date.now() })}`;
    }

    function choose(number, isDrawn = false) {
        field.value = number;
        drawn.value = isDrawn ? "on" : "";
        problem.textContent = "";
        showChoices();
        showExample();
    }

    function choice(label, content, number, isDrawn = false) {
        const isChosen = field.value === String(number) && Boolean(drawn.value) === isDrawn;
        return button(label, content, () => choose(number, isDrawn), {
            className: typeof content === "string" ? `${CHOICE} px-3` : CHOICE,
            "aria-pressed": String(isChosen),
        });
    }

    function showChoices() {
        // The chosen one may have left the text.
        const chosen = field.value ? [Number(field.value)] : [];
        const isUsable = (number) => imageData(number)?.src && isLarge(imageData(number));
        const inText = [...numbersIn(state())].filter(isUsable);
        const usable = [...new Set([...chosen, ...uploaded, ...inText])].filter(isUsable);
        // Without an image in the text, the automatic choice is the title card.
        const card = gettext("Title card");
        const cards = inText.length || drawn.value ? [choice(card, card, "", true)] : [];
        const focused = [...choices.children].indexOf(document.activeElement);
        choices.replaceChildren(
            choice(gettext("Automatic"), gettext("Automatic"), ""),
            ...cards,
            ...usable.map((number, index) =>
                choice(
                    `${gettext("Image")} ${index + 1}`,
                    el("img", {
                        className: "h-full w-18 object-cover",
                        src: imageData(number).src,
                        alt: "",
                    }),
                    number,
                ),
            ),
            button(gettext("Upload an image"), icon("plus"), () => file.click(), {
                className: CHOICE,
            }),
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
