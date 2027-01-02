// SPDX-License-Identifier: AGPL-3.0-or-later
// The bar above a code block, a box or a table, as the other blocks have it: its size or position,
// move and delete. That of a table has a menu for its rows and columns too.
import {
    $getNodeByKey,
    $getRoot,
    $getSelection,
    $getState,
    $isCodeNode,
    $isRangeSelection,
    $isTableNode,
    $setState,
    createState,
    mergeRegister,
} from "../../vendor/lexical/lexical.mjs";
import { blockButtons, choiceButtons, positionButtons } from "./blocks.mjs";
import { button, el, gettext, icon, TOOL, toolGroup } from "./dom.mjs";
import { $containerAround, $isInfobox } from "./containers.mjs";
import {
    $alignColumns,
    $setPlace,
    $tableLook,
    $tableWithCursor,
    TABLE_ACTIONS,
} from "./table.mjs";

// The code block is a node of Lexical, which has no field for a size.
const size = createState("size", { parse: (value) => (value === "wide" ? "wide" : "regular") });

// In pixels, between the bar and the edge of the window.
const GAP = 8;

const WRITING_KEYS = new Set(["Enter", "Backspace", "Delete"]);

/** The code block with the cursor. Call it inside read(). */
export function $codeWithCursor() {
    const selection = $getSelection();
    if (!$isRangeSelection(selection)) return null;

    const top = selection.anchor.getNode().getTopLevelElement();
    return $isCodeNode(top) ? top : null;
}

function $boxWithCursor() {
    const selection = $getSelection();
    const container =
        $isRangeSelection(selection) && $containerAround(selection.anchor.getNode());
    return $isInfobox(container) ? container : null;
}

/** The menu for the rows and columns of a table, its button, and a function that shows the headers. */
function tableMenu(run) {
    const item = (action, label, { isSwitch = false, className = "" } = {}) =>
        el(
            "button",
            {
                type: "button",
                className: `menu-item py-1.5 text-sm ${className}`,
                onclick: () => {
                    menu.hidePopover();
                    run(action);
                },
            },
            el("span", { className: "grow" }, label),
            ...(isSwitch ? [icon("check", "size-4 text-accent in-aria-[pressed=false]:hidden")] : []),
        );
    const row = item("headerRow", gettext("Header row"), { isSwitch: true });
    const column = item("headerColumn", gettext("Header column"), { isSwitch: true });
    const line = () => el("hr", { className: "my-1 border-zinc-200 dark:border-zinc-700" });
    const merge = item("merge", gettext("Merge cells"));
    const split = item("split", gettext("Split cell"));
    const spans = el("div", {}, line(), merge, split);
    const removes = { className: "hover:text-red-600 dark:hover:text-red-400" };
    const menu = el(
        "div",
        { id: "table-menu", popover: "auto", className: "popup menu-below w-56 p-1 text-inherit" },
        row,
        column,
        line(),
        item("rowAbove", gettext("Insert row above")),
        item("rowBelow", gettext("Insert row below")),
        item("columnLeft", gettext("Insert column left")),
        item("columnRight", gettext("Insert column right")),
        spans,
        line(),
        item("deleteRow", gettext("Delete row"), removes),
        item("deleteColumn", gettext("Delete column"), removes),
    );
    const opener = button(gettext("Rows and columns"), icon("ellipsis"), undefined, {
        className: TOOL,
        popovertarget: menu.id,
    });
    const show = ({ hasHeaderRow, hasHeaderColumn, canMerge, canSplit }) => {
        merge.hidden = !canMerge;
        split.hidden = !canSplit;
        spans.hidden = !canMerge && !canSplit;
        row.setAttribute("aria-pressed", hasHeaderRow);
        column.setAttribute("aria-pressed", hasHeaderColumn);
    };
    return [toolGroup(opener, menu), show];
}

