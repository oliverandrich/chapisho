// SPDX-License-Identifier: AGPL-3.0-or-later
// The editor of posts and pages.
import {
    $createCodeNode,
    $createHeadingNode,
    $createHorizontalRuleNode,
    $createParagraphNode,
    $createQuoteNode,
    $getNearestNodeFromDOMNode,
    $getRoot,
    $getSelection,
    $insertNodes,
    $isCodeNode,
    $isListItemNode,
    $isNodeSelection,
    $isParagraphNode,
    $isRangeSelection,
    $setSelection,
    buildEditorFromExtensions,
    configExtension,
    CLICK_COMMAND,
    CodeExtension,
    COMMAND_PRIORITY_HIGH,
    COMMAND_PRIORITY_LOW,
    defineExtension,
    DRAG_DROP_PASTE,
    HistoryExtension,
    HorizontalRuleExtension,
    HorizontalRuleNode,
    INDENT_CONTENT_COMMAND,
    INSERT_ORDERED_LIST_COMMAND,
    INSERT_UNORDERED_LIST_COMMAND,
    KEY_ARROW_DOWN_COMMAND,
    KEY_ENTER_COMMAND,
    KEY_TAB_COMMAND,
    LinkExtension,
    ListExtension,
    OUTDENT_CONTENT_COMMAND,
    PASTE_COMMAND,
    QuoteContainerReplacementExtension,
    registerMarkdownShortcuts,
    SKIP_DOM_SELECTION_TAG,
    RichTextExtension,
    TableExtension,
    TableNode,
    TRANSFORMERS,
} from "../../vendor/lexical/lexical.mjs";
import {
    $bookmark,
    $diagram,
    $embed,
    $gallery,
    $html,
    $image,
    $selectBlock,
    $series,
    addPictures,
    BookmarkNode,
    DiagramNode,
    EmbedNode,
    GalleryNode,
    HtmlNode,
    ImageNode,
    isBlock,
    SeriesNode,
    setPicture,
    SocialPostNode,
    uploadInto,
    redrawBlocks,
} from "./blocks.mjs";
import { registerAutolink } from "./autolink.mjs";
import { isEmbeddable } from "./embed_code.mjs";
import { registerBlockBar } from "./blockbar.mjs";
import { data } from "./data.mjs";
import { gettext } from "./dom.mjs";
import {
    $containerAround,
    $isInTable,
    $infobox,
    $isContainer,
    $isQuoteSource,
    $quoteSource,
    BOX_HEADING,
    InfoboxNode,
    QuoteSourceNode,
    registerContainers,
} from "./containers.mjs";
import { registerHighlighting } from "./highlight.mjs";
import { registerLanguages } from "./language.mjs";
import { askForMarkdown } from "./markdown.mjs";
import { registerMenu } from "./menu.mjs";
import { PlainTextPaste } from "./paste.mjs";
import { registerSelectAll } from "./select_all.mjs";
import { $placeTable, registerTable } from "./table.mjs";
import { registerToolbar } from "./toolbar.mjs";

const BLOCKS = [
    ImageNode,
    GalleryNode,
    EmbedNode,
    DiagramNode,
    HtmlNode,
    BookmarkNode,
    SocialPostNode,
    InfoboxNode,
    SeriesNode,
];
// The places of the menu for what a box and a quote may hold too.
const EVERYWHERE = ["text", "box", "quote", "sourced quote"];

/** Typing `---` draws a divider. */
const divider = {
    type: "element",
    dependencies: [HorizontalRuleNode],
    regExp: /^(---|\*\*\*)\s?$/,
    export: () => null,
    replace: (paragraph) => {
        const rule = $createHorizontalRuleNode();
        if (paragraph.getNextSibling()) paragraph.replace(rule);
        else paragraph.insertBefore(rule);
    },
};

/** How deep Tab nests a list. The renderer refuses more than 30 levels. */
const MAX_INDENT = 8;

/** Whether every list item of the selection can move. Null outside of lists, where Tab leaves the text. */
function $canIndent(selection, isOutdent) {
    if (!$isRangeSelection(selection)) return null;

    const items = selection
        .getNodes()
        .map((node) => [node, ...node.getParents()].find($isListItemNode));
    if (!items.every(Boolean)) return null;
    return items.every((item) =>
        isOutdent ? item.getIndent() > 0 : item.getIndent() < MAX_INDENT,
    );
}

