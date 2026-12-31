// SPDX-License-Identifier: AGPL-3.0-or-later
// The field for tags: a chip per tag, and suggestions while somebody types.
import { button, el, gettext, icon } from "./dom.mjs";

const LIMIT = 8;

/** A name as people compare it: without case and accents. */
const plain = (name) =>
    name
        .normalize("NFKD")
        .replace(/\p{M}/gu, "")
        .toLowerCase();
const tidy = (name) => name.trim().replace(/\s+/g, " ");

/** The names that contain the typed text, first those that begin with it. */
export function matching(names, typed) {
    const part = plain(typed);
    const fitting = names.filter((name) => plain(name).includes(part));
    const isStart = (name) => plain(name).startsWith(part);
    return [...fitting.filter(isStart), ...fitting.filter((name) => !isStart(name))];
}

/**
 * Turn a text field with names between commas into chips.
 *
 * `names` holds the tags of the site, the most used one first. The field stays in the form,
 * hidden, and always holds what the form would send, also a name that is not finished yet.
 */
export function mountTags(field, names) {
    const input = el("input", {
        type: "text",
        className:
            "w-12 min-w-0 flex-auto rounded-none border-0 bg-transparent px-1 py-0.5 outline-none",
        id: field.id,
        autocomplete: "off",
        enterKeyHint: "done",
        role: "combobox",
        "aria-autocomplete": "list",
        "aria-expanded": "false",
        "aria-controls": "tag-options",
    });
    if (field.hasAttribute("aria-describedby")) {
        input.setAttribute("aria-describedby", field.getAttribute("aria-describedby"));
    }
    if (field.getAttribute("aria-invalid") === "true") input.setAttribute("aria-invalid", "true");
    const chips = el("ul", { className: "contents", "aria-live": "polite" });
    const list = el("ul", {
        className: "popup absolute inset-x-0 top-full z-10 mt-1 scroll-mb-24 p-1",
        id: "tag-options",
        role: "listbox",
        "aria-label": gettext("Suggestions"),
        hidden: true,
    });
    const box = el(
        "div",
        {
            className:
                "relative flex cursor-text flex-wrap gap-1.5 rounded-md border border-zinc-300 p-1.5 " +
                // As the browser draws it around the other fields. Firefox does not know the color.
                "has-[input:focus]:[outline-style:auto] " +
                "has-[input:focus]:[outline-color:-webkit-focus-ring-color] dark:border-zinc-700",
        },
        chips,
        input,
        list,
    );

    let chosen = [];
    let found = [];
    let active = -1;

    const isChosen = (name) => chosen.some((other) => plain(other) === plain(name));

    function store() {
        const names = [...chosen, tidy(input.value)].filter(Boolean).join(", ");
        if (field.value === names) return;

        field.value = names;
        // A script changed it, so the browser tells nobody.
        field.dispatchEvent(new Event("change", { bubbles: true }));
    }

    function close() {
        list.hidden = true;
        found = [];
        active = -1;
        input.setAttribute("aria-expanded", "false");
        input.removeAttribute("aria-activedescendant");
    }

    function mark(index) {
        active = (index + found.length) % found.length;
        [...list.children].forEach((option, position) =>
            option.setAttribute("aria-selected", position === active),
        );
        list.children[active].scrollIntoView({ block: "nearest" });
        input.setAttribute("aria-activedescendant", `tag-option-${active}`);
    }

    function suggest() {
        close();
        found = matching(names, tidy(input.value))
            .filter((name) => !isChosen(name))
            .slice(0, LIMIT);
        if (!found.length) return;

        list.replaceChildren(
            ...found.map((name, index) =>
                el(
                    "li",
                    {
                        id: `tag-option-${index}`,
                        role: "option",
                        // The buttons of the panel cover its lower edge.
                        className:
                            "cursor-pointer scroll-mb-24 rounded px-2 py-1.5 hover:popup-active aria-selected:popup-active",
                        "aria-selected": "false",
                        onclick: () => add(name),
                    },
                    name,
                ),
            ),
        );
        list.hidden = false;
        input.setAttribute("aria-expanded", "true");
        list.scrollIntoView({ block: "nearest" });
    }

    function remove(name) {
        chosen = chosen.filter((other) => other !== name);
        draw();
        input.focus();
    }

    function draw() {
        const kept = new Map([...chips.children].map((chip) => [chip.dataset.name, chip]));
        for (const [name, chip] of kept) if (!chosen.includes(name)) chip.remove();
        // A new chip alone, because the list reads out what it gains.
        for (const name of chosen.filter((each) => !kept.has(each))) {
            const label = `${gettext("Remove tag")}: ${name}`;
            const chip = el(
                "li",
                {
                    className:
                        "flex min-h-7 max-w-full items-center rounded bg-zinc-100 pl-2 text-sm wrap-anywhere dark:bg-zinc-800",
                },
                name,
                button(label, icon("x", "size-3.5"), () => remove(name), {
                    className: "p-1.5 text-zinc-600 hover:text-inherit dark:text-zinc-400",
                }),
            );
            chip.dataset.name = name;
            chips.append(chip);
        }
        store();
    }

    /** Add names between commas, each in the spelling the site has already. */
    function add(text) {
        for (const typed of text.split(",").map(tidy).filter(Boolean)) {
            const name = names.find((each) => each.toLowerCase() === typed.toLowerCase()) ?? typed;
            if (!chosen.some((other) => other.toLowerCase() === name.toLowerCase())) {
                chosen.push(name);
            }
        }
        input.value = "";
        close();
        draw();
    }

    input.addEventListener("input", (event) => {
        // An input method may still replace the text.
        if (input.value.includes(",") && !event.isComposing) {
            const parts = input.value.split(",");
            const rest = parts.pop();
            add(parts.join(","));
            input.value = rest.trimStart();
        }

        store();
        if (tidy(input.value)) suggest();
        else close();
    });
    input.addEventListener("keydown", (event) => {
        if (event.isComposing) return;

        if (event.key === "ArrowDown" || event.key === "ArrowUp") {
            event.preventDefault();
            const step = event.key === "ArrowDown" ? 1 : -1;
            if (list.hidden) suggest();
            if (found.length) mark(active < 0 && step < 0 ? -1 : active + step);
        } else if (event.key === "Enter") {
            event.preventDefault();
            add(found[active] ?? input.value);
        } else if (event.key === "Escape" && !list.hidden) {
            // The second press closes the panel.
            event.preventDefault();
            close();
        } else if (event.key === "Backspace" && !input.value && chosen.length) {
            remove(chosen.at(-1));
        }
    });
    input.addEventListener("focusout", () => {
        // The field stays the active one if the whole window lost the focus.
        if (document.activeElement !== input) add(input.value);
    });
    // The press must not take the focus from the field, which would add the typed letters.
    list.addEventListener("mousedown", (event) => event.preventDefault());
    box.addEventListener("click", (event) => {
        if (event.target === box || event.target === chips) input.focus();
    });

    const before = field.value;
    field.replaceWith(box);
    field.type = "hidden";
    field.removeAttribute("id");
    box.append(field);
    add(before);
}
