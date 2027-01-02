// SPDX-License-Identifier: AGPL-3.0-or-later
// "Select all" in a block takes the text of that block or cell first. Pressed again, it takes the whole
// text, as Lexical does everywhere.
import {
    $getSelection,
    $isCodeNode,
    $isRangeSelection,
    $isTableCellNode,
    COMMAND_PRIORITY_LOW,
    SELECT_ALL_COMMAND,
} from "../../vendor/lexical/lexical.mjs";
import { $isContainer } from "./containers.mjs";

const $blockAround = (node) =>
    [node, ...node.getParents()].find(
        (each) => $isCodeNode(each) || $isTableCellNode(each) || $isContainer(each),
    );

export const registerSelectAll = (editor) =>
    editor.registerCommand(
        SELECT_ALL_COMMAND,
        () => {
            const selection = $getSelection();
            if (!$isRangeSelection(selection)) return false;

            const block = $blockAround(selection.anchor.getNode());
            if (!block?.is($blockAround(selection.focus.getNode()))) return false;

            const before = selection.getTextContent();
            block.select(0, block.getChildrenSize());
            // Nothing new was selected, or the block is empty. Lexical goes on with the whole text.
            return $getSelection().getTextContent() !== before;
        },
        COMMAND_PRIORITY_LOW,
    );