/** The code block, box or quote at the end of the text, if the cursor is at its very end. */
function $finishedBlock() {
    const selection = $getSelection();
    const last = $getRoot().getLastChild();
    if (!$isRangeSelection(selection) || !selection.isCollapsed()) return null;
    if (!$isCodeNode(last) && !$isContainer(last)) return null;

    const { anchor } = selection;
    const node = anchor.getNode();
    const isAtEnd =
        anchor.type === "text"
            ? node.is(last.getLastDescendant()) && anchor.offset === node.getTextContentSize()
            : (node.is(last) || node.is(last.getLastDescendant())) &&
              anchor.offset === node.getChildrenSize();
    return isAtEnd ? last : null;
}

/** Put a block in place of the line, with a paragraph below to go on writing. */
function $place(line, block) {
    line.replace(block);
    if (!block.getNextSibling()) block.insertAfter($createParagraphNode());

    $selectBlock(block);
}

/** Put a box or quote in place of the line, with an empty line inside. */
function $enclose(line, container) {
    const paragraph = $createParagraphNode();
    line.replace(container);
    container.append(paragraph);
    paragraph.select();
}

function $become(line, block) {
    line.replace(block);
    block.select();
}

/** The stored state. A new photo post begins with a gallery, everything else with a paragraph. */
function $start(state, kind) {
    if (state?.root) return { $initialEditorState: JSON.stringify(state) };
    if (kind !== "photo") return {};
    return { $initialEditorState: () => $getRoot().append($gallery(), $createParagraphNode()) };
}

