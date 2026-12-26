// SPDX-License-Identifier: AGPL-3.0-or-later
// Images, galleries, videos, diagrams and cards for other pages in the text.
import {
    $applyNodeReplacement,
    $createParagraphNode,
    $getNodeByKey,
    $getRoot,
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
import { data } from "./data.mjs";
import { button, el, gettext, icon } from "./dom.mjs";
import {
    describe,
    drawDiagram,
    imageData,
    loadBookmark,
    loadVideo,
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
                "group/block relative select-none data-[size=full]:col-[full] data-[size=wide]:col-[wide]",
        });
        dom.dataset.block = this.getType();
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

/** The buttons that move and delete a block. moved() gives the options for the update of a move. */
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
        button(gettext("Move up"), icon("arrow-up"), move(false), { className: "tool-button" }),
        button(gettext("Move down"), icon("arrow-down"), move(true), { className: "tool-button" }),
        button(gettext("Delete block"), icon("trash-2"), remove, { className: "tool-button" }),
    ];
}

/** The bar above a selected block: own buttons, then move and delete. */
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

/** A text field inside a block, which stores nothing. `rows` gives it several lines. */
function textField(editor, key, label, className, { placeholder = label, rows = 0 } = {}) {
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
    return input;
}

/** A text field that is a part of the text. set() stores its value in the node. */
function field(editor, key, label, className, set, options) {
    const input = textField(editor, key, label, className, options);
    input.addEventListener("input", () => change(editor, key, (node) => set(node, input.value)));
    return input;
}

/** The field for the description of an image. sync() gets the number of the image and its details,
 * and hasFailed after an upload that gave none. */
function altField(editor, key, className) {
    const label = gettext("Describe the image for people who cannot see it");
    const input = textField(editor, key, label, className);
    input.maxLength = data.descriptionLength;
    let image = 0;
    // What somebody writes during the upload, before the image has a number.
    let early = "";
    input.addEventListener("input", () => {
        if (image) describe(image, input.value);
        else early = input.value;
    });

    const sync = (number, { alt = "", isFixed = false } = {}, hasFailed = false) => {
        // The next image is another one.
        if (!number && (image || hasFailed)) early = input.value = "";
        image = number;
        input.readOnly = isFixed;
        if (!number) return;

        const text = early;
        early = "";
        show(input, text || alt);
        // Outside of the update that draws the block.
        if (text) queueMicrotask(() => describe(number, text));
    };
    return { input, sync };
}

