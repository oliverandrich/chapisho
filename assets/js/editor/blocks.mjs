// SPDX-License-Identifier: AGPL-3.0-or-later
// Images, galleries, videos, diagrams, HTML and cards for other pages in the text.
import {
    $applyNodeReplacement,
    $createNodeSelection,
    $createParagraphNode,
    $getNodeByKey,
    $getRoot,
    $getSelection,
    $isNodeSelection,
    $setSelection,
    arrayValue,
    DecoratorNode,
    enumValue,
    HISTORY_MERGE_TAG,
    HISTORY_PUSH_TAG,
    nodeSchema,
    numberValue,
    objectValue,
    SKIP_DOM_SELECTION_TAG,
    stringValue,
    withField,
} from "../../vendor/lexical/lexical.mjs";
import { onHeight, reportedHeight, setHeight, siteFrame } from "../frames.mjs";
import { POSITIONS } from "./containers.mjs";
import { data } from "./data.mjs";
import { detailsButtons, syncDetails } from "./details.mjs";
import { button, el, gettext, icon, TOOL, toolGroup } from "./dom.mjs";
import { provider, readEmbed } from "./embed_code.mjs";
import { CODE_SANDBOX, connect, measureCode, measureFrame } from "./measure.mjs";
import {
    checkCode,
    drawDiagram,
    imageData,
    imagesIn,
    loadBookmark,
    loadEmbed,
    lookUp,
    sendImage,
} from "./images.mjs";
import { pickImages } from "./picker.mjs";
import { pageUrl } from "./toolbar.mjs";

const SOFT = "bg-zinc-100 dark:bg-zinc-800";
const CAPTION = "block w-full px-6 pt-2 text-center text-base outline-none select-text";
const ALT =
    "hidden w-full text-[0.8125rem] text-muted outline-none select-text focus:block group-[.selected]/block:block";
// Controls on an image of a gallery. They need no space of their own, so nothing moves.
const ON_TILE =
    "opacity-0 transition-opacity group-focus-within/tile:opacity-100 group-hover/tile:opacity-100 pointer-coarse:opacity-100";
const ERROR = "block text-sm text-red-700 empty:hidden dark:text-red-300";

const picture = objectValue({ image: numberValue() });
const postPart = objectValue({ text: stringValue(), url: stringValue() });
const postImage = objectValue({ image: numberValue(), kind: stringValue() });

/** Uploads in progress and failed ones, by node key. They are no part of the stored document. */
const uploads = new Map();

export const hasUploads = () => [...uploads.values()].some(({ previews }) => previews.length > 0);

/** A block the editor draws itself. A subclass builds its DOM once and brings it up to date in sync(). */
class Block extends DecoratorNode {
    isInline() {
        return false;
    }
    isKeyboardSelectable() {
        return true;
    }
    getTextContent() {
        return "\n";
    }

    createDOM(config, editor) {
        const dom = el("figure", {
            className:
                "group/block relative select-none",
        });
        dom.dataset.block = this.getType();
        // Lexical would take Enter for a new line in the text, and the browser would not press the button.
        dom.addEventListener("keydown", (event) => {
            if (event.key === "Enter" && event.target.closest("button, a")) event.stopPropagation();
        });
        dom.sync = this.build(dom, editor, this.getKey());
        dom.sync(this);
        return dom;
    }

    updateDOM(previous, dom) {
        dom.sync(this);
        return false;
    }
}

function change(editor, key, callback, { tags = [], onUpdate } = {}) {
    editor.update(
        () => {
            const node = $getNodeByKey(key);
            if (node) callback(node.getWritable());
        },
        { tag: [SKIP_DOM_SELECTION_TAG, ...tags], onUpdate },
    );
}

/** Go back from a control inside a block to the text. Lexical sets no cursor while a field has the focus. */
function leave(editor, callback) {
    editor.getRootElement().focus({ preventScroll: true });
    // Apart from a pending change(), whose tag would keep this one from setting the cursor.
    queueMicrotask(() => editor.update(callback));
}

function refresh(editor, key) {
    editor.getEditorState().read(() => {
        const node = $getNodeByKey(key);
        if (node) editor.getElementByKey(key)?.sync(node);
    });
}

/** Draw every block again, after images.mjs learned something about their images. */
export function redrawBlocks(editor) {
    editor.getEditorState().read(() => {
        for (const node of $getRoot().getChildren()) {
            editor.getElementByKey(node.getKey())?.sync?.(node);
        }
    });
}

/** The groups of buttons that move and delete a block. moved() gives the options for the update of a move. */
export function blockButtons(editor, getKey, moved) {
    const move = (forward) => (event) =>
        editor.update(() => {
            const node = $getNodeByKey(getKey());
            const other = forward ? node.getNextSibling() : node.getPreviousSibling();
            if (other) forward ? other.insertAfter(node) : other.insertBefore(node);
        }, moved(event.currentTarget));
    const remove = () => {
        const key = getKey();
        leave(editor, () => {
            const node = $getNodeByKey(key);
            const paragraph = $createParagraphNode();
            node.replace(paragraph);
            paragraph.select();
        });
    };

    return [
        toolGroup(
            button(gettext("Move up"), icon("arrow-up"), move(false), { className: TOOL }),
            button(gettext("Move down"), icon("arrow-down"), move(true), { className: TOOL }),
        ),
        toolGroup(
            button(gettext("Delete block"), icon("trash-2"), remove, {
                className: `${TOOL} hover:text-red-600 dark:hover:text-red-400`,
            }),
        ),
    ];
}

/** The bar above a selected block: own groups of buttons, then move and delete. */
function bar(editor, key, ...own) {
    // The bar moves along with its block, which takes the focus from the pressed button.
    const moved = (pressed) => ({
        tag: SKIP_DOM_SELECTION_TAG,
        onUpdate: () => pressed.focus(),
    });
    // Safari would take the focus from a field of the block and give it to nothing. The bar would
    // disappear before the click.
    const onmousedown = (event) => event.preventDefault();
    return el(
        "div",
        {
            onmousedown,
            className:
                "block-bar bottom-full left-1/2 mb-3 hidden flex-wrap justify-center whitespace-nowrap group-focus-within/block:flex " +
                "group-[.selected]/block:flex",
            role: "toolbar",
            "aria-label": gettext("Block"),
        },
        ...own,
        ...blockButtons(editor, () => key, moved),
    );
}

/** Keep the events of a field away from Lexical, which would edit the block. */
function isolate(input) {
    for (const type of ["keydown", "beforeinput", "input", "paste", "cut", "copy", "drop"])
        input.addEventListener(type, (event) => event.stopPropagation());
}

/** Go on writing in the paragraph below a block. */
function continueBelow(editor, key) {
    leave(editor, () => {
        const node = $getNodeByKey(key);
        (node.getNextSibling() ?? node.insertAfter($createParagraphNode())).selectStart();
    });
}

/** A text field inside a block. set() stores its value in the node. `rows` gives it several lines. */
function field(editor, key, label, className, set, { placeholder = label, rows = 0 } = {}) {
    const input = el(rows ? "textarea" : "input", {
        ...(rows ? { rows } : { type: "text" }),
        className,
        placeholder,
        "aria-label": label,
    });
    isolate(input);

    input.addEventListener("keydown", (event) => {
        if (event.key !== "Enter" || event.isComposing) return;

        event.preventDefault();
        leave(editor, () => {
            const paragraph = $createParagraphNode();
            $getNodeByKey(key).insertAfter(paragraph);
            paragraph.select();
        });
    });
    input.addEventListener("input", () => change(editor, key, (node) => set(node, input.value)));
    return input;
}

