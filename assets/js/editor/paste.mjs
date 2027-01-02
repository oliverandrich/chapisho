// SPDX-License-Identifier: AGPL-3.0-or-later
// What Lexical does not do itself with the clipboard.
// It starts a paragraph at each line break of a pasted text, so a blank line between two
// paragraphs would become an empty one.
import {
    $generateNodesFromDOM,
    $getEditor,
    $insertGeneratedNodes,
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

/** Insert HTML like Lexical, but with its styles. The Content Security Policy also counts for HTML
 * that a script parses, so the browser ignores each style attribute, such as that of bold text
 * from Google Docs. It allows a style that a script sets. */
function $insertHtml(html, selection, next) {
    try {
        const page = new DOMParser().parseFromString(html, "text/html");
        for (const element of page.querySelectorAll("[style]")) {
            element.style.cssText = element.getAttribute("style");
            // The blog aligns only the cells of a table.
            if (!element.closest("td, th")) element.style.textAlign = "";
        }

        const editor = $getEditor();
        $insertGeneratedNodes(editor, $generateNodesFromDOM(editor, page), selection);
        return true;
    } catch (error) {
        // Lexical goes on with the plain text.
        console.error(error);
        return next();
    }
}

/** A dependency of an editor. Lexical reads such a pair as an extension with its settings. */
export const Paste = [
    ClipboardImportExtension,
    {
        $importMimeType: {
            "text/html": [$insertHtml],
            "text/plain": [
                (text, selection, next) =>
                    next($isInCode(selection) ? text : text.replace(BLANK_LINES, "\n")),
            ],
        },
    },
];
