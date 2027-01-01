// SPDX-License-Identifier: AGPL-3.0-or-later
// Lexical starts a paragraph at each line break of a pasted text, so a blank line between two
// paragraphs would become an empty one.
import {
    $isCodeNode,
    $isRangeSelection,
    ClipboardImportExtension,
} from "../../vendor/lexical/lexical.mjs";

const BLANK_LINES = /\n(?:[^\S\n]*\n)+/g;

function $isInCode(selection) {
    if (!$isRangeSelection(selection)) return false;
    const node = selection.anchor.getNode();
    return [node, ...node.getParents()].some($isCodeNode);
}

/** A dependency of an editor. Lexical reads such a pair as an extension with its settings. */
export const PlainTextPaste = [
    ClipboardImportExtension,
    {
        $importMimeType: {
            "text/plain": [
                (text, selection, next) =>
                    next($isInCode(selection) ? text : text.replace(BLANK_LINES, "\n")),
            ],
        },
    },
];