// A block shows its code while it is selected, or as long as nothing else can stand for it.
const WHILE_OPEN =
    "hidden group-focus-within/block:block group-[.selected]/block:block group-data-[open=true]/block:block";

/** A field for code of several lines. set() stores its text in the node. */
function codeField(editor, key, label, placeholder, set) {
    const code = el("textarea", {
        className:
            "block w-full resize-none overflow-x-auto rounded-lg px-4.5 py-4 font-mono text-[15px]/relaxed " +
            `whitespace-pre outline-none select-text pointer-coarse:text-base ${SOFT}`,
        placeholder,
        "aria-label": label,
        spellcheck: false,
        autocapitalize: "off",
    });
    isolate(code);
    code.addEventListener("input", () => change(editor, key, (node) => set(node, code.value)));
    code.addEventListener("keydown", (event) => {
        const isAtEnd = code.selectionStart === code.value.length;
        if (event.key !== "ArrowDown" || event.shiftKey || event.isComposing || !isAtEnd) return;

        event.preventDefault();
        continueBelow(editor, key);
    });
    return code;
}

function showCode(field, text, minRows = 3) {
    show(field, text);
    // One more than the text has, which leaves room for a message in the corner.
    field.rows = Math.max(minRows, text.split("\n").length + 1);
}

function show(input, value) {
    if (input.value !== value) input.value = value;
}

/** Show an image, or hide it without an address. */
function showImage(image, src) {
    image.hidden = !src;
    if (src && image.getAttribute("src") !== src) image.src = src;
}

/** Upload files for a block; done() stores the numbers of the finished images in the node. */
export async function uploadInto(editor, key, files, done) {
    const pictures = [...files].filter((file) => file.type.startsWith("image/"));
    if (!pictures.length) return;

    const previews = pictures.map((file) => URL.createObjectURL(file));
    // More files may arrive for the same block while these are under way.
    const state = uploads.get(key) ?? { previews: [] };
    state.previews.push(...previews);
    state.error = "";
    uploads.set(key, state);
    refresh(editor, key);

    const results = await Promise.allSettled(pictures.map(sendImage));
    const stored = results
        .filter((result) => result.status === "fulfilled")
        .map((result) => result.value);
    state.previews = state.previews.filter((url) => !previews.includes(url));
    state.error =
        results.find((result) => result.status === "rejected")?.reason.message ?? state.error;
    if (!state.previews.length && !state.error) uploads.delete(key);

    if (stored.length) change(editor, key, (node) => done(node, stored), { tags: [HISTORY_MERGE_TAG] });
    refresh(editor, key);
    previews.forEach((url) => URL.revokeObjectURL(url));
}

/** Put images of the media page into a block. */
function pickInto(editor, key, numbers, done) {
    const state = uploads.get(key);
    if (state?.previews.length) state.error = "";
    else uploads.delete(key);
    change(editor, key, (node) => done(node, numbers));
}

/** The details of an image, or nothing yet while the block waits for them. */
function details(editor, key, number) {
    const image = imageData(number);
    if (number && !image)
        lookUp(number).then(() => {
            if (imageData(number)) refresh(editor, key);
        });
    return image;
}

function chooser(dom, editor, key, multiple, hint, done) {
    const input = el("input", { type: "file", accept: "image/*", multiple, hidden: true });
    input.addEventListener("change", () => {
        uploadInto(editor, key, input.files, done);
        input.value = "";
    });
    const error = el("span", { className: ERROR, role: "alert" });
    const way = "button-plain bg-white px-3 text-sm dark:bg-zinc-900";
    const upload = button(gettext("Upload"), gettext("Upload"), () => input.click(), {
        className: way,
    });
    upload.dataset.upload = "";
    const pick = () =>
        pickImages((numbers) => pickInto(editor, key, numbers, done), { isSeveral: multiple });
    const library = (content, className) =>
        button(gettext("From the media"), content, pick, { className });
    const zone = el(
        "div",
        {
            className: `block-frame flex min-h-44 flex-col items-center justify-center gap-3 rounded-lg p-4 ${SOFT}`,
        },
        icon(multiple ? "images" : "image", "size-8 text-muted"),
        el("div", { className: "grid grid-cols-2 gap-2" }, upload, library(gettext("From the media"), way)),
        el("span", { className: "text-sm text-muted" }, hint),
    );

    // A gallery takes more files at any time, an image only while it is empty.
    const takes = (event) =>
        event.dataTransfer?.types.includes("Files") && (multiple || !zone.hidden);
    dom.addEventListener("dragover", (event) => {
        if (takes(event)) event.preventDefault();
    });
    dom.addEventListener("drop", (event) => {
        if (!takes(event)) return;

        // Lexical would put the files into a block of their own.
        event.preventDefault();
        event.stopPropagation();
        const files = [...event.dataTransfer.files].filter(({ type }) => type.startsWith("image/"));
        uploadInto(editor, key, multiple ? files : files.slice(0, 1), done);
    });
    return { input, zone, error, library };
}

/** A group of buttons for the values of a block, and a function that marks the chosen one.
 * `looks` holds the name and the icon of each value. */
export function choiceButtons(looks, set) {
    const controls = Object.entries(looks).map(([value, [name, image]]) => [
        value,
        button(name, image, () => set(value), { className: TOOL }),
    ]);
    const mark = (chosen) => {
        for (const [value, control] of controls)
            control.setAttribute("aria-pressed", value === chosen);
    };
    return [toolGroup(...controls.map(([, control]) => control)), mark];
}

/** The buttons for a box that can stand beside the text. */
export const positionButtons = (set) =>
    choiceButtons(
        {
            regular: [gettext("Normal"), icon("square")],
            left: [gettext("Left"), icon("panel-left")],
            right: [gettext("Right"), icon("panel-right")],
        },
        set,
    );

const SIZES = ["regular", "wide", "full"];

/** The buttons that choose the size of a block, and a function that marks the chosen one.
 * `resized` learns about a new size. */
function sizeButtons(dom, editor, key, resized) {
    const looks = {
        regular: [gettext("Normal"), icon("square")],
        wide: [gettext("Wide"), icon("rectangle-horizontal")],
        full: [gettext("Full width"), icon("move-horizontal")],
    };
    const [sizes, mark] = choiceButtons(looks, (size) => {
        const isNew = dom.dataset.size !== size;
        change(editor, key, (node) => {
            node.__size = size;
        });
        if (isNew) resized?.(size);
    });
    const show = (chosen) => {
        dom.dataset.size = chosen;
        mark(chosen);
    };
    return [sizes, show];
}

export class ImageNode extends Block {
    __image = 0;
    __caption = "";
    __size = "regular";

    $config() {
        return this.config("image", {
            extends: DecoratorNode,
            json: nodeSchema()({
                image: withField(numberValue(), { field: "__image" }),
                caption: withField(stringValue(), { field: "__caption" }),
                size: withField(enumValue(SIZES), { field: "__size" }),
            }),
        });
    }

