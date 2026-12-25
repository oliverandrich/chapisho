// SPDX-License-Identifier: AGPL-3.0-or-later
// The bar above a code block, as the other blocks have it: its size, move and delete.
import {
    $getNodeByKey,
    $getRoot,
    $getSelection,
    $getState,
    $isCodeNode,
    $isRangeSelection,
    $setState,
    createState,
    mergeRegister,
} from "../../vendor/lexical/lexical.mjs";
import { BAR, blockButtons } from "./blocks.mjs";
import { button, el, gettext } from "./dom.mjs";

// The code block is a node of Lexical, which has no field for a size.
const size = createState("size", { parse: (value) => (value === "wide" ? "wide" : "regular") });

const WRITING_KEYS = new Set(["Enter", "Backspace", "Delete"]);

/** The code block with the cursor. Call it inside read(). */
export function $codeWithCursor() {
    const selection = $getSelection();
    if (!$isRangeSelection(selection)) return null;

    const top = selection.anchor.getNode().getTopLevelElement();
    return $isCodeNode(top) ? top : null;
}

/** One bar for all code blocks. The code holds text only, so the bar stands outside of it. */
export function registerCodeBar(editor, shell) {
    let key = null;
    let isWriting = false;
    let pointer = "";

    const sizeButton = (value, name) =>
        button(
            name,
            name,
            () =>
                editor.update(() => {
                    const node = $getNodeByKey(key);
                    if ($isCodeNode(node)) $setState(node, size, value);
                }),
            { className: "tool-button" },
        );
    const regular = sizeButton("regular", gettext("Normal"));
    const wide = sizeButton("wide", gettext("Wide"));
    const bar = el(
        "div",
        {
            className: `${BAR} flex -translate-y-[calc(100%+12px)]`,
            role: "toolbar",
            "aria-label": gettext("Block"),
            hidden: true,
        },
        regular,
        wide,
        // Lexical puts the cursor back into the moved code.
        ...blockButtons(editor, () => key, () => ({})),
    );
    // The press must not take the focus from the code.
    bar.addEventListener("mousedown", (event) => event.preventDefault());
    shell.append(bar);

    function place() {
        const block = key && editor.getElementByKey(key);
        if (!block || bar.hidden) return;

        const { top, left, width } = block.getBoundingClientRect(),
            around = shell.getBoundingClientRect();
        bar.style.top = `${top - around.top}px`;
        bar.style.left = `${left - around.left + width / 2}px`;
    }

    function update() {
        const isHere = bar.contains(document.activeElement);
        editor.getEditorState().read(() => {
            const node = isHere ? $getNodeByKey(key) : $codeWithCursor();
            key = node?.getKey() ?? null;
            const isInside = isHere || editor.getRootElement()?.contains(document.activeElement);
            bar.hidden = !node || !isInside || isWriting;

            const isWide = Boolean(node) && $getState(node, size) === "wide";
            regular.setAttribute("aria-pressed", !isWide);
            wide.setAttribute("aria-pressed", isWide);
            for (const each of $getRoot().getChildren()) {
                const block = $isCodeNode(each) && editor.getElementByKey(each.getKey());
                if (block) block.dataset.size = $getState(each, size);
            }
        });
        place();
    }

    /** The bar covers the line above the code, so it stays away while somebody writes. */
    function setWriting(value) {
        if (isWriting === value) return;

        isWriting = value;
        update();
    }
    const onKey = ({ key: pressed, ctrlKey, metaKey }) => {
        // Tab leaves the code, and the bar has to be there for the focus.
        if (pressed === "Tab" || pressed.startsWith("Arrow")) setWriting(false);
        else if (WRITING_KEYS.has(pressed) || (pressed.length === 1 && !ctrlKey && !metaKey))
            setWriting(true);
    };
    // A phone sends no useful keys.
    const onInput = () => setWriting(true);
    const onPointer = ({ type, clientX, clientY }) => {
        // Browsers also report a move when the page moves below a resting pointer.
        const position = `${clientX} ${clientY}`;
        if (type === "pointerdown" || position !== pointer) setWriting(false);
        pointer = position;
    };
    document.addEventListener("pointermove", onPointer);
    document.addEventListener("pointerdown", onPointer);

    // The focus arrives at the next element only after these events.
    const later = () => setTimeout(update);
    bar.addEventListener("focusout", later);
    const observer = new ResizeObserver(place);
    observer.observe(shell);

    const events = { focusin: later, focusout: later, keydown: onKey, beforeinput: onInput };
    return mergeRegister(
        editor.registerUpdateListener(update),
        editor.registerRootListener((root, previous) => {
            for (const [type, listener] of Object.entries(events)) {
                previous?.removeEventListener(type, listener);
                root?.addEventListener(type, listener);
            }
        }),
        () => {
            document.removeEventListener("pointermove", onPointer);
            document.removeEventListener("pointerdown", onPointer);
            observer.disconnect();
        },
    );
}
