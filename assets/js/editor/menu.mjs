// SPDX-License-Identifier: AGPL-3.0-or-later
// The menu that inserts a block.
import {
    $getSelection,
    $isParagraphNode,
    $isRangeSelection,
    $isTableNode,
    COMMAND_PRIORITY_CRITICAL,
    KEY_ARROW_DOWN_COMMAND,
    KEY_ARROW_UP_COMMAND,
    KEY_ENTER_COMMAND,
    KEY_ESCAPE_COMMAND,
    KEY_TAB_COMMAND,
    mergeRegister,
} from "../../vendor/lexical/lexical.mjs";
import { button, el, gettext, icon, roomFor, showOption } from "./dom.mjs";
import { $containerAround, $isInfobox, $isQuoteSource } from "./containers.mjs";

/** The empty or "/..." paragraph the cursor is in, or null. */
function $line() {
    const selection = $getSelection();
    if (!$isRangeSelection(selection) || !selection.isCollapsed()) return null;

    const block = selection.anchor.getNode().getTopLevelElement();
    return $isParagraphNode(block) ? block : null;
}

function $placeOf(line) {
    const container = $containerAround(line);
    if (!container) return "text";
    if ($isInfobox(container)) return "box";
    if ($isTableNode(container)) return "cell";
    return $isQuoteSource(container.getLastChild()) ? "sourced quote" : "quote";
}

// The look of the menu with two columns, and the pixels that it needs beside the start of the line.
const COLUMNS = ["columns-2", "gap-1", "w-130"];
const COLUMNS_WIDTH = 540;

/** The slash menu and the plus button that opens it. Each item names its `places`,
 * which are "text", "box", "quote" and "sourced quote". Without them it is for the text.
 * The cell of a table takes no blocks. */