    build(dom, editor, key) {
        const [sizes, markSize] = sizeButtons(dom, editor, key);
        const { input, zone, error } = chooser(
            dom,
            editor,
            key,
            false,
            gettext("or drop an image here"),
            setPicture,
        );
        const image = el("img", {
            className:
                "rounded-md group-aria-busy/block:animate-pulse group-data-[size=full]/block:rounded-none",
            draggable: false,
        });
        const caption = field(
            editor,
            key,
            gettext("Caption (optional)"),
            CAPTION,
            (node, value) => {
                node.__caption = value;
            },
        );
        const edits = detailsButtons(TOOL);
        const remove = button(
            gettext("Remove image"),
            icon("image-off"),
            () => {
                uploads.delete(key);
                change(
                    editor,
                    key,
                    (node) => {
                        node.__image = 0;
                        node.__caption = "";
                    },
                    {
                        tags: [HISTORY_PUSH_TAG],
                        onUpdate: () =>
                            zone.querySelector("[data-upload]").focus({ preventScroll: true }),
                    },
                );
            },
            { className: TOOL },
        );
        const own = toolGroup(edits[0], remove);
        // As wide as the image, which may be smaller than its place. The label lies on it.
        const frame = el(
            "div",
            {
                className:
                    "block-frame relative mx-auto w-fit max-w-full rounded-md group-data-[size=full]/block:rounded-none",
            },
            image,
            edits[1],
        );
        dom.append(bar(editor, key, sizes, own), input, zone, error, frame, caption);

        return (node) => {
            const pending = uploads.get(key);
            const stored = details(editor, key, node.__image);
            const src = pending?.previews[0] ?? stored?.src ?? "";
            markSize(node.__size);
            dom.setAttribute("aria-busy", Boolean(pending?.previews.length));
            zone.hidden = Boolean(src) || (node.__image > 0 && !stored);
            showImage(image, src);
            frame.hidden = caption.hidden = own.hidden = !src;
            syncDetails(edits, node.__image);
            remove.disabled = Boolean(pending?.previews.length);
            // The browser reserves the space before the image arrives. A preview has its own size.
            for (const side of ["width", "height"]) {
                if (stored?.width && !pending) image[side] = stored[side];
                else image.removeAttribute(side);
            }
            image.alt = stored?.alt ?? "";
            error.textContent =
                pending?.error ?? (stored?.missing ? gettext("This image no longer exists.") : "");
            show(caption, node.__caption);
        };
    }
}

export function setPicture(node, [number]) {
    node.__image = number;
}

export class GalleryNode extends Block {
    __images = [];
    __caption = "";

    $config() {
        return this.config("gallery", {
            extends: DecoratorNode,
            json: nodeSchema()({
                images: withField(arrayValue(picture), { field: "__images" }),
                caption: withField(stringValue(), { field: "__caption" }),
            }),
        });
    }

    build(dom, editor, key) {
        const { input, zone, error, library } = chooser(
            dom,
            editor,
            key,
            true,
            gettext("or drop images here"),
            addPictures,
        );
        const rows = el("div", { className: "block-frame flex flex-wrap gap-2 rounded-md" });
        const caption = field(
            editor,
            key,
            gettext("Caption (optional)"),
            CAPTION,
            (node, value) => {
                node.__caption = value;
            },
        );
        const add = button(gettext("Add images"), icon("plus"), () => input.click(), {
            className: TOOL,
        });
        const more = library(icon("images"), TOOL);
        dom.dataset.size = "wide";
        dom.append(
            bar(editor, key, toolGroup(add, more)),
            input,
            zone,
            error,
            rows,
            caption,
        );

        let dragged = null;
        const reorder = (from, to) =>
            change(editor, key, (node) => {
                const images = [...node.__images];
                images.splice(to, 0, ...images.splice(from, 1));
                node.__images = images;
            });
        // The place and the direction of a tile that an arrow moved, until the tiles are drawn.
        let pushed = null;
        const push = (from, step) => {
            pushed = { to: from + step, step };
            reorder(from, from + step);
        };
        const tile = (item, index, last) => {
            const image = el("img", {
                className: "block h-full min-h-30 w-full cursor-grab rounded-md object-cover",
                src: item.src,
                draggable: !item.isPreview,
            });
            const cell = el(
                "div",
                {
                    className:
                        "group/tile relative min-w-30 group-aria-busy/block:animate-pulse",
                },
                image,
            );
            cell.dataset.tile = "";
            // Until the upload ends, the document has no image that a control could change.
            if (item.isPreview) return cell;

            const [edit, label] = detailsButtons(
                "grid size-8 place-items-center rounded-md bg-zinc-900/85 text-white",
            );
            edits.push([edit, label]);
            const TILE_BUTTON = {
                className: "grid size-8 place-items-center rounded-md bg-zinc-900/85 text-base text-white",
            };
            const left = index
                ? button(gettext("Move left"), "←", () => push(index, -1), TILE_BUTTON)
                : null;
            const right = last
                ? null
                : button(gettext("Move right"), "→", () => push(index, 1), TILE_BUTTON);
            arrows.push([left, right]);
            cell.append(
                el(
                    "div",
                    {
                        className: `absolute top-2 right-2 flex gap-1 ${ON_TILE}`,
                    },
                    ...[left, right].filter(Boolean),
                    edit,
                    button(
                        gettext("Remove image"),
                        icon("x"),
                        () =>
                            change(editor, key, (node) => {
                                node.__images = node.__images.filter((_, other) => other !== index);
                            }),
                        TILE_BUTTON,
                    ),
                ),
                label,
            );
            // The share of a row follows the aspect ratio, so all images of a row get the same height.
            cell.style.flexGrow = String(item.width / item.height || 1);
            cell.style.flexBasis = `${Math.round((item.width / item.height || 1) * 180)}px`;
            image.addEventListener("dragstart", (event) => {
                event.stopPropagation();
                dragged = index;
            });
            image.addEventListener("dragend", () => {
                dragged = null;
            });
            cell.addEventListener("dragover", (event) => {
                if (dragged !== null) event.preventDefault();
            });
            cell.addEventListener("drop", (event) => {
                if (dragged === null) return;
                event.preventDefault();
                event.stopPropagation();
                reorder(dragged, index);
                dragged = null;
            });
            return cell;
        };

        // The controls for the details and the arrows of the drawn tiles, in the same order.
        let edits = [];
        let arrows = [];
        let drawn = null;
        return (node) => {
            const pending = uploads.get(key);
            const unknown = { src: "", width: 3, height: 2 };
            const stored = node.__images.map(({ image }) => details(editor, key, image));
            const images = [
                // Only what a tile draws. A new description changes a label, not the tiles.
                ...stored.map((image) => {
                    const { src, width, height } = { ...unknown, ...image };
                    return { src, width, height };
                }),
                ...(pending?.previews ?? []).map((src) => ({ ...unknown, src, isPreview: true })),
            ];
            const state = JSON.stringify(images);
            if (state !== drawn) {
                edits = [];
                arrows = [];
                rows.replaceChildren(
                    ...images.map((item, index) => tile(item, index, index === images.length - 1)),
                );
            }
            drawn = state;
            // The pressed arrow is gone. At the end of the row the other one takes its place.
            if (pushed) {
                const [left, right] = arrows[pushed.to] ?? [];
                (pushed.step < 0 ? (left ?? right) : (right ?? left))?.focus();
                pushed = null;
            }
            // Apart from the tiles. The focus returns from the dialog to the pressed button.
            stored.forEach((image, index) => {
                syncDetails(edits[index], node.__images[index].image);
                rows.children[index].querySelector("img").alt = image?.alt ?? "";
            });
            dom.setAttribute("aria-busy", Boolean(pending?.previews.length));
            zone.hidden = images.length > 0;
            // The empty gallery offers the same below its icon.
            more.hidden = !zone.hidden;
            rows.hidden = caption.hidden = !images.length;
            error.textContent = pending?.error ?? "";
            show(caption, node.__caption);
        };
    }
}

