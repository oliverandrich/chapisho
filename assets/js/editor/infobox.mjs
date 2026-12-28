// SPDX-License-Identifier: AGPL-3.0-or-later
// The box beside the text. It holds headings, paragraphs and lists, which Lexical edits.
import {
    $applyNodeReplacement,
    $createParagraphNode,
    $getSelection,
    $isHeadingNode,
    $isListNode,
    $isParagraphNode,
    $isQuoteNode,
    $isRangeSelection,
    COMMAND_PRIORITY_LOW,
    ElementNode,
    enumValue,
    INSERT_PARAGRAPH_COMMAND,
    nodeSchema,
    withField,
} from "../../vendor/lexical/lexical.mjs";
import { el } from "./dom.mjs";

const POSITIONS = ["regular", "left", "right"];
export const BOX_HEADING = "h3";

/** Headings get one size, quotes become paragraphs, and other blocks move below the box. */
function $tidy(box) {
    const others = [];
    for (const child of box.getChildren()) {
        if ($isHeadingNode(child)) {
            if (child.getTag() !== BOX_HEADING) child.setTag(BOX_HEADING);
        } else if ($isQuoteNode(child)) child.replace($createParagraphNode(), true);
        else if (!$isParagraphNode(child) && !$isListNode(child) && !child.isInline())
            others.push(child);
    }
    // Each one goes directly below the box, so the last one is first.
    for (const child of others.reverse()) box.insertAfter(child);

    if (box.isEmpty()) box.append($createParagraphNode());
}

export class InfoboxNode extends ElementNode {
    __position = "regular";

    $config() {
        return this.config("infobox", {
            extends: ElementNode,
            children: "block",
            json: nodeSchema()({
                position: withField(enumValue(POSITIONS), { field: "__position" }),
            }),
            $transform: $tidy,
        });
    }

    /** Lexical then treats the lines of the box like those of the page. */
    isShadowRoot() {
        return true;
    }

    createDOM() {
        const dom = el("aside", {
            className:
                "rounded-xl border border-zinc-200 bg-zinc-50 px-5.5 py-4.5 text-[0.95em] " +
                "dark:border-zinc-800 dark:bg-zinc-900 [&>*+*]:mt-3 [&>h3]:mb-0 [&>h3]:pt-0 " +
                "[&>h3]:text-[1.12em]/snug [&>h3+*]:mt-1.5",
        });
        // editor.css lets the text flow around it.
        dom.dataset.position = this.__position;
        return dom;
    }

    updateDOM(previous, dom) {
        dom.dataset.position = this.__position;
        return false;
    }

    /** Backspace at the start takes the box away and keeps its lines, as in a quote. */
    collapseAtStart() {
        for (const child of this.getChildren()) this.insertBefore(child);
        this.remove();
        return true;
    }
}

export const $infobox = () =>
    $applyNodeReplacement(new InfoboxNode()).append($createParagraphNode());

export const $isInfobox = (node) => node instanceof InfoboxNode;

/** The box around a node, or nothing. */
export const $boxAround = (node) => node.getParents().find($isInfobox);

/** Enter on an empty line at the end of a box goes on below it. */
export function registerInfobox(editor) {
    return editor.registerCommand(
        INSERT_PARAGRAPH_COMMAND,
        () => {
            const selection = $getSelection();
            if (!$isRangeSelection(selection) || !selection.isCollapsed()) return false;

            const line = selection.anchor.getNode();
            const box = line.getParent();
            const isLast = $isInfobox(box) && box.getChildrenSize() > 1 && !line.getNextSibling();
            if (!isLast || !$isParagraphNode(line) || !line.isEmpty()) return false;

            box.insertAfter(line);
            line.select();
            return true;
        },
        COMMAND_PRIORITY_LOW,
    );
}
