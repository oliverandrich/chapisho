// SPDX-License-Identifier: AGPL-3.0-or-later
// Addresses that somebody types or pastes become links. Lexical has an extension for it, but that
// one checks every text again after each change, also in posts from before.
import {
    $createLinkNode,
    $getNodeByKey,
    $getSelection,
    $hasUpdateTag,
    $isCodeNode,
    $isLinkNode,
    $isRangeSelection,
    $isTextNode,
    COMMAND_PRIORITY_CRITICAL,
    COMMAND_PRIORITY_LOW,
    HISTORIC_TAG,
    HISTORY_PUSH_TAG,
    mergeRegister,
    PASTE_COMMAND,
    PASTE_TAG,
    TextNode,
    TOGGLE_LINK_COMMAND,
} from "../../vendor/lexical/lexical.mjs";

const ADDRESS = /(?<![\p{L}\p{N}_@/.-])(?:https?:\/\/|www\.)[^\s<>"“”„«»]+/giu;
const OPENING = { ")": "(", "]": "[", "}": "{" };

const count = (text, sign) => text.split(sign).length - 1;

/** The address without what belongs to the sentence around it. */
function trimmed(text) {
    for (;;) {
        const last = text.at(-1);
        const opening = OPENING[last];
        const isLoose = opening && count(text, last) > count(text, opening);
        if (!isLoose && !/[.,;:!?'’…]/.test(last)) return text;
        text = text.slice(0, -1);
    }
}

/** The link of an address without its protocol too, or nothing if no server can have that name. */
function linkOf(text) {
    const hasProtocol = /^http/i.test(text);
    const url = hasProtocol ? text : `https://${text}`;
    if (!URL.canParse(url)) return null;

    const names = new URL(url).hostname.split(".");
    return names.length >= (hasProtocol ? 2 : 3) && names.every(Boolean) ? url : null;
}

/** The addresses in a text. `end` lies behind the punctuation that follows the address. */
function addressesIn(text) {
    return [...text.matchAll(ADDRESS)].flatMap(({ 0: found, index }) => {
        const address = trimmed(found);
        // Behind an open backtick, somebody is writing code.
        const url = count(text.slice(0, index), "`") % 2 ? null : linkOf(address);
        return url ? [{ address, url, index, end: index + found.length }] : [];
    });
}

const $mayHoldLinks = (node) =>
    $isTextNode(node) &&
    node.isSimpleText() &&
    !node.hasFormat("code") &&
    !node.getParents().some((parent) => $isLinkNode(parent) || $isCodeNode(parent));

function $link(node, { address, url, index }) {
    const parts = node.splitText(index, index + address.length);
    const text = parts[index ? 1 : 0];
    const link = $createLinkNode(url);
    text.insertBefore(link);
    link.append(text);
}

/** The text before the cursor, as its node and the place in it. */
function $cursor() {
    const selection = $getSelection();
    if (!$isRangeSelection(selection) || !selection.isCollapsed()) return null;

    const { key, offset, type } = selection.anchor;
    return { key, offset: type === "text" ? offset : 0 };
}

export function registerAutolink(editor) {
    // The addresses of the last paste. The text around them stays as it is.
    let pasted = new Set();
    // Somebody took these links away, and goes on writing behind the address.
    const declined = new Set();

    /** Link the address that a blank or a new line has just completed. */
    function complete({ editorState, prevEditorState, dirtyElements, dirtyLeaves, tags }) {
        if (editor.isComposing() || tags.has(HISTORIC_TAG) || tags.has(PASTE_TAG)) return;
        if (!dirtyElements.size && !dirtyLeaves.size) return;

        const before = prevEditorState.read($cursor);
        const now = editorState.read($cursor);
        if (!before?.offset || !now) return;

        const found = editorState.read(() => {
            const node = $getNodeByKey(before.key);
            if (!$mayHoldLinks(node)) return null;

            const text = node.getTextContent();
            const isCompleted =
                now.key === before.key
                    ? now.offset === before.offset + 1 && /\s/.test(text[before.offset])
                    : now.offset === 0 && text.length === before.offset;
            if (!isCompleted) return null;

            const written = addressesIn(text.slice(0, before.offset));
            return written.find(({ end }) => end === before.offset);
        });
        if (!found || declined.has(found.address)) return;

        // Undo takes back the link alone.
        editor.update(() => $link($getNodeByKey(before.key), found), { tag: HISTORY_PUSH_TAG });
    }

    return mergeRegister(
        editor.registerUpdateListener(complete),
        editor.registerNodeTransform(TextNode, (node) => {
            if (!$hasUpdateTag(PASTE_TAG) || !pasted.size || !$mayHoldLinks(node)) return;

            // From the last one on, since each link cuts off the text behind it.
            for (const found of addressesIn(node.getTextContent()).reverse())
                if (pasted.has(found.address)) $link(node, found);
        }),
        editor.registerCommand(
            PASTE_COMMAND,
            (event) => {
                const text = event.clipboardData?.getData("text/plain") ?? "";
                pasted = new Set(addressesIn(text).map(({ address }) => address));
                return false;
            },
            COMMAND_PRIORITY_CRITICAL,
        ),
        // An address over selected words links them.
        editor.registerCommand(
            PASTE_COMMAND,
            (event) => {
                const text = event.clipboardData?.getData("text/plain").trim() ?? "";
                const [found] = addressesIn(text);
                const url = found?.address === text ? found.url : null;
                const selection = $getSelection();
                if (!url || !$isRangeSelection(selection) || selection.isCollapsed()) return false;
                // Whole blocks among them, or code, take the address as text.
                const nodes = selection.getNodes().filter((node) => !$isLinkNode(node));
                if (!nodes.every((node) => $isTextNode(node) && node.isSimpleText())) return false;
                if (nodes.some((node) => $isCodeNode(node.getParent()))) return false;

                event.preventDefault();
                return editor.dispatchCommand(TOGGLE_LINK_COMMAND, url);
            },
            COMMAND_PRIORITY_LOW,
        ),
        editor.registerCommand(
            TOGGLE_LINK_COMMAND,
            (url) => {
                const selection = $getSelection();
                if (url === null && $isRangeSelection(selection))
                    for (const node of selection.getNodes())
                        for (const { address } of addressesIn(node.getTextContent()))
                            declined.add(address);
                return false;
            },
            COMMAND_PRIORITY_CRITICAL,
        ),
    );
}
