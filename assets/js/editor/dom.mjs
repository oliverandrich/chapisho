// SPDX-License-Identifier: AGPL-3.0-or-later
// Small helpers to build the parts of the editor.
import { data } from "./data.mjs";

/** The translation of a text. Python lists them all, see EDITOR_TEXTS in writing.py. */
export const gettext = (text) => data.texts[text] ?? text;

/** An element with properties, attributes (aria-*, role, data-*) and listeners (onclick). */
export function el(tag, props = {}, ...children) {
    const node = document.createElement(tag);

    for (const [key, value] of Object.entries(props)) {
        if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
        else if (key in node && !key.startsWith("aria")) node[key] = value;
        else node.setAttribute(key, value);
    }

    // Content blockers such as Wipr wrap append() and fail for a string.
    node.append(
        ...children.map((child) =>
            typeof child === "string" ? document.createTextNode(child) : child,
        ),
    );
    return node;
}

/** An icon of Lucide in the color of the text. Python lists them all, see EDITOR_ICONS in writing.py.
 * `classes` sets its size. */
export function icon(name, classes = "size-5") {
    const page = new DOMParser().parseFromString(data.icons[name], "text/html");
    const svg = document.importNode(page.body.firstElementChild, true);
    svg.setAttribute("class", classes);
    svg.setAttribute("aria-hidden", "true");
    return svg;
}

// In pixels: the space around a menu and its options, and the bar that covers the page.
const GAP = 6;
const BAR = 56;

/** Where a menu of this height fits beside a box, and how high it may be there. */
export function roomFor(height, { top, bottom }) {
    const below = innerHeight - bottom - 2 * GAP,
        above = top - BAR - 2 * GAP;
    const isAbove = below < height && above > below;
    return { isAbove, room: Math.min(height, isAbove ? above : below) };
}

/** Scroll a list to one of its options. scrollIntoView() would move the page as well. */
export function showOption(list, option) {
    const lowest = option.offsetTop - GAP;
    const highest = option.offsetTop + option.offsetHeight + GAP - list.clientHeight;
    list.scrollTop = Math.min(lowest, Math.max(highest, list.scrollTop));
}

/** The look of a button in a bar. Thin icons need more than a color to show the chosen one. */
export const TOOL = "tool-button aria-pressed:popup-active";

/** Buttons of a bar that belong together. A line separates them from the next group. */
export const toolGroup = (...buttons) => el("div", { className: "tool-group" }, ...buttons);

export function button(label, content, onclick, { className = "", ...props } = {}) {
    return el(
        "button",
        {
            type: "button",
            title: label,
            "aria-label": label,
            className: `cursor-pointer ${className}`,
            onclick,
            ...props,
        },
        content,
    );
}
