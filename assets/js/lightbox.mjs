// SPDX-License-Identifier: AGPL-3.0-or-later
// Shows the images of a post large, one after another. No CSS can do that: <dialog> brings the
// focus and Escape, and scroll snap the swipe, but neither knows the other images of the post.

const { images, ...texts } = document.querySelector("script[data-lightbox]").dataset;
// The credit of each image that readers can enlarge, by its address.
const CREDITS = JSON.parse(images);

const ICONS = {
    close: "M18 6 6 18M6 6l12 12",
    previous: "m15 18-6-6 6-6",
    next: "m9 18 6-6-6-6",
};

function element(name, part, ...children) {
    const made = document.createElement(name);
    made.className = part ? `lightbox-${part}` : "lightbox";
    made.append(...children);
    return made;
}

// The ad blocker Wipr for Safari wraps append(), and its version fails for a text.
const line = (part, text) => Object.assign(element("p", part), { textContent: text });

function button(part, press) {
    const made = element("button", part);
    made.type = "button";
    made.title = texts[part];
    made.ariaLabel = texts[part];
    made.innerHTML = `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${ICONS[part]}"/></svg>`;
    made.addEventListener("click", press);
    return made;
}

/** The caption without the credits behind it, which name those of a whole gallery. */
function captionOf(figure) {
    const caption = figure?.querySelector("figcaption")?.cloneNode(true);
    caption?.querySelector(".credit")?.remove();
    return caption?.textContent.replace(/\s*·\s*$/, "").trim() ?? "";
}

function linesOf(image, openers) {
    const figure = image.closest("figure");
    const caption = captionOf(figure);
    // The caption of a gallery is about all of its images, so the description tells them apart.
    const isShared = openers.filter((other) => figure?.contains(other)).length > 1;
    const words = isShared ? [caption, image.alt] : [caption || image.alt];
    const lines = words.filter(Boolean).map((text) => line("text", text));

    const { credit, url } = CREDITS[image.getAttribute("src")];
    // The word of the theme, which may have none.
    const label = texts.credit && `${texts.credit} `;
    if (credit && url) {
        const link = Object.assign(document.createElement("a"), { href: url, textContent: credit });
        lines.push(element("p", "credit", document.createTextNode(label), link));
    } else if (credit) {
        lines.push(line("credit", label + credit));
    }
    return lines;
}

function slide(image, openers) {
    const shown = new Image();
    // Before the address, so that only the images near the visible one load.
    shown.loading = "lazy";
    shown.alt = image.alt;
    const srcset = image.closest("picture")?.querySelector("source")?.srcset;
    const picture = document.createElement("picture");
    if (srcset) {
        const source = document.createElement("source");
        const [width, height] = ["width", "height"].map((side) => Number(image.getAttribute(side)));
        source.type = "image/avif";
        source.sizes = `min(${width}px, 100vw, ${(100 * width) / height}vh)`;
        source.srcset = srcset;
        picture.append(source);
    }
    picture.append(shown);
    shown.src = image.src;

    const lines = linesOf(image, openers);
    const caption = lines.length ? [element("figcaption", "caption", ...lines)] : [];
    return element("figure", "slide", picture, ...caption);
}

function open(chosen, openers) {
    const slides = openers.map((image) => slide(image, openers));
    const strip = element("div", "strip", ...slides);
    const count = element("p", "count");
    count.ariaLive = "polite";
    const previous = button("previous", () => show(current - 1));
    const next = button("next", () => show(current + 1));
    const close = button("close", () => dialog.close());
    close.autofocus = true;
    const dialog = element("dialog", "", strip, close);
    dialog.ariaLabel = texts.title;
    if (slides.length > 1) dialog.append(previous, next, count);

    let current = openers.indexOf(chosen);
    let rest;
    function tell() {
        count.textContent = `${current + 1} / ${slides.length}`;
        // A disabled button would lose the focus, and the keys with it.
        previous.ariaDisabled = String(current === 0);
        next.ariaDisabled = String(current === slides.length - 1);
    }
    function show(number, behavior = "auto") {
        // It would read the place of the step before.
        clearTimeout(rest);
        current = Math.max(0, Math.min(number, slides.length - 1));
        strip.scrollTo({ left: current * strip.clientWidth, behavior });
        tell();
    }

    dialog.addEventListener("keydown", (event) => {
        const step = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
        if (!step || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;

        event.preventDefault();
        show(current + step);
    });
    // After a swipe. While the strip still moves, it stands between two images.
    strip.addEventListener("scroll", () => {
        clearTimeout(rest);
        rest = setTimeout(() => {
            current = Math.round(strip.scrollLeft / strip.clientWidth);
            tell();
        }, 150);
    });
    dialog.addEventListener("click", ({ target }) => {
        if (!target.closest("img, figcaption, button")) dialog.close();
    });
    dialog.addEventListener("close", () => {
        clearTimeout(rest);
        dialog.remove();
    });

    document.body.append(dialog);
    dialog.showModal();
    show(current, "instant");
}

const posts = new Map();
for (const image of document.querySelectorAll("img")) {
    // A link leads elsewhere, and a block for HTML belongs to its author.
    const isOwn = image.getAttribute("src") in CREDITS && !image.closest("a, .custom-html");
    if (!isOwn) continue;

    // Lists show several posts. Themes mark each one, for the readers of webmentions.
    const post = image.closest(".h-entry") ?? document.body;
    const openers = posts.get(post) ?? [];
    posts.set(post, [...openers, image]);
}

for (const openers of posts.values()) {
    for (const image of openers) {
        // A <button> around the image would break the rules of a theme for its parent.
        image.classList.add("lightbox-opener");
        image.role = "button";
        image.tabIndex = 0;
        image.ariaHasPopup = "dialog";
        image.ariaLabel = [texts.enlarge, image.alt].filter(Boolean).join(": ");
        image.addEventListener("click", () => open(image, openers));
        image.addEventListener("keydown", (event) => {
            if (event.key !== "Enter" && event.key !== " ") return;

            // The space bar would scroll the page.
            event.preventDefault();
            open(image, openers);
        });
    }
}