export function addPictures(node, numbers) {
    node.__images = [...node.__images, ...numbers.map((image) => ({ image }))];
}

/** Let the server fetch what belongs to a link. Publishing waits for it, as it does for an upload.
 * `store` puts the answer of `load` into the node. Undo takes it back along with the link,
 * unless `tag` asks for a step of its own. A request with another `size` replaces this one. */
async function loadDetails(editor, key, url, load, store, tag = HISTORY_MERGE_TAG, size = "") {
    const running = uploads.get(key);
    if (running?.url === url && running.size === size) return;

    const state = { url, size, previews: [url], error: "" };
    // An undo may have made room for another link, whose request replaces this one.
    const isCurrent = () => uploads.get(key) === state;
    uploads.set(key, state);
    refresh(editor, key);
    try {
        const answer = await load(url);
        if (!isCurrent()) return;

        uploads.delete(key);
        change(
            editor,
            key,
            (node) => {
                if (node.__url === url) store(node, answer);
            },
            { tags: [tag] },
        );
    } catch (error) {
        if (isCurrent()) uploads.set(key, { previews: [], error: error.message });
    }
    refresh(editor, key);
}

/** Let the server read the page at the link of an embed. A post of somebody else and a page without
 * a video get a block of their own, which takes its place. If that fails, a link with `isVideo`
 * stays with the error, and any other becomes an empty card. */
async function loadPreview(editor, key, url, isVideo, tag) {
    let unmeasured = "";
    const load = async (address) => {
        try {
            const answer = await loadEmbed(address);
            // Such as a page on PeerTube whose video is gone. The block keeps what it has then.
            if (isVideo && (answer.type !== "embed" || !answer.image))
                throw new Error(gettext("The preview image could not be loaded."));
            return answer;
        } catch (error) {
            if (isVideo) throw error;
            // Somebody can still write the words of the card.
            return { type: "bookmark", error: error.message };
        }
    };
    const store = (node, answer) => {
        if (answer.type === "embed") {
            node.__url = answer.url;
            node.__platform = answer.platform;
            node.__image = answer.image;
            // The title of a video is optional for the server.
            node.__title = answer.title || node.__title;
            node.__height = answer.heights?.height ?? 0;
            node.__narrowHeight = answer.heights?.narrowHeight ?? 0;
            // The server knows the heights of some sites.
            if (answer.platform === "frame" && !node.__height) unmeasured = answer.url;
            return;
        }

        const other =
            answer.type === "social-post"
                ? $filled(SocialPostNode, answer)
                : $filled(BookmarkNode, { ...answer, url: node.__url });
        if (answer.error) uploads.set(other.getKey(), { previews: [], error: answer.error });

        const selection = $getSelection();
        const isSelected = $isNodeSelection(selection) && selection.has(key);
        node.replace(other);
        if (isSelected) $selectBlock(other);
    };
    await loadDetails(editor, key, url, load, store, tag);
    if (unmeasured) await loadHeights(editor, key, unmeasured);
}

/** Whether a frame may load `url`. The clipboard may hold a block with any address, such as a script. */
const isSafe = (url) => url.startsWith("https://");

/** Store how high a frame is in a block of this size. A silent one keeps the height it has, such as
 * the one of its code. */
async function loadHeights(editor, key, url, size = editor.getElementByKey(key).dataset.size) {
    if (!isSafe(url)) return;

    const store = (node, { height, narrowHeight }) => {
        // An undo may have taken the size back.
        if (node.__size !== size) return;

        node.__height = height || node.__height;
        node.__narrowHeight = narrowHeight || node.__narrowHeight;
    };
    const load = (address) => measureFrame(address, size);
    await loadDetails(editor, key, url, load, store, HISTORY_MERGE_TAG, size);
}

/** A block with the fields of an answer. Each class lists its own in $config(). */
const $filled = (Node, answer) => $applyNodeReplacement(new Node()).updateFromJSON(answer);

const hostOf = (url) => (URL.canParse(url) ? new URL(url).host : "");

/** Select one block and nothing else. */
export function $selectBlock(node) {
    const selection = $createNodeSelection();
    selection.add(node.getKey());
    $setSelection(selection);
}

const readAddress = (text) => {
    const url = pageUrl(text);
    return url && { url };
};

/** The field for the link of a new block, and a function that hides it once the node has one.
 * `load` gets the fields with each new link, before the block shows them. `read` makes the fields of the node from what
 * somebody typed, or returns null. */
function linkForm(editor, key, placeholder, label, load, read = readAddress) {
    let last = "";
    const error = el("span", { className: ERROR, role: "alert" });
    const input = el("input", {
        type: "url",
        className: "w-full text-base outline-none",
        placeholder,
        "aria-label": label,
    });
    const form = el("div", { className: `rounded-lg px-5 py-4.5 ${SOFT}` }, input, error);
    isolate(input);

    /** Store a usable link, and tell whether it is one. */
    const apply = () => {
        const text = input.value.trim();
        const fields = read(text);
        const url = fields?.url;
        const problem = text.includes("<")
            ? gettext("This code holds no address of a page. Please paste the link instead.")
            : gettext("This link is not supported.");
        error.textContent = !text || url ? "" : problem;
        // Leaving the field after Enter reports the same link again.
        if (url && url !== last) {
            change(editor, key, (node) => node.updateFromJSON(fields));
            last = url;
            load(fields);
        }
        return Boolean(url);
    };
    input.addEventListener("change", apply);
    input.addEventListener("keydown", (event) => {
        if (event.key !== "Enter") return;

        event.preventDefault();
        if (apply()) continueBelow(editor, key);
    });

    const show = (node) => {
        // An undo takes the link back.
        last = node.__url;
        form.hidden = Boolean(node.__url);
    };
    return [form, show];
}

/** Shows the frame of another site above `card`. Returns the function that brings it up to date, and
 * one that makes the next call load it again. A new address gets a new frame, since the browser
 * would list the old one in its history. */
function framePreview(card) {
    let frame = null,
        listening = null,
        shown = "";
    const showFrame = (url, title, height) => {
        if (shown !== url) {
            shown = url;
            listening?.abort();
            frame?.remove();
            frame = null;
            if (!url) return;

            frame = siteFrame(url, title);
            // It would swallow the click that selects the block.
            frame.className =
                "pointer-events-none block aspect-video h-auto w-full rounded-t-lg group-data-[size=full]/block:rounded-none group-[.selected]/block:pointer-events-auto";
            if (height) frame.style.height = `${height}px`;
            const current = frame;
            listening = new AbortController();
            onHeight(current, reportedHeight, (pixels) => setHeight(current, pixels), listening.signal);
            card.before(frame);
        }
        if (frame) frame.title = title;
    };
    const forget = () => {
        shown = "";
    };
    return [showFrame, forget];
}

