// SPDX-License-Identifier: AGPL-3.0-or-later
// The table. Lexical edits its cells. This adds what Lexical has no field for, the place of the
// table and the alignment of a column, and it keeps out of a cell what the blog does not show there.
import {
    $computeTableMapSkipCellCheck,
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
    $mergeCells,
    $setState,
    $unmergeCellNode,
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

/** The cells at each place of the grid. One that covers several places is there several times. */
const $grid = (table) =>
    $computeTableMapSkipCellCheck(table, null, null)[0].map((row) => row.map(({ cell }) => cell));

function $headerCells(table, state) {
    const grid = $grid(table);
    return [...new Set(state === ROW ? grid[0] : grid.map(([first]) => first))];
}

const $isMerged = (cell) => cell.getColSpan() > 1 || cell.getRowSpan() > 1;

/** Whether the selected cells can become one. The head of a table and its body stay apart in HTML,
 * so no cell can be in both. */
function $canMerge(cells) {
    const headers = cells.filter((cell) => cell.hasHeaderState(ROW));
    return cells.length > 1 && [0, cells.length].includes(headers.length);
}

/** What the buttons show. */
export function $tableLook(table) {
    const cells = $cells();
    const [cell] = cells;
    return {
        canMerge: $canMerge(cells),
        canSplit: cells.length === 1 && $isMerged(cell),
        place: $getState(table, place),
        align: cell ? $getState(cell, align) : ALIGNMENTS[0],
        hasHeaderRow: $has($headerCells(table, ROW), ROW),
        hasHeaderColumn: $has($headerCells(table, COLUMN), COLUMN),
    };
}

export const $setPlace = (table, value) => $setState(table, place, value);

/** Align the columns of the selected cells. A cell over several columns has an alignment of its own. */
export function $alignColumns(table, value) {
    const isWide = (cell) => cell.getColSpan() > 1;
    const selected = $cells();
    for (const cell of selected.filter(isWide)) $setState(cell, align, value);

    const keys = new Set(selected.filter((cell) => !isWide(cell)).map((cell) => cell.getKey()));
    const grid = $grid(table);
    const columns = new Set(
        grid.flatMap((row) => [...row.keys()].filter((column) => keys.has(row[column]?.getKey()))),
    );
    for (const row of grid)
        for (const column of columns)
            if (row[column] && !isWide(row[column])) $setState(row[column], align, value);
}

function $toggleHeader(table, state) {
    const cells = $headerCells(table, state);
    const value = $has(cells, state) ? 0 : state;
    for (const cell of cells) cell.setHeaderStyles(value, state);
}

function $insertRow(table, isBelow) {
    const row = $insertTableRowAtSelection(isBelow);
    if (!row) return;

    const grid = $grid(table);
    const index = row.getIndexWithinParent();
    const model = grid[index + (isBelow ? -1 : 1)] ?? [];
    for (const [column, cell] of grid[index].entries()) {
        const neighbour = model[column];
        // A merged cell may reach through the new row.
        if (neighbour && !neighbour.is(cell) && neighbour.getColSpan() === 1)
            $setState(cell, align, $getState(neighbour, align));
    }
}

/** What the menu does to the table, by the name of each action. */
export const TABLE_ACTIONS = {
    headerRow: (table) => $toggleHeader(table, ROW),
    headerColumn: (table) => $toggleHeader(table, COLUMN),
    rowAbove: (table) => $insertRow(table, false),
    rowBelow: (table) => $insertRow(table, true),
    columnLeft: () => $insertTableColumnAtSelection(false),
    columnRight: () => $insertTableColumnAtSelection(true),
    deleteRow: () => $deleteTableRowAtSelection(),
    deleteColumn: () => $deleteTableColumnAtSelection(),
    merge: () => $mergeCells($cells())?.selectEnd(),
    split: () => $cells().forEach($unmergeCellNode),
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
