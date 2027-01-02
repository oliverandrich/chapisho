// SPDX-License-Identifier: AGPL-3.0-or-later
// The dialog for Markdown. The server turns it into blocks, since Lexical reads it line by line and
// knows no tables.
import {
    $createParagraphNode,
    $getNodeByKey,
    $getRoot,
    $parseSerializedNode,
    HISTORY_PUSH_TAG,
} from "../../vendor/lexical/lexical.mjs";
import { readMarkdown } from "./images.mjs";

const dialog = document.querySelector("#markdown");
const form = dialog.querySelector("form");
const source = form.querySelector("textarea");
const button = form.querySelector("footer button");
const problem = form.querySelector("[data-problem]");

let insert;
// Counts the openings, so that an answer for an earlier one is ignored.
let opening = 0;

/** Let somebody write or paste Markdown. Its blocks go above the line with this key. */
export function askForMarkdown(editor, key) {
    insert = (blocks) =>
        editor.update(
            () => {
                let line = $getNodeByKey(key);
                if (!line) {
                    // It may have gone meanwhile, and the text must not go with it.
                    line = $createParagraphNode();
                    $getRoot().append(line);
                }
                for (const block of blocks) line.insertBefore($parseSerializedNode(block));
                line.selectEnd();
            },
            { tag: HISTORY_PUSH_TAG, onUpdate: () => editor.focus() },
        );
    opening += 1;
    button.disabled = false;
    problem.textContent = "";
    dialog.showModal();
    source.focus();
}

form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const mine = opening;
    const isCurrent = () => dialog.open && mine === opening;
    button.disabled = true;
    problem.textContent = "";
    try {
        const blocks = await readMarkdown(source.value);
        if (!isCurrent()) return;

        source.value = "";
        dialog.close();
        insert(blocks);
    } catch (error) {
        if (isCurrent()) problem.textContent = error.message;
    } finally {
        if (isCurrent()) button.disabled = false;
    }
});
dialog.querySelector("[data-close]").addEventListener("click", () => dialog.close());