/** The keys of new blocks that already have a link, such as a pasted one. */
const linked = new Set();

export class EmbedNode extends Block {
    __url = "";
    // The software of the server, if the address alone does not tell the provider. "frame" is an
    // iframe of any other site, which the blog shows as it is.
    __platform = "";
    __image = 0;
    __title = "";
    // Of a frame, in pixels, in the width of the text and of a phone. Without one it has the shape
    // of a video.
    __height = 0;
    __narrowHeight = 0;
    __size = "regular";

    $config() {
        return this.config("embed", {
            extends: DecoratorNode,
            json: nodeSchema()({
                url: withField(stringValue(), { field: "__url" }),
                platform: withField(stringValue(), { field: "__platform" }),
                image: withField(numberValue(), { field: "__image" }),
                title: withField(stringValue(), { field: "__title" }),
                height: withField(numberValue(), { field: "__height" }),
                narrowHeight: withField(numberValue(), { field: "__narrowHeight" }),
                size: withField(enumValue(SIZES), { field: "__size" }),
            }),
        });
    }

    build(dom, editor, key) {
        dom.classList.add("block-frame", "rounded-lg");
        let shown = "",
            isVideo = false,
            isFrame = false;
        const [sizes, markSize] = sizeButtons(dom, editor, key, (size) => {
            if (isFrame) loadHeights(editor, key, shown, size);
        });
        const poster = el("img", {
            className:
                "block aspect-video h-auto w-full rounded-t-lg object-cover group-data-[size=full]/block:rounded-none",
            draggable: false,
            alt: "",
        });
        const name = el("strong");
        // No server tells the title of a frame.
        const title = field(
            editor,
            key,
            gettext("Title of the content"),
            "w-full font-bold outline-none select-text",
            (node, value) => {
                node.__title = value;
            },
            { placeholder: gettext("Title") },
        );
        const address = el("span", { className: "block text-sm break-all text-muted" });
        const state = el("span", { className: "block text-sm break-all text-muted", role: "status" });
        const problem = el("span", { className: ERROR, role: "alert" });
        const reload = button(
            gettext("Load again"),
            icon("refresh-cw"),
            () => {
                if (uploads.get(key)?.previews.length) return;
                if (!isFrame) {
                    loadPreview(editor, key, shown, isVideo, HISTORY_PUSH_TAG);
                    return;
                }

                forgetFrame();
                loadHeights(editor, key, shown);
            },
            { className: TOOL },
        );
        const remove = button(
            gettext("Remove image"),
            icon("image-off"),
            () => {
                // The button goes away, and the focus would go with it.
                reload.focus();
                change(editor, key, (node) => {
                    node.__image = 0;
                });
            },
            { className: TOOL },
        );
        const card = el(
            "div",
            {
                className: `flex items-center gap-4 rounded-lg px-5 py-4.5 text-base/snug [iframe+&]:rounded-t-none [img:not([hidden])+&]:rounded-t-none ${SOFT}`,
            },
            icon("square-play", "size-8 flex-none text-accent"),
            el("div", { className: "min-w-0 flex-1" }, name, title, address, state, problem),
        );
        card.dataset.card = "";
        const [showFrame, forgetFrame] = framePreview(card);
        const [form, showForm] = linkForm(
            editor,
            key,
            gettext("Paste a link or an embed code"),
            gettext("Link to embed"),
            ({ url, platform }) => {
                if (platform === "frame") loadHeights(editor, key, url);
                else loadPreview(editor, key, url, Boolean(provider(url)));
            },
            readEmbed,
        );
        dom.append(bar(editor, key, sizes, toolGroup(reload, remove)), form, poster, card);
        // Not before Lexical has finished drawing.
        if (linked.delete(key)) queueMicrotask(() => loadPreview(editor, key, shown, isVideo));

        return (node) => {
            const pending = uploads.get(key);
            const isLoading = Boolean(pending?.previews.length);
            const image = details(editor, key, node.__image);
            const src = image?.src ?? "";
            const known = provider(node.__url);
            shown = node.__url;
            isFrame = node.__platform === "frame";
            isVideo = !isFrame && Boolean(known || node.__platform);
            markSize(node.__size);
            showForm(node);
            card.hidden = reload.hidden = !node.__url;
            showImage(poster, src);
            name.textContent = node.__title || (known?.name ?? "");
            name.hidden = isFrame;
            title.hidden = !isFrame;
            show(title, node.__title);
            showFrame(isFrame && isSafe(node.__url) ? node.__url : "", node.__title || hostOf(node.__url), node.__height);
            address.textContent = node.__url;
            // The frame stays in sight, so the card under it keeps its height.
            address.hidden = isFrame && isLoading;
            const doing = isVideo
                ? gettext("Loading the preview image …")
                : gettext("Loading the page …");
            state.textContent = isLoading ? doing : "";
            problem.textContent =
                pending?.error || (image?.missing ? gettext("This image no longer exists.") : "");
            // A disabled button would lose the focus.
            reload.setAttribute("aria-disabled", isLoading);
            remove.hidden = !node.__image;
        };
    }
}

export class BookmarkNode extends Block {
    __url = "";
    __title = "";
    __description = "";
    __site = "";
    __image = 0;

    $config() {
        return this.config("bookmark", {
            extends: DecoratorNode,
            json: nodeSchema()({
                url: withField(stringValue(), { field: "__url" }),
                title: withField(stringValue(), { field: "__title" }),
                description: withField(stringValue(), { field: "__description" }),
                site: withField(stringValue(), { field: "__site" }),
                image: withField(numberValue(), { field: "__image" }),
            }),
        });
    }