function show(input, value) {
    if (input.value !== value) input.value = value;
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
    const library = (className) =>
        button(gettext("From the media"), gettext("From the media"), pick, { className });
    const zone = el(
        "div",
        {
            className: `block-frame flex min-h-44 flex-col items-center justify-center gap-3 rounded-lg p-4 ${SOFT}`,
        },
        icon(multiple ? "images" : "image", "size-8 text-muted"),
        el("div", { className: "grid grid-cols-2 gap-2" }, upload, library(way)),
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

const SIZES = ["regular", "wide", "full"];

/** The buttons that choose the size of a block, and a function that marks the chosen one. */
function sizeButtons(dom, editor, key) {
    const names = {
        regular: gettext("Normal"),
        wide: gettext("Wide"),
        full: gettext("Full width"),
    };
    const sizes = SIZES.map((size) =>
        button(
            names[size],
            names[size],
            () =>
                change(editor, key, (node) => {
                    node.__size = size;
                }),
            { className: "tool-button" },
        ),
    );
    const mark = (chosen) => {
        dom.dataset.size = chosen;
        sizes.forEach((control, index) =>
            control.setAttribute("aria-pressed", SIZES[index] === chosen),
        );
    };
    return [sizes, mark];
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
                "block-frame block h-auto w-full rounded-md group-aria-busy/block:animate-pulse group-data-[size=full]/block:rounded-none",
            draggable: false,
        });
        const alt = altField(editor, key, `${ALT} px-6 pt-0.5 text-center`);
        const caption = field(
            editor,
            key,
            gettext("Caption (optional)"),
            CAPTION,
            (node, value) => {
                node.__caption = value;
            },
        );
        const remove = button(
            gettext("Remove image"),
            gettext("Remove image"),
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
            { className: "tool-button" },
        );
        const own = el(
            "div",
            { className: "border-zinc-200 px-0.5 sm:border-x dark:border-zinc-700" },
            remove,
        );
        dom.append(bar(editor, key, ...sizes, own), input, zone, error, image, caption, alt.input);

        return (node) => {
            const pending = uploads.get(key);
            const stored = details(editor, key, node.__image);
            const src = pending?.previews[0] ?? stored?.src ?? "";
            markSize(node.__size);
            dom.setAttribute("aria-busy", Boolean(pending?.previews.length));
            zone.hidden = Boolean(src) || (node.__image > 0 && !stored);
            image.hidden = caption.hidden = alt.input.hidden = own.hidden = !src;
            remove.disabled = Boolean(pending?.previews.length);
            if (src && image.getAttribute("src") !== src) image.src = src;
            // The browser reserves the space before the image arrives.
            if (stored?.width && !pending)
                Object.assign(image, { width: stored.width, height: stored.height });
            image.alt = stored?.alt ?? "";
            error.textContent =
                pending?.error ?? (stored?.missing ? gettext("This image no longer exists.") : "");
            alt.sync(node.__image, stored, Boolean(pending?.error));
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
            className: "tool-button",
        });
        const more = library("tool-button");
        dom.dataset.size = "wide";
        dom.append(
            bar(editor, key, add, more),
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

            const alt = altField(
                editor,
                key,
                `absolute bottom-2 left-2 w-[calc(100%-16px)] rounded-md bg-zinc-900/85 px-2.5 py-1.5 text-[0.8125rem] text-white outline-none select-text placeholder:text-zinc-300 ${ON_TILE}`,
            );
            alts.push(alt);
            const TILE_BUTTON = {
                className: "grid size-8 place-items-center rounded-md bg-zinc-900/85 text-base text-white",
            };
            cell.append(
                el(
                    "div",
                    {
                        className: `absolute top-2 right-2 flex gap-1 ${ON_TILE}`,
                    },
                    ...(index
                        ? [button(gettext("Move left"), "←", () => reorder(index, index - 1), TILE_BUTTON)]
                        : []),
                    ...(last
                        ? []
                        : [button(gettext("Move right"), "→", () => reorder(index, index + 1), TILE_BUTTON)]),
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
                alt.input,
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

        // Those of the drawn tiles, in the same order.
        let alts = [];
        let drawn = null;
        return (node) => {
            const pending = uploads.get(key);
            const unknown = { src: "", width: 3, height: 2 };
            const stored = node.__images.map(({ image }) => details(editor, key, image));
            const images = [
                // A new description changes a field, not the tiles.
                ...stored.map((image) => ({ ...unknown, ...image, alt: undefined })),
                ...(pending?.previews ?? []).map((src) => ({ ...unknown, src, isPreview: true })),
            ];
            const state = JSON.stringify(images);
            if (state !== drawn) {
                alts = [];
                rows.replaceChildren(
                    ...images.map((item, index) => tile(item, index, index === images.length - 1)),
                );
            }
            drawn = state;
            // Apart from the tiles, whose fields would lose the cursor if they were built anew.
            stored.forEach((image, index) => {
                alts[index].sync(node.__images[index].image, image);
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

// Python writes a named group as (?P<name>…), JavaScript as (?<name>…).
const VIDEOS = data.videos.map(({ name, pattern }) => [
    name,
    new RegExp(`^(?:${pattern.replaceAll("(?P<", "(?<")})$`),
]);
export const provider = (url) => VIDEOS.find(([, pattern]) => pattern.test(url))?.[0];

/** Let the server fetch what belongs to a link. Publishing waits for it, as it does for an upload.
 * `store` puts the answer of `load` into the node. Undo takes it back along with the link,
 * unless `tag` asks for a step of its own. */
async function loadDetails(editor, key, url, load, store, tag = HISTORY_MERGE_TAG) {
    if (uploads.get(key)?.url === url) return;

    const state = { url, previews: [url], error: "" };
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

const loadPreview = (editor, key, url) =>
    loadDetails(editor, key, url, loadVideo, (node, { image, title }) => {
        node.__image = image;
        node.__title = title;
    });

/** The keys of new blocks that already have a link, such as a pasted one. */
const linked = new Set();

export class EmbedNode extends Block {
    __url = "";
    __image = 0;
    __title = "";
    __size = "regular";

    $config() {
        return this.config("embed", {
            extends: DecoratorNode,
            json: nodeSchema()({
                url: withField(stringValue(), { field: "__url" }),
                image: withField(numberValue(), { field: "__image" }),
                title: withField(stringValue(), { field: "__title" }),
                size: withField(enumValue(SIZES), { field: "__size" }),
            }),
        });
    }

    build(dom, editor, key) {
        dom.classList.add("block-frame", "rounded-lg");
        const [sizes, markSize] = sizeButtons(dom, editor, key);
        const poster = el("img", {
            className:
                "block aspect-video h-auto w-full rounded-t-lg object-cover group-data-[size=full]/block:rounded-none",
            draggable: false,
            alt: "",
        });
        const name = el("strong");
        const address = el("span", { className: "block text-sm break-all text-muted" });
        const state = el("span", { className: "block text-sm break-all text-muted", role: "status" });
        const problem = el("span", { className: ERROR, role: "alert" });
        let shown = "";
        const LINK = { className: "mt-1.5 text-sm text-accent" };
        const load = button(
            gettext("Load preview image"),
            gettext("Load preview image"),
            () => loadPreview(editor, key, shown),
            LINK,
        );
        const remove = button(
            gettext("Remove image"),
            gettext("Remove image"),
            () =>
                change(editor, key, (node) => {
                    node.__image = 0;
                }),
            LINK,
        );
        const card = el(
            "div",
            {
                className: `flex items-center gap-4 rounded-lg px-5 py-4.5 text-base/snug [img:not([hidden])+&]:rounded-t-none ${SOFT}`,
            },
            icon("square-play", "size-8 flex-none text-accent"),
            el("div", {}, name, address, state, problem, load, remove),
        );
        card.dataset.card = "";
        const error = el("span", { className: ERROR, role: "alert" });
        const input = el("input", {
            type: "url",
            className: "w-full text-base outline-none",
            placeholder: gettext("Paste a YouTube or Vimeo link"),
            "aria-label": gettext("Link to the video"),
        });
        const form = el("div", { className: `rounded-lg px-5 py-4.5 ${SOFT}` }, input, error);
        isolate(input);

        /** Store a supported link, and tell whether it is one. */
        const apply = () => {
            const url = input.value.trim();
            const isSupported = Boolean(provider(url));
            error.textContent = !url || isSupported ? "" : gettext("This link is not supported.");
            if (isSupported) {
                change(editor, key, (node) => {
                    node.__url = url;
                });
                loadPreview(editor, key, url);
            }
            return isSupported;
        };
        input.addEventListener("change", apply);
        input.addEventListener("keydown", (event) => {
            if (event.key !== "Enter") return;

            event.preventDefault();
            if (apply()) continueBelow(editor, key);
        });
        dom.append(bar(editor, key, ...sizes), form, poster, card);
        // Not before Lexical has finished drawing.
        if (linked.delete(key)) queueMicrotask(() => loadPreview(editor, key, shown));

        return (node) => {
            const pending = uploads.get(key);
            const isLoading = Boolean(pending?.previews.length);
            const image = details(editor, key, node.__image);
            const src = image?.src ?? "";
            shown = node.__url;
            markSize(node.__size);
            form.hidden = Boolean(node.__url);
            card.hidden = !node.__url;
            poster.hidden = !src;
            if (src && poster.getAttribute("src") !== src) poster.src = src;
            name.textContent = node.__title || (provider(node.__url) ?? "");
            address.textContent = node.__url;
            state.textContent = isLoading ? gettext("Loading the preview image …") : "";
            problem.textContent =
                pending?.error || (image?.missing ? gettext("This image no longer exists.") : "");
            // An image can be missing, such as one deleted among the media.
            load.hidden = isLoading || (node.__image > 0 && !image?.missing);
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
        const load = (tag) => {
            const [oldTitle, oldDescription] = [title.value, description.value];
            const store = (node, answer) => {
                // Somebody may have typed while the page was on its way.
                if (answer.title && node.__title === oldTitle) node.__title = answer.title;
                if (answer.description && node.__description === oldDescription)
                    node.__description = answer.description;
                node.__site = answer.site;
                node.__image = answer.image;
            };
            loadDetails(editor, key, shown, loadBookmark, store, tag);
        };
        const TOOL = { className: "tool-button" };
        const reload = button(gettext("Load again"), gettext("Load again"), () => load(HISTORY_PUSH_TAG), TOOL);
        const remove = button(
            gettext("Remove image"),
            gettext("Remove image"),
            () => {
                // The button goes away, and the focus would go with it.
                title.focus();
                change(editor, key, (node) => {
                    node.__image = 0;
                });
            },
            TOOL,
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

        const error = el("span", { className: ERROR, role: "alert" });
        const input = el("input", {
            type: "url",
            className: "w-full text-base outline-none",
            placeholder: gettext("Paste the address of a page"),
            "aria-label": gettext("Link to the page"),
        });
        const form = el("div", { className: `rounded-lg px-5 py-4.5 ${SOFT}` }, input, error);
        isolate(input);

        /** Store a usable address, and tell whether it is one. */
        const apply = () => {
            const text = input.value.trim();
            const url = pageUrl(text);
            error.textContent = !text || url ? "" : gettext("This link is not supported.");
            // Leaving the field after Enter reports the same address again.
            if (url && url !== shown) {
                change(editor, key, (node) => {
                    node.__url = url;
                });
                shown = url;
                load();
            }
            return Boolean(url);
        };
        input.addEventListener("change", apply);
        input.addEventListener("keydown", (event) => {
            if (event.key !== "Enter") return;

            event.preventDefault();
            if (apply()) continueBelow(editor, key);
        });
        dom.append(bar(editor, key, reload, remove), form, card);
        // Not before Lexical has finished drawing.
        if (linked.delete(key)) queueMicrotask(() => load());

        return (node) => {
            const pending = uploads.get(key);
            const isLoading = Boolean(pending?.previews.length);
            const stored = details(editor, key, node.__image);
            const src = stored?.src ?? "";
            shown = node.__url;
            form.hidden = Boolean(node.__url);
            card.hidden = reload.hidden = !node.__url;
            picture.hidden = !src;
            if (src && image.getAttribute("src") !== src) image.src = src;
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
        const code = el("textarea", {
            className:
                "block w-full resize-none overflow-x-auto rounded-lg px-4.5 py-4 font-mono text-[15px]/relaxed " +
                `whitespace-pre outline-none select-text pointer-coarse:text-base ${SOFT}`,
            placeholder: EXAMPLE,
            "aria-label": gettext("Diagram as Mermaid text"),
            spellcheck: false,
            autocapitalize: "off",
        });
        // It covers a corner of the text, so nothing moves when it comes and goes.
        const error = el("span", {
            className: `${ERROR} absolute right-2 bottom-2 max-w-[calc(100%-1rem)] rounded-md px-2 py-1 ${SOFT}`,
            role: "alert",
        });
        const source = el(
            "div",
            {
                className:
                    "relative hidden group-focus-within/block:block group-[.selected]/block:block " +
                    "group-data-[open=true]/block:block",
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

        isolate(code);
        code.addEventListener("input", () =>
            change(editor, key, (node) => {
                node.__code = code.value;
            }),
        );
        code.addEventListener("keydown", (event) => {
            const isAtEnd = code.selectionStart === code.value.length;
            if (event.key !== "ArrowDown" || event.shiftKey || event.isComposing || !isAtEnd)
                return;

            event.preventDefault();
            continueBelow(editor, key);
        });
        dom.append(bar(editor, key, ...sizes), frame, caption, alt);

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
            show(code, node.__code);
            // One more than the text has, which leaves room for the message.
            code.rows = Math.max(3, code.value.split("\n").length + 1);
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
export const $image = () => $applyNodeReplacement(new ImageNode());
export const $gallery = () => $applyNodeReplacement(new GalleryNode());
export const $embed = (url = "") => $withLink(new EmbedNode(), url);
export const isBlock = (node) => node instanceof Block;
