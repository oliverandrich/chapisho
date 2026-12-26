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

const PATHS = {
    image: "M4 5h16v14H4zM4 16l5-5 4 4 3-3 4 4M15 9h.01",
    gallery: "M4 4h7v7H4zM13 4h7v7h-7zM4 13h7v7H4zM13 13h7v7h-7z",
    embed: "M4 5h16v14H4zM10 9l5 3-5 3z",
    bookmark: "M3 6h18v12H3zM14 6v12M6 10h5M6 14h3",
    rule: "M4 12h16",
    quote: "M5 6v12M9 8h10M9 12h10M9 16h6",
    diagram: "M9 4h6v5H9zM3 15h6v5H3zM15 15h6v5h-6zM12 9v3M6 15v-3h12v3",
    code: "M9 7l-5 5 5 5M15 7l5 5-5 5",
    list: "M9 6h11M9 12h11M9 18h11M4.5 6h.01M4.5 12h.01M4.5 18h.01",
    numbers: "M10 6h10M10 12h10M10 18h10M4 5l1.5-1v5M4 14h2.5L4 18h2.5",
    link: "M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1",
    plus: "M12 5v14M5 12h14",
    up: "M12 19V5M6 11l6-6 6 6",
    down: "M12 5v14M6 13l6 6 6-6",
    trash: "M5 7h14M10 7V4h4v3M7 7l1 13h8l1-13",
    chevron: "M7 10l5 5 5-5",
    check: "M5 12l5 5 9-10",
    close: "M6 6l12 12M18 6L6 18",
};

/** An icon in the color of the text. `classes` sets its size. */
export function icon(name, classes = "size-5") {
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
    const attributes = {
        class: classes,
        viewBox: "0 0 24 24",
        fill: "none",
        stroke: "currentColor",
        "stroke-width": 1.7,
        "stroke-linecap": "round",
        "stroke-linejoin": "round",
        "aria-hidden": "true",
    };
    for (const [key, value] of Object.entries(attributes)) svg.setAttribute(key, value);
    path.setAttribute("d", PATHS[name]);
    svg.append(path);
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