    build(dom, editor, key) {
        dom.classList.add("block-frame", "rounded-lg");
        let shown = "";
        const load = (url, tag) => {
            const [oldTitle, oldDescription] = [title.value, description.value];
            const store = (node, answer) => {
                // Somebody may have typed while the page was on its way.
                if (answer.title && node.__title === oldTitle) node.__title = answer.title;
                if (answer.description && node.__description === oldDescription)
                    node.__description = answer.description;
                node.__site = answer.site;
                node.__image = answer.image;
            };
            loadDetails(editor, key, url, loadBookmark, store, tag);
        };
        const reload = button(gettext("Load again"), icon("refresh-cw"), () => load(shown, HISTORY_PUSH_TAG), {
            className: TOOL,
        });
        const remove = button(
            gettext("Remove image"),
            icon("image-off"),
            () => {
                // The button goes away, and the focus would go with it.
                title.focus();
                change(editor, key, (node) => {
                    node.__image = 0;
                });
            },
            { className: TOOL },
        );

        const title = field(
            editor,
            key,
            gettext("Title of the page"),
            "w-full text-base/snug font-bold outline-none select-text",
            (node, value) => {
                node.__title = value;
            },
        );
        const description = field(
            editor,
            key,
            gettext("Description of the page"),
            "w-full resize-none text-[0.9375rem]/normal text-muted outline-none select-text pointer-coarse:text-base",
            (node, value) => {
                node.__description = value;
            },
            { placeholder: gettext("Description (optional)"), rows: 2 },
        );
        const site = el("span", { className: "block truncate text-[0.8125rem] text-muted" });
        const state = el("span", { className: "block text-sm text-muted empty:hidden", role: "status" });
        const problem = el("span", { className: ERROR, role: "alert" });
        const image = el("img", {
            className: "object-cover max-sm:aspect-[1200/630] max-sm:w-full sm:absolute sm:size-full",
            draggable: false,
            alt: "",
        });
        // The words set the height of the card, as on the website.
        const picture = el("div", { className: "relative flex-none sm:w-[36%]" }, image);
        const card = el(
            "div",
            {
                className:
                    "flex overflow-hidden rounded-lg border border-zinc-200 max-sm:flex-col-reverse dark:border-zinc-700",
            },
            el(
                "div",
                { className: "flex min-w-0 flex-1 flex-col justify-center gap-1 px-5 py-4" },
                title,
                description,
                site,
                state,
                problem,
            ),
            picture,
        );

        const [form, showForm] = linkForm(
            editor,
            key,
            gettext("Paste the address of a page"),
            gettext("Link to the page"),
            ({ url }) => load(url),
        );
        dom.append(bar(editor, key, toolGroup(reload, remove)), form, card);
        // Not before Lexical has finished drawing.
        if (linked.delete(key)) queueMicrotask(() => load(shown));

        return (node) => {
            const pending = uploads.get(key);
            const isLoading = Boolean(pending?.previews.length);
            const stored = details(editor, key, node.__image);
            const src = stored?.src ?? "";
            shown = node.__url;
            showForm(node);
            card.hidden = reload.hidden = !node.__url;
            picture.hidden = !src;
            showImage(image, src);
            show(title, node.__title);
            show(description, node.__description);
            site.textContent = node.__site || node.__url;
            state.textContent = isLoading ? gettext("Loading the page …") : "";
            problem.textContent =
                pending?.error || (stored?.missing ? gettext("This image no longer exists.") : "");
            // A disabled button would lose the focus, and loadDetails() ignores a second press.
            reload.setAttribute("aria-disabled", isLoading);
            remove.hidden = !node.__image;
        };
    }
}

/** The post of somebody else. Its words and images are copies, which only "Load again" changes. */
export class SocialPostNode extends Block {
    __url = "";
    __provider = "";
    __name = "";
    __handle = "";
    __published = "";
    __warning = "";
    __parts = [];
    __avatar = 0;
    __images = [];
    // What the blog shows only on demand: "images" or nothing.
    __hidden = "";
    __link = "";
    __linkTitle = "";
    __linkImage = 0;

    $config() {
        return this.config("social-post", {
            extends: DecoratorNode,
            json: nodeSchema()({
                url: withField(stringValue(), { field: "__url" }),
                provider: withField(stringValue(), { field: "__provider" }),
                name: withField(stringValue(), { field: "__name" }),
                handle: withField(stringValue(), { field: "__handle" }),
                published: withField(stringValue(), { field: "__published" }),
                warning: withField(stringValue(), { field: "__warning" }),
                parts: withField(arrayValue(postPart), { field: "__parts" }),
                avatar: withField(numberValue(), { field: "__avatar" }),
                images: withField(arrayValue(postImage), { field: "__images" }),
                hidden: withField(stringValue(), { field: "__hidden" }),
                link: withField(stringValue(), { field: "__link" }),
                linkTitle: withField(stringValue(), { field: "__linkTitle" }),
                linkImage: withField(numberValue(), { field: "__linkImage" }),
            }),
        });
    }

    build(dom, editor, key) {
        dom.classList.add("block-frame", "rounded-lg");
        let shown = "";
        let imageCount = 0;
        const countImages = ({ avatar, images, linkImage }) =>
            [avatar, linkImage, ...images.map(({ image }) => image)].filter(Boolean).length;
        const load = async (url) => {
            const answer = await loadEmbed(url);
            // Such as a deleted one.
            if (answer.type !== "social-post")
                throw new Error(gettext("The post could not be loaded. The old text stays."));
            // An image that is gone for good must not block every other change.
            if (answer.isIncomplete && countImages(answer) < imageCount)
                throw new Error(gettext("Some images could not be loaded. The old post stays."));
            return answer;
        };
        const reload = button(
            gettext("Load again"),
            icon("refresh-cw"),
            () =>
                loadDetails(
                    editor,
                    key,
                    shown,
                    load,
                    (node, answer) => node.updateFromJSON(answer),
                    HISTORY_PUSH_TAG,
                ),
            { className: TOOL },
        );

        const remove = button(
            gettext("Remove images"),
            icon("image-off"),
            () => {
                // The button goes away, and the focus would go with it.
                reload.focus();
                change(editor, key, (node) => {
                    node.__avatar = 0;
                    node.__images = [];
                    node.__linkImage = 0;
                });
            },
            { className: TOOL },
        );

        const image = (className) => el("img", { className, draggable: false, alt: "" });
        const avatar = image("size-10 flex-none rounded-full object-cover");
        const name = el("strong");
        const handle = el("span", { className: "text-muted" });
        const warning = el("p", { className: "font-semibold empty:hidden" });
        const text = el("p", { className: "whitespace-pre-line" });
        const hidden = el("p", { className: "text-sm text-muted" }, gettext("Sensitive images"));
        const images = el("div", { className: "group/images grid gap-2 has-[>:nth-child(2)]:grid-cols-2" });
        const linkImage = image("aspect-square w-24 flex-none object-cover");
        const linkTitle = el("strong", { className: "line-clamp-2" });
        const linkHost = el("span", { className: "text-sm text-muted" });
        const preview = el(
            "div",
            {
                className:
                    "flex overflow-hidden rounded-lg border border-zinc-200 dark:border-zinc-700",
            },
            linkImage,
            el(
                "div",
                { className: "flex min-w-0 flex-col justify-center px-4 py-2 leading-snug" },
                linkTitle,
                linkHost,
            ),
        );
        const source = el("a", {
            className: "self-start text-sm text-muted underline",
            target: "_blank",
            rel: "noopener",
        });
        const state = el("span", { className: "block text-sm text-muted empty:hidden", role: "status" });
        const problem = el("span", { className: ERROR, role: "alert" });
        const card = el(
            "div",
            {
                className:
                    "flex flex-col gap-2 rounded-lg border border-zinc-200 px-5 py-4 text-base/relaxed wrap-anywhere dark:border-zinc-700",
            },
            el(
                "div",
                { className: "flex items-center gap-3" },
                avatar,
                el("p", { className: "flex min-w-0 flex-wrap gap-x-2 leading-snug" }, name, handle),
            ),
            warning,
            text,
            hidden,
            images,
            preview,
            source,
            state,
            problem,
        );
        dom.append(bar(editor, key, toolGroup(reload, remove)), card);

        const showStored = (target, number) =>
            showImage(target, details(editor, key, number)?.src ?? "");

        return (node) => {
            const pending = uploads.get(key);
            const isLoading = Boolean(pending?.previews.length);
            shown = node.__url;
            name.textContent = node.__name;
            handle.textContent = node.__handle;
            warning.textContent = node.__warning;
            text.replaceChildren(
                ...node.__parts.map((part) =>
                    part.url ? el("span", { className: "text-accent" }, part.text) : part.text,
                ),
            );
            text.hidden = !node.__parts.length;
            imageCount = countImages(node.exportJSON());
            showStored(avatar, node.__avatar);
            hidden.hidden = !(node.__hidden && node.__images.length);
            images.hidden = !node.__images.length;
            while (images.children.length > node.__images.length) images.lastChild.remove();
            node.__images.forEach((each, index) => {
                const tile =
                    images.children[index] ??
                    images.appendChild(
                        el(
                            "div",
                            { className: "relative w-fit" },
                            image(
                                "max-w-full rounded-md group-has-[>:nth-child(2)]/images:aspect-4/3 group-has-[>:nth-child(2)]/images:w-full group-has-[>:nth-child(2)]/images:object-cover",
                            ),
                            el("span", { className: "absolute bottom-2 left-2 rounded-md bg-black/75 px-2 text-sm text-white" }, "Video"),
                        ),
                    );
                showStored(tile.firstChild, each.image);
                tile.lastChild.hidden = each.kind !== "video";
            });
            // As on the blog, images leave no room for it.
            preview.hidden = !node.__linkTitle || Boolean(node.__images.length);
            showStored(linkImage, node.__linkImage);
            linkTitle.textContent = node.__linkTitle;
            linkHost.textContent = hostOf(node.__link);
            remove.hidden = !(node.__avatar || node.__images.length || node.__linkImage);
            source.textContent = gettext("View on {site}").replace("{site}", hostOf(node.__url));
            if (/^https?:/.test(node.__url)) source.href = node.__url;
            state.textContent = isLoading ? gettext("Loading the page …") : "";
            problem.textContent = pending?.error ?? "";
            // A disabled button would lose the focus, and loadDetails() ignores a second press.
            reload.setAttribute("aria-disabled", isLoading);
        };
    }
}