export function mountEditor(root, { state, kind, onChange }) {
    const shell = root.parentElement;
    const editor = buildEditorFromExtensions(
        defineExtension({
            name: "chapisho",
            namespace: "chapisho",
            nodes: [...BLOCKS, QuoteSourceNode],
            theme: {
                blockCursor: "block-caret",
                heading: {
                    h2: "pt-[0.7em] mb-[0.45em] text-[1.7rem]/tight font-bold tracking-tight",
                    h3: "pt-[0.6em] mb-[0.4em] text-[1.32rem]/tight font-bold",
                },
                quote: "border-l-3 border-accent pl-5 italic [&>*+*]:mt-3",
                list: {
                    ul: "list-disc pl-6",
                    ol: "list-decimal pl-6",
                    listitem: "my-1",
                    nested: { listitem: "list-none" },
                },
                link: "text-accent underline underline-offset-3",
                // The first lines of the code flow around its label.
                code:
                    "block rounded-lg bg-zinc-100 px-4.5 py-4 font-mono text-[15px]/relaxed whitespace-pre-wrap " +
                    "before:pointer-events-none before:float-right before:-mt-0.5 before:-mr-2 before:ml-2 " +
                    "before:min-w-20 before:pr-6 before:pl-2 before:py-0.5 before:text-right before:font-sans " +
                    "before:text-[0.8125rem]/normal before:text-muted before:content-[attr(data-label)] " +
                    "data-[label='']:before:hidden dark:bg-zinc-800",
                hr:
                    "relative h-8 cursor-pointer rounded-lg border-0 after:absolute after:inset-x-0 " +
                    "after:top-1/2 after:border-t after:border-zinc-200 dark:after:border-zinc-700 " +
                    "[&.selected]:outline-2 [&.selected]:outline-accent",
                // A full grid, unlike on the blog, so that empty cells are visible. A wide table scrolls.
                tableScrollableWrapper: "overflow-x-auto",
                table: "w-full border-collapse text-[0.9em]/relaxed",
                tableCell:
                    "min-w-16 border border-zinc-300 px-3 py-2 text-left align-top font-normal break-normal " +
                    "data-[align=center]:text-center data-[align=right]:text-right dark:border-zinc-600",
                tableCellHeader: "bg-zinc-100 font-semibold dark:bg-zinc-800",
                tableCellSelected: "bg-accent/15!",
                tableSelection: "selection:bg-transparent",
                text: {
                    bold: "font-bold",
                    italic: "italic",
                    code: "rounded bg-zinc-100 px-1.5 py-0.5 font-mono text-[0.88em] dark:bg-zinc-800",
                    strikethrough: "line-through",
                    underline: "underline",
                    // Both set the same property, so one of them would hide the other.
                    underlineStrikethrough: "[text-decoration-line:underline_line-through]!",
                },
            },
            onError: (error) => {
                throw error;
            },
            ...$start(state, kind),
            dependencies: [
                RichTextExtension,
                QuoteContainerReplacementExtension,
                HistoryExtension,
                ListExtension,
                CodeExtension,
                HorizontalRuleExtension,
                LinkExtension,
                configExtension(TableExtension, {
                    hasCellBackgroundColor: false,
                    hasCellMerge: false,
                }),
                PlainTextPaste,
            ],
        }),
    );

    const inBlock = (selector) => () =>
        document.querySelector(`#${root.id} .selected ${selector}`)?.focus();
    const items = [
        {
            label: gettext("Image"),
            words: ["image", "photo"],
            icon: "image",
            run: (at) => $place(at, $image()),
            after: inBlock("[data-upload]"),
        },
        {
            label: gettext("Gallery"),
            words: ["gallery"],
            icon: "images",
            run: (at) => $place(at, $gallery()),
            after: inBlock("[data-upload]"),
        },
        {
            label: gettext("Embed"),
            words: [
                "embed",
                "video",
                "youtube",
                "vimeo",
                "peertube",
                "tiktok",
                "post",
                "mastodon",
                "bluesky",
                "x",
                "twitter",
                "instagram",
                "facebook",
                "spotify",
                "map",
            ],
            icon: "square-play",
            run: (at) => $place(at, $embed()),
            after: inBlock("input"),
        },
        {
            label: gettext("Link card"),
            words: ["bookmark", "link", "card"],
            icon: "panel-right",
            run: (at) => $place(at, $bookmark()),
            after: inBlock("input"),
        },
        {
            label: gettext("Quote"),
            words: ["quote"],
            icon: "text-quote",
            hint: ">",
            run: (at) => $enclose(at, $createQuoteNode()),
        },
        {
            label: gettext("Info box"),
            words: ["info", "box", "aside", "note"],
            icon: "info",
            run: (at) => $enclose(at, $infobox()),
        },
        {
            // Elsewhere the toolbar offers headings of two sizes.
            label: gettext("Heading"),
            words: ["heading", "title"],
            icon: "heading",
            hint: "##",
            places: ["box"],
            run: (at) => $become(at, $createHeadingNode(BOX_HEADING)),
        },
        {
            label: gettext("List"),
            words: ["list", "bullet"],
            icon: "list",
            hint: "-",
            places: EVERYWHERE,
            run: () => editor.dispatchCommand(INSERT_UNORDERED_LIST_COMMAND),
        },
        {
            label: gettext("Numbered list"),
            words: ["numbered"],
            icon: "list-ordered",
            hint: "1.",
            places: EVERYWHERE,
            run: () => editor.dispatchCommand(INSERT_ORDERED_LIST_COMMAND),
        },
        {
            label: gettext("Source"),
            words: ["source", "name", "author", "cite"],
            icon: "user",
            places: ["quote"],
            run: (at) => $become(at, $quoteSource()),
        },
        {
            label: gettext("Table"),
            words: ["table", "grid"],
            icon: "table",
            run: $placeTable,
        },
        {
            label: gettext("Code"),
            words: ["code"],
            icon: "code",
            hint: "```",
            run: (at) => $become(at, $createCodeNode()),
        },
        {
            label: gettext("Diagram"),
            words: ["diagram", "mermaid", "chart"],
            icon: "workflow",
            hint: "```mermaid",
            run: (at) => $place(at, $diagram()),
            after: inBlock("textarea"),
        },
        {
            label: "Markdown",
            words: ["markdown", "md", "import"],
            icon: "file-down",
            after: (line) => askForMarkdown(editor, line),
        },
        // The server refuses the block from others.
        ...(data.mayCode
            ? [
                  {
                      label: "HTML",
                      words: ["html", "css", "javascript", "code"],
                      icon: "code-xml",
                      run: (at) => $place(at, $html()),
                      after: inBlock("textarea"),
                  },
              ]
            : []),
        // A page belongs to no series.
        ...(data.kind
            ? [
                  {
                      label: gettext("Series"),
                      words: ["series", "parts"],
                      icon: "library",
                      run: (at) => $place(at, $series()),
                  },
              ]
            : []),
        {
            label: gettext("Divider"),
            words: ["divider", "line", "hr"],
            icon: "minus",
            hint: "---",
            run: (at) => {
                const rule = $createHorizontalRuleNode();
                at.insertBefore(rule);
            },
        },
    ];

    // A click below the last block goes on with a paragraph there. The extension of Lexical for it
    // prevents the press, and with it a selection that begins below code or a quote.
    const isBelow = ({ target, clientY }) =>
        target === root && clientY > (root.lastElementChild?.getBoundingClientRect().bottom ?? 0);
    let isPressedBelow = false;
    root.addEventListener("mousedown", (event) => {
        isPressedBelow = isBelow(event);
    });
    root.addEventListener("click", (event) => {
        // Somebody who selects text may release the button below it, which is a click there too.
        if (!isPressedBelow || !isBelow(event) || event.shiftKey) return;

        editor.update(() => {
            const last = $getRoot().getLastChild();
            if (!last || $isParagraphNode(last)) return;

            const paragraph = $createParagraphNode();
            last.insertAfter(paragraph);
            paragraph.select();
        });
    });

    root.dataset.placeholder = gettext("Start writing, or type / to insert a block");
    root.setAttribute("aria-label", gettext("Content"));
    root.setAttribute("aria-multiline", "true");

    editor.registerUpdateListener(({ editorState, dirtyElements, dirtyLeaves }) => {
        editorState.read(() => {
            const first = $getRoot().getFirstChild();
            root.classList.toggle(
                "empty",
                $getRoot().getChildrenSize() <= 1 &&
                    (!first || ($isParagraphNode(first) && first.isEmpty())),
            );

            const selection = $getSelection();
            const chosen = new Set(
                $isNodeSelection(selection)
                    ? selection.getNodes().map((node) => node.getKey())
                    : [],
            );
            for (const node of $getRoot().getChildren())
                if (isBlock(node))
                    editor
                        .getElementByKey(node.getKey())
                        ?.classList.toggle("selected", chosen.has(node.getKey()));
        });
        if (dirtyElements.size || dirtyLeaves.size) onChange();
    });
    // Lexical keeps a selected block, whose bar would stay while somebody writes the title.
    // The dialogs are outside of the page's main part, so a block stays selected for them.
    root.closest("[data-editor]").addEventListener("focusin", ({ target }) => {
        if (shell.contains(target)) return;

        editor.update(
            () => {
                if ($isNodeSelection($getSelection())) $setSelection(null);
            },
            { tag: SKIP_DOM_SELECTION_TAG },
        );
    });
    registerMenu(editor, shell, items);
    registerToolbar(editor, shell, { $toCard: (line, url) => $place(line, $bookmark(url)) });
    registerAutolink(editor);
    registerContainers(editor);
    registerTable(editor);
    registerSelectAll(editor);
    // The bar sets the width of the code and changes a table. The other button stands in its corner.
    registerBlockBar(editor, shell);
    registerLanguages(editor, shell);
    registerHighlighting(editor);
    // A pasted page may hold them inside of a quote, a list or code, where no reader could see them.
    for (const kind of [HorizontalRuleNode, TableNode, ...BLOCKS]) {
        editor.registerNodeTransform(kind, (node) => {
            const top = node.getTopLevelElement();
            if (top && !top.is(node)) top.insertAfter(node);
        });
    }
    const $startDiagram = (line, rest = []) => {
        if (rest.length) line.insertAfter($createParagraphNode().append(...rest));
        $place(line, $diagram());
        // Not before Lexical has drawn the block.
        setTimeout(inBlock("textarea"));
    };
    /** Typing "```mermaid" and a blank starts a diagram. For TRANSFORMERS it would be code. */
    const diagram = {
        type: "element",
        dependencies: [DiagramNode],
        regExp: /^```mermaid\s/,
        export: () => null,
        replace: $startDiagram,
    };
    // Many people type a dash before a name. In the source of a quote it starts no list, and a cell
    // holds neither lists nor other blocks.
    const shortcuts = [divider, diagram, ...TRANSFORMERS].map(({ replace, ...rest }) =>
        replace
            ? {
                  ...rest,
                  replace(line, ...others) {
                      if ($isQuoteSource(line)) return false;
                      if (rest.type !== "text-match" && $isInTable(line)) return false;
                      return replace(line, ...others);
                  },
              }
            : rest,
    );
    registerMarkdownShortcuts(editor, shortcuts);
    editor.registerCommand(
        KEY_ENTER_COMMAND,
        (event) => {
            const selection = $getSelection();
            if (!$isRangeSelection(selection) || !selection.isCollapsed()) return false;

            const line = selection.anchor.getNode().getTopLevelElement();
            if (!$isParagraphNode(line) || line.getTextContent() !== "```mermaid") return false;
            if ($isInTable(line)) return false;

            event?.preventDefault();
            $startDiagram(line);
            return true;
        },
        COMMAND_PRIORITY_HIGH,
    );

    editor.registerCommand(
        CLICK_COMMAND,
        (event) => {
            const node = $getNearestNodeFromDOMNode(event.target);
            if (!isBlock(node)) return false;

            $selectBlock(node);
            return true;
        },
        COMMAND_PRIORITY_LOW,
    );

    editor.registerCommand(
        KEY_ENTER_COMMAND,
        (event) => {
            const selection = $getSelection();
            if (!$isNodeSelection(selection) || event?.target !== root) return false;

            event.preventDefault();
            const paragraph = $createParagraphNode();
            selection.getNodes().at(-1).insertAfter(paragraph);
            paragraph.select();
            return true;
        },
        COMMAND_PRIORITY_LOW,
    );

    editor.registerCommand(
        KEY_ARROW_DOWN_COMMAND,
        (event) => {
            const block = event.shiftKey ? null : $finishedBlock();
            if (!block) return false;

            event.preventDefault();
            const paragraph = $createParagraphNode();
            block.insertAfter(paragraph);
            paragraph.select();
            return true;
        },
        COMMAND_PRIORITY_LOW,
    );

    editor.registerCommand(
        KEY_TAB_COMMAND,
        (event) => {
            const canIndent = $canIndent($getSelection(), event.shiftKey);
            if (canIndent === null || (event.shiftKey && !canIndent)) return false;

            event.preventDefault();
            if (canIndent)
                editor.dispatchCommand(
                    event.shiftKey ? OUTDENT_CONTENT_COMMAND : INDENT_CONTENT_COMMAND,
                    undefined,
                );
            return true;
        },
        COMMAND_PRIORITY_LOW,
    );

    editor.registerCommand(
        PASTE_COMMAND,
        (event) => {
            const text = event.clipboardData?.getData("text/plain").trim() ?? "";
            const selection = $getSelection();
            if (!isEmbeddable(text) || !$isRangeSelection(selection) || !selection.isCollapsed())
                return false;

            const at = selection.anchor.getNode().getTopLevelElement();
            if (!$isParagraphNode(at) || at.getTextContent() || $containerAround(at)) return false;

            event.preventDefault();
            $place(at, $embed(text));
            return true;
        },
        COMMAND_PRIORITY_HIGH,
    );

    editor.registerCommand(
        DRAG_DROP_PASTE,
        (files) => {
            const pictures = files.filter((file) => file.type.startsWith("image/"));
            if (!pictures.length) return false;

            const node = pictures.length > 1 ? $gallery() : $image();
            const selection = $getSelection();
            const at = $isNodeSelection(selection) ? selection.getNodes()[0] : null;
            if (at) at.insertAfter(node);
            else {
                const line = $isRangeSelection(selection)
                    ? selection.anchor.getNode().getTopLevelElement()
                    : $getRoot().getLastChild();
                const paragraph = (line && $containerAround(line)) ?? line;
                if ($isParagraphNode(paragraph) && paragraph.isEmpty()) $place(paragraph, node);
                else if (paragraph) paragraph.insertAfter(node);
                else $insertNodes([node]);
            }
            const key = node.getKey();
            setTimeout(() =>
                uploadInto(editor, key, pictures, pictures.length > 1 ? addPictures : setPicture),
            );
            return true;
        },
        COMMAND_PRIORITY_LOW,
    );

    // Only now, since a text typed before would be lost.
    root.contentEditable = "true";
    editor.setRootElement(root);
    return {
        focus: () => editor.focus(),
        /** Leave the text to be read and copied. */
        freeze: () => {
            editor.setEditable(false);
            root.contentEditable = "false";
            for (const field of root.querySelectorAll("input, textarea")) field.readOnly = true;
        },
        state: () => editor.getEditorState().toJSON(),
        redrawImages: () => redrawBlocks(editor),
    };
}
