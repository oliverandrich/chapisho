// SPDX-License-Identifier: AGPL-3.0-or-later
// The blocks that hold others: the box beside the text, quotes and tables. Lexical edits their lines.
import {
    $applyNodeReplacement,
    $createParagraphNode,
    $createQuoteNode,
    $getSelection,
    $isHeadingNode,
    $isListNode,
    $isParagraphNode,
    $isQuoteNode,
    $isRangeSelection,
    $isTableNode,
    $isTextNode,
    COMMAND_PRIORITY_LOW,
    DELETE_CHARACTER_COMMAND,
    ElementNode,
    enumValue,
    INSERT_PARAGRAPH_COMMAND,
    mergeRegister,
    nodeSchema,
    QuoteContainerNode,
    withField,
} from "../../vendor/lexical/lexical.mjs";
import { el, gettext } from "./dom.mjs";

export const POSITIONS = ["regular", "left", "right"];
export const BOX_HEADING = "h3";

/** Keep paragraphs and lists, in a box also headings of one size, and in a quote one source at its
 * end. A quote inside leaves its lines, and other blocks move below. */
function $tidy(container) {
    const others = [],
        sources = [];
    for (const child of container.getChildren()) {
        if ($isHeadingNode(child)) {
            if (!$isInfobox(container)) child.replace($createParagraphNode(), true);
            else if (child.getTag() !== BOX_HEADING) child.setTag(BOX_HEADING);
        } else if ($isQuoteNode(child)) child.collapseAtStart();
        else if ($isQuoteSource(child)) sources.push(child);
        else if (!$isParagraphNode(child) && !$isListNode(child) && !child.isInline())
            others.push(child);
    }
    // Each one goes directly below, so the last one is first.
    for (const child of others.reverse()) container.insertAfter(child);

    const source = $isQuoteNode(container) ? sources.shift() : null;
    for (const child of sources) child.collapseAtStart();
    if (source?.getNextSibling()) container.append(source);

    const first = container.getFirstChild();
    if (!first) container.append($createParagraphNode());
    else if (first.is(source)) source.insertBefore($createParagraphNode());
}

/** The last line of a quote, which names a person or a work. */
export class QuoteSourceNode extends ElementNode {
    $config() {
        return this.config("quote-source", { extends: ElementNode });
    }

    createDOM() {
        const dom = el("p", {
            className:
                "relative pl-[1.4em] text-[0.85em] text-muted not-italic before:absolute " +
                "before:left-0 before:content-['—'] after:pointer-events-none after:absolute " +
                "after:top-0 after:left-[1.4em] after:text-faint " +
                "has-[>br:only-child]:after:content-[attr(data-placeholder)]",
        });
        dom.dataset.placeholder = gettext("Name or source");
        return dom;
    }

    updateDOM() {
        return false;
    }

    /** Enter goes on below the quote. */
    insertNewAfter(_selection, restoreSelection = true) {
        const paragraph = $createParagraphNode();
        const quote = this.getParent();
        ($isQuoteNode(quote) ? quote : this).insertAfter(paragraph, restoreSelection);
        return paragraph;
    }

    /** Backspace at the start makes it a paragraph of the quote. */
    collapseAtStart() {
        this.replace($createParagraphNode(), true);
        return true;
    }
}

export const $quoteSource = () => $applyNodeReplacement(new QuoteSourceNode());

export const $isQuoteSource = (node) => node instanceof QuoteSourceNode;

export class InfoboxNode extends ElementNode {
    __position = "regular";

    $config() {
        return this.config("infobox", {
            extends: ElementNode,
            children: "block",
            json: nodeSchema()({
                position: withField(enumValue(POSITIONS), { field: "__position" }),
            }),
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

export const $infobox = () => $applyNodeReplacement(new InfoboxNode());

export const $isInfobox = (node) => node instanceof InfoboxNode;

export const $isContainer = (node) =>
    $isInfobox(node) || $isQuoteNode(node) || $isTableNode(node);

/** The box, quote or table around a node, or nothing. */
export const $containerAround = (node) => node.getParents().find($isContainer);

/** Whether the node is in a cell, which holds lines but no blocks. */
export const $isInTable = (node) => $isTableNode($containerAround(node));

/** The selected text nodes. After "Select all", anchor and focus are at the root, not in a line. */
export const $selectedTexts = (selection) => selection.getNodes().filter($isTextNode);

/** Put the selected blocks into one quote. If the selection starts in a quote, take that away. */
export function $toggleQuote() {
    const selection = $getSelection();
    if (!$isRangeSelection(selection)) return;

    const [text] = $selectedTexts(selection);
    const quote = text && $containerAround(text);
    if ($isQuoteNode(quote)) {
        quote.collapseAtStart();
        return;
    }
    // Not getTopLevelElement(), which returns a line inside of a container, not the container.
    const blocks = selection.getNodes().map((node) => [node, ...node.getParents()].at(-2));
    const [first, ...others] = new Set(blocks.filter(Boolean));
    const created = $createQuoteNode();
    first.insertBefore(created);
    created.append(first, ...others);
}

export function registerContainers(editor) {
    return mergeRegister(
        editor.registerNodeTransform(InfoboxNode, $tidy),
        editor.registerNodeTransform(QuoteContainerNode, $tidy),
        // Such as after the quote around it was taken away.
        editor.registerNodeTransform(QuoteSourceNode, (source) => {
            if (!$isQuoteNode(source.getParent())) source.collapseAtStart();
        }),
        // Lexical would join the source with the line above.
        editor.registerCommand(
            DELETE_CHARACTER_COMMAND,
            (isBackward) => {
                const selection = $getSelection();
                if (!isBackward || !$isRangeSelection(selection) || !selection.isCollapsed())
                    return false;

                const { anchor } = selection;
                const node = anchor.getNode();
                const source = [node, ...node.getParents()].find($isQuoteSource);
                const isAtStart =
                    !anchor.offset && (node.is(source) || node.is(source?.getFirstDescendant()));
                return isAtStart && source.collapseAtStart();
            },
            COMMAND_PRIORITY_LOW,
        ),
        // Enter on an empty line at the end goes on below.
        editor.registerCommand(
            INSERT_PARAGRAPH_COMMAND,
            () => {
                const selection = $getSelection();
                if (!$isRangeSelection(selection) || !selection.isCollapsed()) return false;

                const line = selection.anchor.getNode();
                const parent = line.getParent();
                const next = line.getNextSibling();
                const isLast =
                    $isContainer(parent) &&
                    line.getPreviousSibling() &&
                    (!next || $isQuoteSource(next));
                if (!isLast || !$isParagraphNode(line) || !line.isEmpty()) return false;

                parent.insertAfter(line);
                line.select();
                return true;
            },
            COMMAND_PRIORITY_LOW,
        ),
    );
}