// In milliseconds. Nobody needs a drawing of every letter.
const DRAWING_PAUSE = 300;

const RETRY_PAUSE = 5000;

const EXAMPLE = "flowchart TD\n    A[Idea] --> B[Text]\n    B --> C{Done?}";

export class DiagramNode extends Block {
    __code = "";
    __caption = "";
    __alt = "";
    __size = "regular";

    $config() {
        return this.config("diagram", {
            extends: DecoratorNode,
            json: nodeSchema()({
                code: withField(stringValue(), { field: "__code" }),
                caption: withField(stringValue(), { field: "__caption" }),
                alt: withField(stringValue(), { field: "__alt" }),
                size: withField(enumValue(SIZES), { field: "__size" }),
            }),
        });
    }

    build(dom, editor, key) {
        const [sizes, markSize] = sizeButtons(dom, editor, key);
        const code = codeField(editor, key, gettext("Diagram as Mermaid text"), EXAMPLE, (node, text) => {
            node.__code = text;
        });
        // It covers a corner of the text, so nothing moves when it comes and goes.
        const error = el("span", {
            className: `${ERROR} absolute right-2 bottom-2 max-w-[calc(100%-1rem)] rounded-md px-2 py-1 ${SOFT}`,
            role: "alert",
        });
        const source = el(
            "div",
            {
                className: `relative ${WHILE_OPEN}`,
            },
            code,
            error,
        );
        const drawing = el("div", {
            className:
                "[--pele-accent:var(--color-accent)] [--pele-font:var(--font-sans)] " +
                "[--pele-radius:8px] not-empty:py-3 dark:[--pele-bg:var(--color-zinc-950)]",
        });
        drawing.dataset.drawing = "";
        const frame = el("div", { className: "block-frame rounded-lg" }, source, drawing);
        const caption = field(
            editor,
            key,
            gettext("Caption (optional)"),
            CAPTION,
            (node, value) => {
                node.__caption = value;
            },
        );
        const alt = field(
            editor,
            key,
            gettext("Describe the diagram for people who cannot see it"),
            `${ALT} px-6 pt-0.5 text-center`,
            (node, value) => {
                node.__alt = value;
            },
        );

        dom.append(bar(editor, key, sizes), frame, caption, alt);

        let shown = "";
        let timer = 0;
        // Without a drawing of the current text, the text shows in a block that is not selected too.
        const markOpen = () => {
            dom.dataset.open = !drawing.hasChildNodes() || Boolean(error.textContent);
        };
        const draw = async (text) => {
            const answer = await drawDiagram(text);
            // Somebody went on writing, and a newer drawing follows.
            if (text !== shown) return;

            error.textContent = answer.error;
            // The last good one stays, so nothing jumps while a line is incomplete.
            if (answer.svg) drawing.replaceChildren(parseSvg(answer.svg));
            markOpen();
            dom.setAttribute("aria-busy", false);
            if (answer.isLost && dom.isConnected)
                timer = setTimeout(() => draw(text), RETRY_PAUSE);
        };

        return (node) => {
            const text = node.__code.trimEnd();
            markSize(node.__size);
            showCode(code, node.__code);
            show(caption, node.__caption);
            show(alt, node.__alt);
            caption.hidden = alt.hidden = !text;
            if (text !== shown) {
                const isFirst = !shown && !drawing.hasChildNodes() && !code.matches(":focus");
                shown = text;
                clearTimeout(timer);
                dom.setAttribute("aria-busy", Boolean(text));
                if (text) timer = setTimeout(() => draw(text), isFirst ? 0 : DRAWING_PAUSE);
                else {
                    drawing.replaceChildren();
                    error.textContent = "";
                }
            }
            // While the first drawing is on its way, the text would only flash up.
            if (!text) markOpen();
        };
    }
}

const hasScript = (code) => /<script\b/i.test(code);

export class HtmlNode extends Block {
    __html = "";
    // The images of the media page in the HTML, so nobody deletes them as unused.
    __images = [];
    __size = "regular";
    // Of the frame that the blog puts around code with a script.
    __height = 0;
    __narrowHeight = 0;

    $config() {
        return this.config("html", {
            extends: DecoratorNode,
            json: nodeSchema()({
                html: withField(stringValue(), { field: "__html" }),
                images: withField(arrayValue(picture), { field: "__images" }),
                size: withField(enumValue(SIZES), { field: "__size" }),
                height: withField(numberValue(), { field: "__height" }),
                narrowHeight: withField(numberValue(), { field: "__narrowHeight" }),
            }),
        });
    }