/** One bar for all of these blocks. They hold text only, so the bar stands outside of them. */
export function registerBlockBar(editor, shell) {
    let key = null;
    let isWriting = false;
    let pointer = "";

    const setter = ($is, $set) => (value) =>
        editor.update(() => {
            const node = $getNodeByKey(key);
            if ($is(node)) $set(node, value);
        });
    const [sizes, markSize] = choiceButtons(
        {
            regular: [gettext("Normal"), icon("square")],
            wide: [gettext("Wide"), icon("rectangle-horizontal")],
        },
        setter($isCodeNode, (node, value) => $setState(node, size, value)),
    );
    const [positions, markPosition] = positionButtons(
        setter($isInfobox, (node, value) => {
            node.getWritable().__position = value;
        }),
    );
    const [places, markPlace] = choiceButtons(
        {
            regular: [gettext("Normal"), icon("square")],
            wide: [gettext("Wide"), icon("rectangle-horizontal")],
            left: [gettext("Left"), icon("panel-left")],
            right: [gettext("Right"), icon("panel-right")],
        },
        setter($isTableNode, $setPlace),
    );
    const [alignments, markAlignment] = choiceButtons(
        {
            left: [gettext("Align left"), icon("text-align-start")],
            center: [gettext("Center"), icon("text-align-center")],
            right: [gettext("Align right"), icon("text-align-end")],
        },
        setter($isTableNode, $alignColumns),
    );
    const [tools, showHeaders] = tableMenu(
        setter($isTableNode, (table, action) => TABLE_ACTIONS[action](table)),
    );
    const bar = el(
        "div",
        {
            className: "block-bar flex flex-wrap justify-center -translate-y-[calc(100%+12px)]",
            role: "toolbar",
            "aria-label": gettext("Block"),
            hidden: true,
        },
        sizes,
        positions,
        places,
        alignments,
        tools,
        // Lexical puts the cursor back into the moved block.
        ...blockButtons(editor, () => key, () => ({})),
    );
    // The press must not take the focus from the block.
    bar.addEventListener("mousedown", (event) => event.preventDefault());
    shell.append(bar);

    function place() {
        const block = key && editor.getElementByKey(key);
        if (!block || bar.hidden) return;

        const { top, left, width } = block.getBoundingClientRect(),
            around = shell.getBoundingClientRect();
        bar.style.top = `${top - around.top}px`;
        // The one of a table is wider than a table beside the text.
        const half = bar.offsetWidth / 2 + GAP;
        const middle = Math.max(half, Math.min(left + width / 2, innerWidth - half));
        bar.style.left = `${middle - around.left}px`;
    }

    function update() {
        const isHere = bar.contains(document.activeElement);
        editor.getEditorState().read(() => {
            const node = isHere ? $getNodeByKey(key) : ($codeWithCursor() ?? $boxWithCursor() ?? $tableWithCursor());
            key = node?.getKey() ?? null;
            const isInside = isHere || editor.getRootElement()?.contains(document.activeElement);
            bar.hidden = !node || !isInside || isWriting;

            sizes.hidden = !$isCodeNode(node);
            positions.hidden = !$isInfobox(node);
            if ($isCodeNode(node)) markSize($getState(node, size));
            if ($isInfobox(node)) markPosition(node.__position);

            for (const group of [places, alignments, tools]) group.hidden = !$isTableNode(node);
            if ($isTableNode(node)) {
                const look = $tableLook(node);
                markPlace(look.place);
                markAlignment(look.align);
                showHeaders(look);
            }
            for (const each of $getRoot().getChildren()) {
                const block = $isCodeNode(each) && editor.getElementByKey(each.getKey());
                if (block) block.dataset.size = $getState(each, size);
            }
        });
        place();
    }

    /** The bar covers the line above the block, so it stays away while somebody writes. */
    function setWriting(value) {
        if (isWriting === value) return;

        isWriting = value;
        update();
    }
    const onKey = (event) => {
        const { key: pressed, altKey, ctrlKey, metaKey } = event;
        // Tab goes to the next cell of a table. Other editors use this key for their bars too.
        if (pressed === "F10" && altKey && key) {
            event.preventDefault();
            setWriting(false);
            [...bar.querySelectorAll("button")].find((each) => each.checkVisibility())?.focus();
            return;
        }
        // Tab leaves the block, and the bar has to be there for the focus.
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
