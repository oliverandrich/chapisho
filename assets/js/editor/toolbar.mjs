// SPDX-License-Identifier: AGPL-3.0-or-later
// The toolbar for selected text.
import {
    $createHeadingNode,
    $createParagraphNode,
    $getSelection,
    $isCodeNode,
    $isHeadingNode,
    $isLinkNode,
    $isParagraphNode,
    $isQuoteNode,
    $isRangeSelection,
    $isTableNode,
    $isTextNode,
    $setBlocksType,
    COMMAND_PRIORITY_NORMAL,
    FORMAT_TEXT_COMMAND,
    KEY_DOWN_COMMAND,
    mergeRegister,
    TOGGLE_LINK_COMMAND,
} from "../../vendor/lexical/lexical.mjs";
import { button, el, gettext, icon, TOOL, toolGroup } from "./dom.mjs";
import {
    $containerAround,
    $isInfobox,
    $selectedTexts,
    $toggleQuote,
    BOX_HEADING,
} from "./containers.mjs";

// Underlined text looks like a link, so it has a shortcut only.
const FORMATS = ["bold", "italic", "strikethrough", "code"];

export function safeUrl(text) {
    if (/\s/.test(text)) return null;

    const url = /^[a-z][a-z0-9+.-]*:/i.test(text) || /^[/#]/.test(text) ? text : `https://${text}`;
    return /^(https?:|mailto:|\/|#)/i.test(url) ? url : null;
}

/** The address of a web page from what somebody typed, or nothing. */
export function pageUrl(text) {
    // Browsers accept other slashes at the start, but the server finds no host behind them.
    const url = text && safeUrl(text)?.replace(/^(https?:)[\\/]*/i, "$1//");
    return url && /^https?:/i.test(url) && URL.canParse(url) ? url : null;
}

/** The address of the page that `line` links to, if it holds nothing else. */
function $onlyLink(line) {
    if (!$isParagraphNode(line)) return null;

    const [link, ...others] = line
        .getChildren()
        .filter((node) => !$isTextNode(node) || node.getTextContent().trim());
    return !others.length && $isLinkNode(link) ? pageUrl(link.getURL()) : null;
}

/** The toolbar over selected text. On touch screens CSS docks it to the lower edge.
 * `$toCard` puts a card for a page in place of a line. Without it, the text has no blocks, and the
 * bar no buttons for them. */
export function registerToolbar(editor, shell, { $toCard } = {}) {
    const hasBlocks = Boolean($toCard);
    const format = (name) => () => editor.dispatchCommand(FORMAT_TEXT_COMMAND, name);
    const toggle = (kind, $create) => () =>
        editor.update(() =>
            $setBlocksType($getSelection(), () =>
                current().block === kind ? $createParagraphNode() : $create(),
            ),
        );
    const BUTTON = { className: TOOL };
    const controls = {
        bold: button(gettext("Bold"), icon("bold"), format("bold"), BUTTON),
        italic: button(gettext("Italic"), icon("italic"), format("italic"), BUTTON),
        strikethrough: button(
            gettext("Strikethrough"),
            icon("strikethrough"),
            format("strikethrough"),
            BUTTON,
        ),
        code: button(gettext("Code"), icon("code"), format("code"), BUTTON),
        link: button(gettext("Link"), icon("link"), () => openLink(), BUTTON),
    };
    const blocks = hasBlocks && {
        h2: button(
            gettext("Heading"),
            icon("heading-2"),
            toggle("h2", () => $createHeadingNode("h2")),
            BUTTON,
        ),
        h3: button(
            gettext("Subheading"),
            icon("heading-3"),
            toggle("h3", () => $createHeadingNode("h3")),
            BUTTON,
        ),
        quote: button(
            gettext("Quote"),
            icon("text-quote"),
            () => editor.update($toggleQuote),
            BUTTON,
        ),
        card: button(
            gettext("Turn into a link card"),
            icon("panel-right"),
            () =>
                editor.update(() => {
                    const state = current();
                    if (state?.page) $toCard(state.top, state.page);
                }),
            BUTTON,
        ),
    };
    const buttons = el(
        "div",
        {
            // On a small phone the buttons share a width that is less than their usual one.
            className:
                "flex min-w-0 gap-0.5 pointer-coarse:flex-1 pointer-coarse:justify-center pointer-coarse:*:min-w-0 " +
                "pointer-coarse:[&_button]:w-10 pointer-coarse:[&_button]:min-w-0! pointer-coarse:[&_button]:px-0!",
        },
        toolGroup(controls.bold, controls.italic, controls.strikethrough, controls.code),
        ...(hasBlocks ? [toolGroup(blocks.h2, blocks.h3, blocks.quote)] : []),
        toolGroup(controls.link, ...(hasBlocks ? [blocks.card] : [])),
    );
    const address = el("input", {
        type: "text",
        className: "w-68 border-0 bg-transparent px-2.5 outline-none pointer-coarse:w-0 pointer-coarse:flex-1",
        inputMode: "url",
        placeholder: gettext("Paste or type a link"),
        "aria-label": gettext("Link address"),
    });
    const form = el(
        "div",
        { className: "flex gap-0.5 pointer-coarse:flex-1", hidden: true },
        address,
        button(gettext("Apply link"), icon("check"), () => applyLink(address.value.trim()), BUTTON),
        button(gettext("Remove link"), icon("trash-2"), () => applyLink(""), BUTTON),
    );
    const bar = el(
        "div",
        {
            className:
                "tool-bar absolute z-10 flex w-max gap-0.5 p-1 " +
                // place() sets the position, which counts for a mouse only.
                "pointer-coarse:fixed pointer-coarse:top-auto! pointer-coarse:right-2 pointer-coarse:left-2! " +
                "pointer-coarse:bottom-[calc(8px+var(--keyboard,0px))] pointer-coarse:w-auto",
            role: "toolbar",
            "aria-label": gettext("Format text"),
            hidden: true,
        },
        buttons,
        form,
    );
    bar.addEventListener("mousedown", (event) => {
        if (event.target !== address) event.preventDefault();
    });
    shell.append(bar);

    let pressed = false;

    /** What the selection holds. Call it inside read() or update(). */
    function current() {
        const selection = $getSelection();
        if (
            !$isRangeSelection(selection) ||
            selection.isCollapsed() ||
            !selection.getTextContent().trim()
        )
            return null;

        const texts = $selectedTexts(selection);
        const top = texts[0]?.getTopLevelElement();
        if (!top || $isCodeNode(top)) return null;

        const link = selection
            .getNodes()
            .flatMap((item) => [item, ...item.getParents()])
            .find($isLinkNode);
        const container = $containerAround(top);
        const isOneLine = top.is(texts.at(-1).getTopLevelElement());
        return {
            ...Object.fromEntries(FORMATS.map((name) => [name, selection.hasFormat(name)])),
            link: link?.getURL(),
            top,
            container,
            page: isOneLine && !container ? $onlyLink(top) : null,
            block: $isHeadingNode(top) ? top.getTag() : $isQuoteNode(container) ? "quote" : "",
        };
    }

    function place() {
        const range = getSelection().rangeCount && getSelection().getRangeAt(0);
        if (!range || bar.contains(document.activeElement)) return;

        const box = range.getBoundingClientRect(),
            around = shell.getBoundingClientRect();
        // The panel with the details stays open beside the text.
        const panel = document.querySelector("#details:popover-open");
        const end = panel?.getBoundingClientRect().left ?? innerWidth;
        const left = Math.max(
            Math.min(box.left + box.width / 2 - bar.offsetWidth / 2, end - bar.offsetWidth - 8),
            8,
        );
        const top = box.top - bar.offsetHeight - 10;
        bar.style.left = `${left - around.left}px`;
        bar.style.top = `${(top < 8 ? box.bottom + 10 : top) - around.top}px`;
    }

    function update() {
        const state = editor.getEditorState().read(current);
        const inside =
            bar.contains(document.activeElement) ||
            editor.getRootElement()?.contains(document.activeElement);
        bar.hidden = !state || !inside || pressed;
        if (bar.hidden) return void (form.hidden = !(buttons.hidden = false));

        for (const name of FORMATS)
            controls[name].setAttribute("aria-pressed", state[name]);
        controls.link.setAttribute("aria-pressed", Boolean(state.link));
        if (hasBlocks) showBlocks(state);
        place();
    }

    function showBlocks({ block, container, page }) {
        for (const name of ["h2", "h3", "quote"])
            blocks[name].setAttribute("aria-pressed", block === name);
        // The headings of a box have one size. A quote and a table hold none.
        blocks.h2.hidden = Boolean(container);
        blocks[BOX_HEADING].hidden = $isQuoteNode(container) || $isTableNode(container);
        blocks.quote.hidden = $isInfobox(container) || $isTableNode(container);
        // A group without a button would leave its line.
        blocks.quote.parentElement.hidden = $isTableNode(container);
        blocks.card.hidden = !page;
    }

    function openLink() {
        const state = editor.getEditorState().read(current);
        if (!state) return;

        address.value = state.link ?? "";
        form.hidden = false;
        buttons.hidden = true;
        place();
        address.focus();
        address.select();
    }

    function applyLink(text) {
        const url = text && safeUrl(text);
        if (text && !url) {
            address.setCustomValidity(gettext("This is no address. One starts with https:// or mailto:, for example."));
            address.reportValidity();
            return;
        }

        form.hidden = true;
        buttons.hidden = false;
        editor.focus(() => {
            editor.dispatchCommand(TOGGLE_LINK_COMMAND, url || null);
        });
    }

    address.addEventListener("input", () => address.setCustomValidity(""));
    address.addEventListener("keydown", (event) => {
        if (event.key === "Enter") {
            event.preventDefault();
            applyLink(address.value.trim());
        }
        if (event.key === "Escape") {
            form.hidden = true;
            buttons.hidden = false;
            editor.focus();
        }
    });

    // The toolbar appears after the mouse is released, not under a selection in progress.
    const down = (event) => {
        if (editor.getRootElement().contains(event.target)) pressed = true;
    };
    const up = () => {
        pressed = false;
        setTimeout(update);
    };
    const viewport = () =>
        bar.style.setProperty(
            "--keyboard",
            `${Math.max(0, innerHeight - visualViewport.height - visualViewport.offsetTop)}px`,
        );
    document.addEventListener("mousedown", down);
    document.addEventListener("mouseup", up);
    document.addEventListener("focusin", update);
    addEventListener("resize", update);
    visualViewport.addEventListener("resize", viewport);

    return mergeRegister(
        editor.registerUpdateListener(update),
        editor.registerCommand(
            KEY_DOWN_COMMAND,
            (event) => {
                if (!(event.metaKey || event.ctrlKey)) return false;

                const key = event.key.toLowerCase();
                if (key === "k") openLink();
                // Lexical has keys for bold, italic and underlined text only. Word and Slack use these.
                else if (key === "x" && event.shiftKey && !event.altKey) format("strikethrough")();
                else return false;

                event.preventDefault();
                return true;
            },
            COMMAND_PRIORITY_NORMAL,
        ),
        () => {
            document.removeEventListener("mousedown", down);
            document.removeEventListener("mouseup", up);
            document.removeEventListener("focusin", update);
            removeEventListener("resize", update);
            visualViewport.removeEventListener("resize", viewport);
            bar.remove();
        },
    );
}
