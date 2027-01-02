// SPDX-License-Identifier: AGPL-3.0-or-later
// The table. Lexical edits its cells. This adds what Lexical has no field for, the place of the
// table and the alignment of a column, and it keeps out of a cell what the blog does not show there.
import {
    $createParagraphNode,
    $createTableNodeWithDimensions,
    $createTextNode,
    $deleteTableColumnAtSelection,
    $deleteTableRowAtSelection,
    $findCellNode,
    $findTableNode,
    $getRoot,
    $getSelection,
    $getState,
    $insertTableColumnAtSelection,
    $insertTableRowAtSelection,
    $isCodeNode,
    $isDecoratorNode,
    $isParagraphNode,
    $isRangeSelection,
    $isTableCellNode,
    $isTableNode,
    $isTableSelection,
    $setState,
    createState,
    mergeRegister,
    TableCellHeaderStates,
    TableCellNode,
    TableNode,
} from "../../vendor/lexical/lexical.mjs";
import { $isInfobox, POSITIONS } from "./containers.mjs";

const PLACES = [...POSITIONS, "wide"];
const ALIGNMENTS = ["left", "center", "right"];
const { ROW, COLUMN } = TableCellHeaderStates;

const oneOf = (values) => (value) => (values.includes(value) ? value : values[0]);
const place = createState("place", { parse: oneOf(PLACES) });
const align = createState("align", { parse: oneOf(ALIGNMENTS) });

/** A new table with an empty cell to write in, in place of the line. */
export function $placeTable(line) {
    const table = $createTableNodeWithDimensions(3, 3, { rows: true, columns: false });
    line.replace(table);
    if (!table.getNextSibling()) table.insertAfter($createParagraphNode());
    table.getFirstDescendant().selectStart();
}

/** The cells that are selected, or the one with the cursor. */
function $cells() {
    const selection = $getSelection();
    if ($isTableSelection(selection)) return selection.getNodes().filter($isTableCellNode);

    const cell = $isRangeSelection(selection) && $findCellNode(selection.anchor.getNode());
    return cell ? [cell] : [];
}

/** The table with the cursor. Call it inside read(). */
export function $tableWithCursor() {
    const [cell] = $cells();
    return cell ? $findTableNode(cell) : null;
}

const $rows = (table) => table.getChildren().map((row) => row.getChildren());
const $has = (cells, state) => cells.every((cell) => cell.hasHeaderState(state));
const $headerCells = (table, state) =>
    state === ROW ? $rows(table)[0] : $rows(table).map(([first]) => first);

/** What the buttons show. */
export function $tableLook(table) {
    const [cell] = $cells();
    return {
        place: $getState(table, place),
        align: cell ? $getState(cell, align) : ALIGNMENTS[0],
        hasHeaderRow: $has($headerCells(table, ROW), ROW),
        hasHeaderColumn: $has($headerCells(table, COLUMN), COLUMN),
    };
}

export const $setPlace = (table, value) => $setState(table, place, value);

export function $alignColumns(table, value) {
    const columns = new Set($cells().map((cell) => cell.getIndexWithinParent()));
    for (const row of $rows(table))
        for (const column of columns) if (row[column]) $setState(row[column], align, value);
}

function $toggleHeader(table, state) {
    const cells = $headerCells(table, state);
    const value = $has(cells, state) ? 0 : state;
    for (const cell of cells) cell.setHeaderStyles(value, state);
}

function $insertRow(isBelow) {
    const row = $insertTableRowAtSelection(isBelow);
    const model = isBelow ? row?.getPreviousSibling() : row?.getNextSibling();
    for (const [column, cell] of (row?.getChildren() ?? []).entries()) {
        const neighbour = model?.getChildAtIndex(column);
        if (neighbour) $setState(cell, align, $getState(neighbour, align));
    }
}

/** What the menu does to the table, by the name of each action. */
export const TABLE_ACTIONS = {
    headerRow: (table) => $toggleHeader(table, ROW),
    headerColumn: (table) => $toggleHeader(table, COLUMN),
    rowAbove: () => $insertRow(false),
    rowBelow: () => $insertRow(true),
    columnLeft: () => $insertTableColumnAtSelection(false),
    columnRight: () => $insertTableColumnAtSelection(true),
    deleteRow: () => $deleteTableRowAtSelection(),
    deleteColumn: () => $deleteTableColumnAtSelection(),
};

/** The lines of a block that a pasted page left in a cell. */
function $linesOf(block) {
    if ($isCodeNode(block))
        return block
            .getTextContent()
            .split("\n")
            .map((line) => $createParagraphNode().append($createTextNode(line).setFormat("code")));

    const lines = [];
    let line = null;
    for (const child of block.getChildren()) {
        if (child.isInline()) {
            line ??= lines[lines.push($createParagraphNode()) - 1];
            line.append(child);
        } else {
            line = null;
            lines.push(...($isParagraphNode(child) ? [child] : $linesOf(child)));
        }
    }
    return lines;
}

/** Keep the lines of a cell. Images and other blocks move below the table. */
function $tidyCell(cell) {
    const others = [];
    for (const child of cell.getChildren()) {
        if ($isParagraphNode(child) || child.isInline()) continue;

        if ($isDecoratorNode(child) || $isTableNode(child) || $isInfobox(child))
            others.push(child);
        else {
            for (const line of $linesOf(child)) child.insertBefore(line);
            child.remove();
        }
    }
    // Each one goes directly below, so the last one is first.
    for (const child of others.reverse()) $findTableNode(cell)?.insertAfter(child);
    if (cell.isEmpty()) cell.append($createParagraphNode());

    // A pasted page aligns the lines, and the blog the cell.
    for (const line of cell.getChildren().filter($isParagraphNode)) {
        const format = line.getFormatType();
        if (!format) continue;

        line.setFormat("");
        $setState(cell, align, format === "end" ? "right" : format);
    }
    // The theme decides about these.
    if (cell.getWidth()) cell.setWidth(undefined);
    if (cell.getVerticalAlign()) cell.setVerticalAlign(undefined);
}

export function registerTable(editor) {
    // Lexical draws neither the place nor the alignment.
    function draw(editorState) {
        editorState.read(() => {
            for (const table of $getRoot().getChildren().filter($isTableNode)) {
                const dom = editor.getElementByKey(table.getKey());
                if (!dom) continue;

                const value = $getState(table, place);
                dom.dataset.size = value === "wide" ? value : "regular";
                dom.dataset.position = value === "wide" ? "regular" : value;
                for (const cell of $rows(table).flat()) {
                    const box = editor.getElementByKey(cell.getKey());
                    if (box) box.dataset.align = $getState(cell, align);
                }
            }
        });
    }

    return mergeRegister(
        editor.registerNodeTransform(TableCellNode, $tidyCell),
        editor.registerNodeTransform(TableNode, (table) => {
            if (table.getColWidths()) table.setColWidths(undefined);
        }),
        editor.registerUpdateListener(({ editorState, dirtyElements, dirtyLeaves }) => {
            // A moved cursor changes nothing here.
            if (dirtyElements.size || dirtyLeaves.size) draw(editorState);
        }),
        editor.registerRootListener((root) => {
            if (root) draw(editor.getEditorState());
        }),
    );
}
