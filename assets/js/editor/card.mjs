// SPDX-License-Identifier: AGPL-3.0-or-later
// The section of the panel that shows and changes what other sites show with a link.
import { data } from "./data.mjs";
import { button, el, gettext, icon } from "./dom.mjs";
import { imageData, sendImage } from "./images.mjs";
import { pickImages } from "./picker.mjs";

// Their images stand for the other page.
const FOREIGN = ["bookmark", "social-post"];

/** The numbers of the images in a cover and a text, also of those in galleries and behind videos. */
function* numbersIn(node) {
    if (!node || typeof node !== "object" || FOREIGN.includes(node.type)) return;

    if (Number.isInteger(node.image) && node.image > 0) yield node.image;
    for (const child of Object.values(node)) yield* numbersIn(child);
}

const isLarge = ({ width, height }) => width >= data.card.width && height >= data.card.height;

// So many characters of a description most sites show.
const SHORT = 160;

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
 * `title` and `description` are the fields for the texts, which are optional.
 * `state` returns the cover and the text, and `save` stores it, since the server draws what is stored.
 * `uploadEnded` runs after every upload, also after one that failed.
 */
export function mountCard(section, { field, drawn, title, description, state, save, uploadEnded }) {
    const example = section.querySelector("img");
    const choices = section.querySelector("[data-choices]");
    const problem = section.querySelector("[data-problem]");
    const long = section.querySelector("[data-long]");
    const lines = [
        [title, section.querySelector("[data-link-title]")],
        [description, section.querySelector("[data-link-description]")],
    ];
    // Uploaded here or taken from the media.
    const added = new Set();
    let latest = 0;
    let isUploading = false;
    let pause;

    function showTexts() {
        // The placeholder is the text that stands there without one of its own.
        for (const [input, line] of lines) line.textContent = input.value.trim() || input.placeholder;

        const { length } = description.value;
        long.hidden = length <= SHORT;
        long.firstElementChild.textContent = length;
    }

    async function showExample() {
        latest += 1;
        const mine = latest;
        await save();
        // Somebody chose another image meanwhile.
        if (mine !== latest) return;

        const query = new URLSearchParams({
            image: field.value,
            drawn: drawn.value,
            title: title.value.trim(),
        });
        let shown;
        try {
            shown = await (await fetch(`${data.urls.card}?${query}`)).json();
        } catch {
            // No connection or no session. Saving tells about both.
            return;
        }
        if (mine !== latest) return;

        example.src = shown.image;
        title.placeholder = shown.title;
        description.placeholder = shown.description;
        showTexts();
    }

    title.addEventListener("input", () => {
        showTexts();
        clearTimeout(pause);
        pause = setTimeout(showExample, 400);
    });
    description.addEventListener("input", showTexts);

    function choose(number, isDrawn = false) {
        field.value = number;
        drawn.value = isDrawn ? "on" : "";
        // A script changed them, so the browser tells nobody.
        field.dispatchEvent(new Event("change", { bubbles: true }));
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
        const usable = [...new Set([...chosen, ...added, ...inText])].filter(isUsable);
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
            button(gettext("From the media"), icon("images"), () => pickImages(pick, { refusal }), {
                className: CHOICE,
            }),
        );
        // The pressed button was replaced.
        choices.children[focused]?.focus();
    }

    const refusal = (size) => (isLarge(size) ? "" : gettext("This image is too small."));
    const pick = ([number]) => {
        added.add(number);
        choose(number);
    };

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
            const reason = refusal(imageData(number));
            if (reason) problem.textContent = reason;
            else pick([number]);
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
