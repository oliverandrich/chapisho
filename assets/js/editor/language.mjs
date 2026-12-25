// SPDX-License-Identifier: AGPL-3.0-or-later
// The field for the programming language of a code block.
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
import { el, gettext } from "./dom.mjs";

const names = new Map(Object.entries(data.languages.names));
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

/** One field for all code blocks. It stands in the corner of the block with the cursor. */
export function registerLanguages(editor, shell) {
    const label = gettext("Language");
    const list = el(
        "datalist",
        { id: "code-languages" },
        ...[...names.values()].map((name) => el("option", { value: name })),
    );
    const input = el("input", {
        type: "text",
        className:
            "absolute z-4 field-sizing-content w-36 min-w-20 rounded-md bg-zinc-100 px-2 py-0.5 text-right " +
            "text-[0.8125rem]/normal text-muted hover:text-inherit hover:outline-1 focus:text-inherit focus:outline-1 " +
            "outline-zinc-200 dark:bg-zinc-800 dark:outline-zinc-700",
        placeholder: label,
        "aria-label": label,
        autocomplete: "off",
        autocapitalize: "off",
        spellcheck: false,
        hidden: true,
    });
    input.setAttribute("list", list.id);
    shell.append(input, list);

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
        if (!block || input.hidden) return;

        const box = block.getBoundingClientRect(),
            around = shell.getBoundingClientRect();
        input.style.top = `${box.top - around.top + 14}px`;
        input.style.right = `${around.right - box.right + 10}px`;
    }

    function update() {
        const isTyping = document.activeElement === input;
        editor.getEditorState().read(() => {
            const node = isTyping ? $getNodeByKey(key) : $current();
            key = node?.getKey() ?? null;
            const isInside = isTyping || editor.getRootElement()?.contains(document.activeElement);
            input.hidden = !node || !isInside;
            if (node && !isTyping) input.value = nameOf(node.getLanguage());

            // CSS shows the label in the corner. Under the field, it keeps the code away.
            for (const each of $getRoot().getChildren()) {
                const block = $isCodeNode(each) && editor.getElementByKey(each.getKey());
                if (!block) continue;

                const isCovered = !input.hidden && each.is(node);
                block.dataset.label = isCovered
                    ? input.value || label
                    : nameOf(each.getLanguage());
            }
        });
        place();
    }

    input.addEventListener("input", () => {
        editor.update(
            () => {
                const node = $getNodeByKey(key);
                if ($isCodeNode(node)) node.setLanguage(languageOf(input.value));
            },
            { tag: SKIP_DOM_SELECTION_TAG },
        );
    });
    input.addEventListener("keydown", (event) => {
        if (event.isComposing || (event.key !== "Enter" && event.key !== "Escape")) return;

        event.preventDefault();
        editor.focus();
    });
    // The focus arrives at the next element only after these events.
    const later = () => setTimeout(update);
    input.addEventListener("blur", later);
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