    build(dom, editor, key) {
        const [sizes, markSize] = sizeButtons(dom, editor, key, (size) => keepHeights(size));
        const field = codeField(
            editor,
            key,
            "HTML",
            gettext("HTML, also with <style> and <script>"),
            (node, text) => {
                node.__html = text;
                $noteImages(node);
            },
        );
        // The server refuses a change of the code from others.
        field.readOnly = !data.mayCode;
        const insertImage = button(
            gettext("Insert image"),
            icon("image"),
            () => {
                // The dialog takes the focus, and with it the place of the cursor in some browsers.
                const { selectionStart: start, selectionEnd: end } = field;
                pickImages(([number]) => {
                    const { src, width, height, alt } = imageData(number);
                    const image = el("img", { src, alt, width, height });
                    // As in the content: the address without the host, for the blog has another one.
                    image.setAttribute("src", src);
                    change(editor, key, (node) => {
                        const text = node.__html;
                        node.__html = text.slice(0, start) + image.outerHTML + text.slice(end);
                        $noteImages(node);
                    });
                });
            },
            { className: TOOL },
        );

        const problems = el("ul", {
            className: "px-4.5 pb-3 text-sm text-red-700 empty:hidden dark:text-red-300",
            role: "alert",
        });
        const source = el(
            "div",
            { className: `${WHILE_OPEN} rounded-lg ${SOFT}` },
            field,
            problems,
        );
        // It would swallow the click that selects the block.
        const preview = el("iframe", {
            className:
                "pointer-events-none block h-0 w-full group-[.selected]/block:pointer-events-auto",
            title: gettext("Preview"),
            sandbox: CODE_SANDBOX,
            tabIndex: -1,
            src: data.urls.codeFrame,
        });
        // Not by itself, since an endless loop could block the editor each time somebody opens it.
        const run = el(
            "button",
            {
                type: "button",
                className: "cursor-pointer text-accent hover:underline",
                // Safari would take the focus from the code, which hides the button.
                onmousedown: (event) => event.preventDefault(),
                onclick: () => {
                    isRunning = true;
                    reload();
                    keepHeights();
                },
            },
            gettext("Run JavaScript"),
        );
        const result = el(
            "div",
            { className: "py-3" },
            el(
                "div",
                {
                    className:
                        "mb-2 hidden justify-between text-sm font-medium text-muted group-focus-within/block:flex group-[.selected]/block:flex",
                },
                el("span", {}, gettext("Preview")),
                run,
            ),
            preview,
        );
        const frame = el("div", { className: "block-frame rounded-lg" }, source, result);
        dom.append(
            bar(editor, key, sizes, ...(data.mayCode ? [toolGroup(insertImage)] : [])),
            frame,
        );

        let shown = "",
            // The text that `answer` belongs to.
            checked = "",
            isOpened = false,
            timer = 0,
            answer = null,
            port = null,
            isRunning = false,
            failure = "";
        const tell = () => {
            const messages = [...(answer?.problems ?? []), failure].filter(Boolean);
            problems.replaceChildren(...messages.map((message) => el("li", {}, message)));
        };
        const draw = () => {
            if (answer) port?.postMessage({ html: answer.html ?? "", isRunning });
        };
        // The only way to end what a script started. It leaves no entry in the history.
        const reload = () => {
            failure = "";
            tell();
            preview.contentWindow?.location.replace(data.urls.codeFrame);
        };
        // Moving the block loads the frame again, which then needs the code again.
        connect(
            preview,
            (newPort) => {
                port = newPort;
                draw();
            },
            {
                onHeight: (pixels) => setHeight(preview, pixels),
                onError: (error) => {
                    failure = error;
                    tell();
                },
            },
        );

        /** Store how high the block is on the blog, so its page keeps the place free. Without a
         * script, the block needs none. */
        const keepHeights = async (size = dom.dataset.size) => {
            const [text, wasRunning] = [shown, isRunning];
            // The answer of the server is on its way, and check() measures it then.
            if (hasScript(text) && text !== checked) return;

            const code = { html: answer?.html ?? "", isRunning };
            const found = hasScript(text)
                ? await measureCode(data.urls.codeFrame, size, code)
                : { height: 0, narrowHeight: 0 };
            // A newer change or click measures again.
            if (text !== shown || wasRunning !== isRunning) return;

            const isNew = editor.getEditorState().read(() => {
                const node = $getNodeByKey(key);
                if (node?.__size !== size) return false;
                // What a script builds is missing here, so a height from an earlier run is better.
                if (hasScript(text) && !isRunning && node.__height) return false;
                return (
                    node.__height !== found.height || node.__narrowHeight !== found.narrowHeight
                );
            });
            if (!isNew) return;

            change(
                editor,
                key,
                (node) => {
                    node.__height = found.height;
                    node.__narrowHeight = found.narrowHeight;
                },
                { tags: [HISTORY_MERGE_TAG] },
            );
        };

        const check = async (text, isNew) => {
            const found = await checkCode(text);
            // Somebody went on writing, and a newer answer follows.
            if (text !== shown) return;

            answer = { ...answer, ...found };
            tell();
            if (isRunning) reload();
            else draw();
            dom.setAttribute("aria-busy", false);
            if (found.isLost && dom.isConnected) timer = setTimeout(() => check(text, isNew), RETRY_PAUSE);
            else checked = text;
            // Whoever only opens the page changes nothing.
            if (isNew || isRunning) keepHeights();
        };

        return (node) => {
            const text = node.__html;
            markSize(node.__size);
            showCode(field, text, 11);
            dom.dataset.open = !text.trim();
            run.hidden = !hasScript(text);
            result.hidden = !text.trim();
            const wasOpened = isOpened;
            isOpened = true;
            if (text === shown) return;

            const isFirst = !shown;
            shown = text;
            clearTimeout(timer);
            if (isRunning) {
                isRunning = false;
                reload();
            }
            dom.setAttribute("aria-busy", true);
            timer = setTimeout(() => check(text, wasOpened), isFirst ? 0 : DRAWING_PAUSE);
        };
    }
}

/** The place of the box with the parts of a series. The studio knows the series of the post. */
export class SeriesNode extends Block {
    __position = "regular";

    $config() {
        return this.config("series", {
            extends: DecoratorNode,
            json: nodeSchema()({
                position: withField(enumValue(POSITIONS), { field: "__position" }),
            }),
        });
    }

    build(dom, editor, key) {
        const [positions, markPosition] = positionButtons((position) =>
            change(editor, key, (node) => {
                node.__position = position;
            }),
        );
        const box = el("div", { className: `block-frame rounded-lg px-5 py-4 ${SOFT}` });
        dom.append(bar(editor, key, positions), box);

        // The panel beside the text may choose another series.
        return (node) => {
            // editor.css lets the text flow around it.
            dom.dataset.position = node.__position;
            markPosition(node.__position);
            if (!data.series) {
                const hint = gettext(
                    "This post belongs to no series yet. Choose one in the details.",
                );
                box.replaceChildren(el("p", { className: "text-muted" }, hint));
                return;
            }

            const { name, parts } = data.series;
            const items = parts.map(({ title, isCurrent }) =>
                el(
                    "li",
                    { className: isCurrent ? "font-semibold" : "" },
                    title || gettext("Untitled"),
                ),
            );
            box.replaceChildren(
                el(
                    "p",
                    {},
                    `${gettext("Series")} `,
                    el("span", { className: "font-semibold" }, name),
                ),
                el("ol", { className: "mt-2 list-decimal pl-6" }, ...items),
            );
        };
    }
}

/** Note the images whose address is in the HTML, also after an undo or a paste. */
function $noteImages(node) {
    // Nobody can tell whether an unknown one is still there.
    const unknown = node.__images.filter(({ image }) => !imageData(image));
    node.__images = [...unknown, ...imagesIn(node.__html).map((image) => ({ image }))];
}

/** The SVG of the server, which admits known elements only. */
const parseSvg = (svg) =>
    document.importNode(new DOMParser().parseFromString(svg, "image/svg+xml").documentElement, true);

function $withLink(block, url) {
    const node = $applyNodeReplacement(block);
    node.__url = url;
    if (url) linked.add(node.getKey());
    return node;
}

export const $bookmark = (url = "") => $withLink(new BookmarkNode(), url);
export const $diagram = () => $applyNodeReplacement(new DiagramNode());
export const $html = () => $applyNodeReplacement(new HtmlNode());
export const $series = () => $applyNodeReplacement(new SeriesNode());
export const $image = () => $applyNodeReplacement(new ImageNode());
export const $gallery = () => $applyNodeReplacement(new GalleryNode());
export const $embed = (url = "") => $withLink(new EmbedNode(), url);
export const isBlock = (node) => node instanceof Block;