export function registerMenu(editor, shell, items) {
    const list = el("div", {
        className: "popup absolute z-10 w-68 overflow-y-auto rounded-xl p-1",
        id: "block-menu",
        role: "listbox",
        "aria-label": gettext("Insert a block"),
        hidden: true,
    });
    const plus = button(
        gettext("Insert a block"),
        icon("plus"),
        () =>
            editor.update(
                () => {
                    const line = $line();
                    if (line) line.selectEnd().insertText("/");
                },
                { onUpdate: () => editor.focus() },
            ),
        {
            className:
                "absolute left-[max(2px,calc(50%-408px))] grid size-8.5 place-items-center rounded-full " +
                "border border-zinc-200 text-muted hover:border-current hover:text-accent " +
                "max-[820px]:right-4 max-[820px]:left-auto dark:border-zinc-700",
            hidden: true,
        },
    );
    // The press must not take the focus, and with it the cursor, from the editor.
    for (const element of [list, plus])
        element.addEventListener("mousedown", (event) => event.preventDefault());
    shell.append(plus, list);

    let found = [],
        active = 0,
        dismissed = null,
        lineKey = null;
    const root = () => editor.getRootElement();

    function close() {
        list.hidden = true;
        found = [];
        for (const name of ["aria-controls", "aria-activedescendant"])
            root()?.removeAttribute(name);
    }

    function mark(index) {
        active = (index + found.length) % found.length;
        [...list.querySelectorAll("[role=option]")].forEach((option, position) =>
            option.setAttribute("aria-selected", position === active),
        );
        showOption(list, list.children[active]);
        root().setAttribute("aria-activedescendant", `block-menu-${active}`);
    }

    function choose(index) {
        const item = found[index];
        let key;
        close();
        editor.update(
            () => {
                const line = $line();
                if (!line) return;

                line.clear();
                line.select();
                item.run?.(line);
                key = line.getKey();
            },
            { onUpdate: () => item.after?.(key) },
        );
    }

    function render(query, line, place) {
        found = items.filter(
            (item) =>
                (item.places ?? ["text"]).includes(place) &&
                [item.label, ...item.words].some((word) => word.toLowerCase().includes(query)),
        );
        if (!found.length) return close();

        list.replaceChildren(
            ...found.map((item, index) =>
                el(
                    "div",
                    {
                        id: `block-menu-${index}`,
                        role: "option",
                        className:
                            "group flex cursor-pointer items-center gap-3 rounded-lg px-3 py-0.75 aria-selected:popup-active pointer-coarse:py-2",
                        onclick: () => choose(index),
                        onmousemove: () => {
                            if (active !== index) mark(index);
                        },
                    },
                    icon(item.icon, "size-5 text-muted group-aria-selected:text-accent"),
                    el("span", {}, item.label),
                    el("kbd", { className: "ml-auto font-mono text-xs text-muted" }, item.hint ?? ""),
                ),
            ),
        );
        list.hidden = false;
        root().setAttribute("aria-controls", "block-menu");

        const box = line.getBoundingClientRect(),
            shellBox = shell.getBoundingClientRect();
        // Without the limit from the last time, to measure the full height.
        list.style.maxHeight = "";
        list.classList.remove(...COLUMNS);
        let { isAbove, room } = roomFor(list.offsetHeight, box);
        // In the middle of a low window, all blocks fit only side by side.
        if (room < list.offsetHeight && innerWidth - box.left > COLUMNS_WIDTH) {
            list.classList.add(...COLUMNS);
            ({ isAbove, room } = roomFor(list.offsetHeight, box));
        }
        list.style.maxHeight = `${Math.max(room, 120)}px`;
        const top = isAbove ? box.top - list.offsetHeight - 8 : box.bottom + 8;
        list.style.left = `${box.left - shellBox.left}px`;
        list.style.top = `${top - shellBox.top}px`;
        mark(0);
    }

    /** The plus stands left of the text, or in the gap between the text and a box at a side. */
    function placePlus(line) {
        const { top, bottom } = line.getBoundingClientRect(),
            around = shell.getBoundingClientRect();
        // A narrow window shows every box in the width of the text.
        const float = (box) => getComputedStyle(box).float;
        const own = line.closest("aside");
        let left;
        if (own && float(own) !== "none")
            left = own.getBoundingClientRect().left - plus.offsetWidth - 1;
        else {
            const beside = [...root().querySelectorAll("[data-position=left]")]
                .filter((box) => float(box) === "left")
                .map((box) => box.getBoundingClientRect())
                .find((box) => box.top < bottom && top < box.bottom);
            if (beside) left = beside.right + 1;
        }

        plus.style.left = left === undefined ? "" : `${Math.max(left - around.left, 2)}px`;
        plus.style.top = `${top - around.top}px`;
    }

    function update({ editorState }) {
        const line = editorState.read(() => {
            const block = $line();
            return (
                block && {
                    key: block.getKey(),
                    text: block.getTextContent(),
                    place: $placeOf(block),
                }
            );
        });
        const element = line && editor.getElementByKey(line.key);
        if (line?.key !== lineKey || !line?.text.startsWith("/")) dismissed = null;
        lineKey = line?.key ?? null;

        plus.hidden = !line || line.text !== "" || line.place === "cell" || !editor.isEditable();
        if (!plus.hidden) placePlus(element);

        const query = line?.text.match(/^\/([^\s/]*(?: [^\s/]+)?)$/)?.[1];
        if (query === undefined || dismissed) close();
        else render(query.toLowerCase(), element, line.place);
    }

    const key = (command, action) =>
        editor.registerCommand(
            command,
            (event) => {
                if (list.hidden) return false;

                event?.preventDefault();
                action();
                return true;
            },
            COMMAND_PRIORITY_CRITICAL,
        );

    return mergeRegister(
        editor.registerUpdateListener(update),
        key(KEY_ARROW_DOWN_COMMAND, () => mark(active + 1)),
        key(KEY_ARROW_UP_COMMAND, () => mark(active - 1)),
        key(KEY_ENTER_COMMAND, () => choose(active)),
        key(KEY_TAB_COMMAND, () => choose(active)),
        key(KEY_ESCAPE_COMMAND, () => {
            dismissed = true;
            close();
        }),
    );
}
