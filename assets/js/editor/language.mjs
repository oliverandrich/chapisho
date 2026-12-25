// SPDX-License-Identifier: AGPL-3.0-or-later
// The menu for the programming language of a code block.
import {
    $getNodeByKey,
    $getRoot,
    $getSelection,
    $isCodeNode,
    $isRangeSelection,
    mergeRegister,
    SKIP_DOM_SELECTION_TAG,
} from "../../vendor/lexical/lexical.mjs";
import { data } from "./data.mjs";
import { button, el, gettext, icon } from "./dom.mjs";
import { matching } from "./tags.mjs";

// In pixels: the menu at its largest, the space around it and the bar that covers the page.
const HEIGHT = 310;
const GAP = 6;
const BAR = 56;
// So many languages a page key passes.
const PAGE = 7;

const names = new Map(
    Object.entries(data.languages.names).sort(([, one], [, other]) => one.localeCompare(other)),
);
const aliases = new Map(Object.entries(data.languages.aliases));

/** The name that people know, or the stored one if the blog has no colors for it. */
const nameOf = (language) => names.get(aliases.get(language)) ?? language ?? "";

/** What the block stores for the typed text: a known language, or any single word. */
function languageOf(text) {
    const typed = text.trim().toLowerCase();
    const known = [...names.keys()].find((language) => names.get(language).toLowerCase() === typed);
    // The same characters as LANGUAGE in content.py.
    return known ?? aliases.get(typed) ?? (/^[a-z0-9+#-]+$/.test(typed) ? typed : undefined);
}

/** The languages for the typed text, the exact one first. An unknown word is offered as it is. */
function find(text) {
    const exact = languageOf(text);
    const found = matching([...names.values()], text.trim()).map(languageOf);
    if (exact && (names.has(exact) || !found.length)) found.unshift(exact);
    return [...new Set(found)];
}

/** One button for all code blocks. It stands in the corner of the block with the cursor. */
export function registerLanguages(editor, shell) {
    const label = gettext("Language");
    const shown = el("span", {});
    const opener = button(
        label,
        shown,
        () => (menu.hidden ? open() : leave()),
        {
            className:
                "flex min-w-20 items-center justify-end gap-1 rounded-md bg-zinc-100 py-0.5 pr-1.5 pl-2 " +
                "text-[0.8125rem]/normal text-muted hover:text-inherit focus-visible:outline-2 " +
                "focus-visible:outline-accent aria-expanded:text-inherit dark:bg-zinc-800",
            "aria-haspopup": "listbox",
            "aria-expanded": "false",
        },
    );
    opener.append(icon("chevron", "size-3.5 shrink-0"));
    const search = el("input", {
        type: "text",
        className:
            "block w-full border-b border-zinc-200 px-3.5 py-2.5 text-sm outline-none " +
            "pointer-coarse:text-base dark:border-zinc-700",
        placeholder: gettext("Find a language"),
        role: "combobox",
        "aria-label": label,
        "aria-autocomplete": "list",
        "aria-controls": "code-languages",
        "aria-expanded": "true",
        autocomplete: "off",
        autocapitalize: "off",
        spellcheck: false,
    });
    const list = el("div", {
        className: "relative overflow-y-auto overscroll-contain p-1.5 empty:hidden",
        id: "code-languages",
        role: "listbox",
        "aria-label": label,
    });
    const menu = el(
        "div",
        { className: "popup absolute right-0 w-56 overflow-hidden rounded-xl", hidden: true },
        search,
        list,
    );
    const box = el("div", { className: "absolute z-10", hidden: true }, opener, menu);
    // The press must not take the focus from the code or from the search.
    for (const element of [opener, list])
        element.addEventListener("mousedown", (event) => event.preventDefault());
    shell.append(box);

    let found = [],
        active = 0,
        current;
    let key = null;

    /** The code block with the cursor. Call it inside read(). */
    function $current() {
        const selection = $getSelection();
        if (!$isRangeSelection(selection)) return null;

        const top = selection.anchor.getNode().getTopLevelElement();
        return $isCodeNode(top) ? top : null;
    }

    function place() {
        const block = key && editor.getElementByKey(key);
        if (!block || box.hidden) return;

        const { top, right } = block.getBoundingClientRect(),
            around = shell.getBoundingClientRect();
        box.style.top = `${top - around.top + 14}px`;
        box.style.right = `${around.right - right + 10}px`;
    }

    function mark(index) {
        if (!found.length) return;

        active = (index + found.length) % found.length;
        [...list.children].forEach((option, position) =>
            option.setAttribute("aria-selected", position === active),
        );
        // scrollIntoView() would move the page as well.
        const { offsetTop, offsetHeight } = list.children[active];
        const lowest = offsetTop - GAP,
            highest = offsetTop + offsetHeight + GAP - list.clientHeight;
        list.scrollTop = Math.min(lowest, Math.max(highest, list.scrollTop));
        search.setAttribute("aria-activedescendant", `code-language-${active}`);
    }

    /** Show these languages; undefined stands for none. */
    function render(languages) {
        found = languages;
        search.removeAttribute("aria-activedescendant");
        list.replaceChildren(
            ...found.map((language, index) =>
                el(
                    "div",
                    {
                        id: `code-language-${index}`,
                        role: "option",
                        className:
                            "flex cursor-pointer items-center justify-between rounded-lg px-2.5 py-1.5 " +
                            "text-sm aria-selected:popup-active pointer-coarse:py-2.5",
                        onclick: () => choose(index),
                        onmousemove: () => {
                            if (active !== index) mark(index);
                        },
                    },
                    language ? nameOf(language) : gettext("No language"),
                    ...(language === current ? [icon("check", "size-4 text-accent")] : []),
                ),
            ),
        );
    }

    function open() {
        const stored = editor.read(() => $getNodeByKey(key)?.getLanguage()) || undefined;
        current = aliases.get(stored) ?? stored;
        const isUnknown = current && !names.has(current);
        search.value = "";
        render([undefined, ...(isUnknown ? [current] : []), ...find("")]);

        menu.hidden = false;
        opener.setAttribute("aria-expanded", "true");
        const { top, bottom } = opener.getBoundingClientRect();
        const below = innerHeight - bottom - 2 * GAP,
            above = top - BAR - 2 * GAP;
        const isAbove = below < HEIGHT && above > below;
        const room = Math.min(HEIGHT, isAbove ? above : below);
        list.style.maxHeight = `${Math.max(room - search.offsetHeight, 120)}px`;
        menu.classList.toggle("bottom-[calc(100%+4px)]", isAbove);
        menu.classList.toggle("top-[calc(100%+4px)]", !isAbove);
        search.focus({ preventScroll: true });

        const index = found.indexOf(current);
        list.scrollTop = list.children[index].offsetTop - list.clientHeight / 2;
        mark(index);
    }

    function close() {
        menu.hidden = true;
        opener.setAttribute("aria-expanded", "false");
    }

    /** Close the menu and go back to the code. */
    function leave() {
        close();
        editor.focus();
    }

    function choose(index) {
        if (!(index in found)) return;

        const language = found[index];
        editor.update(
            () => {
                const node = $getNodeByKey(key);
                if ($isCodeNode(node)) node.setLanguage(language);
            },
            { tag: SKIP_DOM_SELECTION_TAG, discrete: true },
        );
        leave();
    }

    function update() {
        const isHere = box.contains(document.activeElement);
        if (!isHere) close();
        editor.getEditorState().read(() => {
            const node = isHere ? $getNodeByKey(key) : $current();
            key = node?.getKey() ?? null;
            const isInside = isHere || editor.getRootElement()?.contains(document.activeElement);
            box.hidden = !node || !isInside;
            const name = nameOf(node?.getLanguage());
            shown.textContent = name || label;
            opener.setAttribute("aria-label", name ? `${label}: ${name}` : label);

            // CSS shows the label in the corner. Under the button, it keeps the code away.
            for (const each of $getRoot().getChildren()) {
                const block = $isCodeNode(each) && editor.getElementByKey(each.getKey());
                if (!block) continue;

                const isCovered = !box.hidden && each.is(node);
                block.dataset.label = nameOf(each.getLanguage()) || (isCovered ? label : "");
            }
        });
        place();
    }

    search.addEventListener("input", () => {
        render(search.value.trim() ? find(search.value) : [undefined, ...find("")]);
        mark(0);
    });
    search.addEventListener("keydown", (event) => {
        if (event.isComposing) return;

        const last = found.length - 1;
        // The browser would scroll the page for the last four.
        const action = {
            ArrowDown: () => mark(active + 1),
            ArrowUp: () => mark(active - 1),
            Enter: () => choose(active),
            Escape: leave,
            Home: () => mark(0),
            End: () => mark(last),
            PageDown: () => mark(Math.min(active + PAGE, last)),
            PageUp: () => mark(Math.max(active - PAGE, 0)),
        }[event.key];
        if (!action) return;

        event.preventDefault();
        action();
    });
    // The focus arrives at the next element only after these events.
    const later = () => setTimeout(update);
    box.addEventListener("focusout", later);
    const observer = new ResizeObserver(place);
    observer.observe(shell);

    return mergeRegister(
        editor.registerUpdateListener(update),
        editor.registerRootListener((root, previous) => {
            previous?.removeEventListener("focusin", later);
            previous?.removeEventListener("focusout", later);
            root?.addEventListener("focusin", later);
            root?.addEventListener("focusout", later);
        }),
        () => observer.disconnect(),
    );
}
