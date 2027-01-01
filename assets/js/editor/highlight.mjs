// SPDX-License-Identifier: AGPL-3.0-or-later
// The colors of code. The server finds the parts as it does for the blog, and the browser paints
// them over the text. Lexical could color code with Prism or Shiki, but these know other languages
// and find other parts than Pygments, so the editor and the blog would differ.
import { $getRoot, $isCodeNode, mergeRegister } from "../../vendor/lexical/lexical.mjs";
import { csrfToken, data, request } from "./data.mjs";

// In milliseconds, after the last change.
const PAUSE = 300;

/** The parts of the code as `{ kind, start, end }`, without those that have no color. */
async function findParts(code, language) {
    const response = await request(data.urls.highlights, {
        method: "POST",
        headers: { "X-CSRFToken": csrfToken() },
        body: new URLSearchParams({ code, language }),
    });
    let at = 0;
    return (await response.json()).parts
        .map(([kind, text]) => ({ kind, start: at, end: (at += text.length) }))
        .filter(({ kind }) => kind);
}

/** The same parts after a change of the text, without those that it touches at an end. */
function moved(parts, before, after) {
    const shorter = Math.min(before.length, after.length);
    let head = 0,
        tail = 0;
    while (head < shorter && before[head] === after[head]) head++;
    while (
        tail < shorter - head &&
        before[before.length - 1 - tail] === after[after.length - 1 - tail]
    )
        tail++;

    const from = before.length - tail,
        by = after.length - before.length;
    return parts.flatMap(({ kind, start, end }) => {
        if (end <= head) return [{ kind, start, end }];
        if (start >= from) return [{ kind, start: start + by, end: end + by }];
        // The change lies inside, such as a new word in a comment.
        return start < head && end > from ? [{ kind, start, end: end + by }] : [];
    });
}

/** The text that the block shows, and each node with the place where it begins. */
function readText(block) {
    const walker = document.createTreeWalker(block, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT);
    const pieces = [];
    let text = "";
    while (walker.nextNode()) {
        const node = walker.currentNode;
        if (node.nodeName === "BR") text += "\n";
        else if (node.nodeType === Node.TEXT_NODE) {
            pieces.push({ node, start: text.length });
            text += node.data;
        }
    }
    return { text, pieces };
}

/** Color the code blocks. An older browser without highlights shows code in one color. */
export function registerHighlighting(editor) {
    if (!globalThis.CSS?.highlights) return () => {};

    // What is known about each code block, by the key of its node.
    const blocks = new Map();
    const painted = new Set();

    function paint() {
        const ranges = new Map([...painted].map((kind) => [kind, []]));
        for (const { parts, pieces } of blocks.values()) {
            for (const { kind, start, end } of parts) {
                if (!ranges.has(kind)) ranges.set(kind, []);
                for (const { node, start: at } of pieces) {
                    const first = Math.max(start - at, 0),
                        last = Math.min(end - at, node.length);
                    if (first >= last) continue;

                    ranges.get(kind).push(
                        new StaticRange({
                            startContainer: node,
                            startOffset: first,
                            endContainer: node,
                            endOffset: last,
                        }),
                    );
                }
            }
        }
        for (const [kind, found] of ranges) {
            painted.add(kind);
            CSS.highlights.set(`code-${kind}`, new Highlight(...found));
        }
    }

    async function ask(key, text, language) {
        const parts = await findParts(text, language).catch(() => null);
        const block = blocks.get(key);
        // Somebody went on writing, and a newer answer follows. Without one, the old colors stay.
        if (!parts || block?.text !== text || block.language !== language) return;

        block.parts = parts;
        paint();
    }

    function update() {
        const codes = editor
            .getEditorState()
            .read(() =>
                $getRoot()
                    .getChildren()
                    .filter($isCodeNode)
                    .map((node) => [node.getKey(), node.getLanguage() ?? ""]),
            );
        const keys = new Set(codes.map(([key]) => key));
        for (const [key, { timer }] of blocks) {
            if (keys.has(key)) continue;

            clearTimeout(timer);
            blocks.delete(key);
        }

        for (const [key, language] of codes) {
            const element = editor.getElementByKey(key);
            if (!element) continue;

            const known = blocks.get(key);
            const { text, pieces } = readText(element);
            const isSame = known?.language === language;
            const block = { text, language, pieces, parts: [], timer: known?.timer };
            if (isSame) block.parts = moved(known.parts, known.text, text);
            blocks.set(key, block);
            if (isSame && known.text === text) continue;

            clearTimeout(block.timer);
            if (language && text.trim())
                block.timer = setTimeout(() => ask(key, text, language), isSame ? PAUSE : 0);
        }
        paint();
    }

    return mergeRegister(
        editor.registerUpdateListener(({ dirtyElements, dirtyLeaves }) => {
            // A moved cursor changes nothing here.
            if (dirtyElements.size || dirtyLeaves.size) update();
        }),
        editor.registerRootListener((root) => {
            if (root) update();
        }),
    );
}
