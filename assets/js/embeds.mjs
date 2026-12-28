// SPDX-License-Identifier: AGPL-3.0-or-later
// Plays the videos of a blog in place, and shows the originals of posts and the frames of other
// sites. Until a click, nothing loads from the provider, so it learns nothing about the readers of the page.
// The settings of a blog may exempt the frames from the click.

import { MAX_HEIGHT, onHeight, reportedHeight, SANDBOX } from "./frames.mjs";

const NAMES = { youtube: "YouTube", x: "X", bluesky: "Bluesky" };
/** Whom a click tells about the reader. A host stands for any other site or server. */
const nameOf = ({ dataset: { host, provider } }) =>
    host?.replace(/^www\./, "") ?? NAMES[provider];
// Between the widths that the editor measures: that of a phone and that of the text.
const NARROW = 500;

// A time such as 90, 90s or 1h2m3s.
function seconds(time) {
    const match = /^(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s?)?$/.exec(time ?? "");
    const [hours, minutes, rest] = (match ?? []).slice(1).map((part) => Number(part ?? 0));
    return match ? hours * 3600 + minutes * 60 + rest : 0;
}

const PLAYERS = {
    youtube: ({ video }, link) => {
        const url = new URL(video, "https://www.youtube-nocookie.com/embed/");
        url.searchParams.set("autoplay", 1);
        const start = seconds(link.searchParams.get("t") ?? link.searchParams.get("start"));
        if (start) url.searchParams.set("start", start);
        return url;
    },
    peertube: ({ video, host }, link) => {
        const url = new URL(video, `https://${host}/videos/embed/`);
        url.searchParams.set("autoplay", 1);
        // Otherwise other viewers of the video learn the address of the reader.
        url.searchParams.set("p2p", 0);
        const start = seconds(link.searchParams.get("start"));
        if (start) url.searchParams.set("start", start);
        return url;
    },
};

/** Put the player in place of the preview image. The title stays below it, as a link. */
function play(link) {
    const frame = document.createElement("iframe");
    frame.title = link.textContent;
    frame.width = 560;
    frame.height = 315;
    frame.allow = "autoplay; encrypted-media; fullscreen; picture-in-picture";
    frame.allowFullscreen = true;
    // The site sends no referrer to others, but YouTube plays nothing without one.
    frame.referrerPolicy = "strict-origin-when-cross-origin";
    if (link.dataset.host) frame.sandbox = `${SANDBOX} allow-forms`;
    frame.src = PLAYERS[link.dataset.provider](link.dataset, new URL(link.href));

    link.querySelector("picture, img")?.remove();
    link.before(frame);
    link.closest(".video").classList.add("playing");
    // It stands where somebody just clicked, so the page need not scroll there.
    frame.focus({ preventScroll: true });
}

/** Whether a click opens a new tab or saves the link. */
const opensElsewhere = (event) =>
    event.ctrlKey || event.metaKey || event.shiftKey || event.altKey;

const texts = document.querySelector("script[data-video-hint]").dataset;

for (const link of document.querySelectorAll(".video:not(.frame) a[data-provider]")) {
    const name = nameOf(link);
    const hint = document.createElement("small");
    hint.textContent = texts.videoHint.replace("{name}", name);
    link.after(hint);

    const start = (event) => {
        if (opensElsewhere(event)) return;

        event.preventDefault();
        link.removeEventListener("click", start);
        play(link);
        hint.textContent = texts.videoPlaying.replace("{name}", name);
    };
    link.addEventListener("click", start);
}

/** The frame of another site. */
function siteFrame(link, height) {
    const frame = document.createElement("iframe");
    frame.title = link.textContent;
    frame.allow = "encrypted-media; fullscreen; picture-in-picture";
    frame.allowFullscreen = true;
    frame.referrerPolicy = "strict-origin-when-cross-origin";
    frame.sandbox = `${SANDBOX} allow-forms`;
    frame.loading = "lazy";
    frame.src = link.href;

    const apply = (pixels) => {
        // A border of the theme is part of the height.
        const border = frame.offsetHeight - frame.clientHeight;
        frame.style.height = `${pixels + border}px`;
    };
    // The themes give it the shape of a video otherwise.
    if (height) frame.style.height = `${height}px`;
    onHeight(frame, reportedHeight, apply);
    return frame;
}

/** What stands in the place of a frame until somebody asks for it. */
function overlay(name, title, height) {
    const box = document.createElement("div");
    box.className = "overlay";
    // The shape of a video would count as its least height.
    if (height) Object.assign(box.style, { height: `${height}px`, aspectRatio: "auto" });
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = texts.loadFrame;
    const hint = document.createElement("small");
    hint.textContent = texts.frameHint.replace("{name}", name);
    if (title) {
        const heading = document.createElement("strong");
        heading.textContent = title;
        box.append(heading);
    }
    box.append(button, hint);
    return [box, button];
}

for (const link of document.querySelectorAll(".video.frame a[data-provider]")) {
    const name = nameOf(link);
    const { title, height, narrowHeight } = link.dataset;
    const isNarrow = link.closest("figure").clientWidth < NARROW;
    const pixels = Math.min(Number((isNarrow && narrowHeight) || height || 0), MAX_HEIGHT);

    const caption = document.createElement("figcaption");
    link.replaceWith(caption);
    link.textContent = title ?? name;
    caption.append(link, title ? ` · ${name}` : "");
    if (!texts.framesWait) {
        caption.before(siteFrame(link, pixels));
        continue;
    }

    const [box, button] = overlay(name, title, pixels);
    caption.before(box);
    button.addEventListener("click", () => {
        const frame = siteFrame(link, pixels);
        box.replaceWith(frame);
        // It stands where somebody just clicked, so the page need not scroll there.
        frame.focus({ preventScroll: true });
    });
}

// Addresses of the frames for posts, and how each one reports its height.
const ORIGINALS = {
    x: {
        address: ({ post }) => {
            const url = new URL("https://platform.twitter.com/embed/Tweet.html");
            url.searchParams.set("id", post);
            url.searchParams.set("dnt", true);
            // The others ask the browser themselves.
            const isDark = matchMedia("(prefers-color-scheme: dark)").matches;
            url.searchParams.set("theme", isDark ? "dark" : "light");
            return url;
        },
        height: ({ "twttr.embed": call }) =>
            call?.method === "twttr.private.resize" && call.params?.[0]?.height,
    },
    bluesky: {
        address: ({ author, post }) => {
            // The frame reports its height only with a number of its own.
            const path = `/embed/${author}/app.bsky.feed.post/${post}?id=1`;
            return new URL(path, "https://embed.bsky.app");
        },
        height: ({ height }) => height,
    },
    mastodon: {
        address: ({ host, author, post }) => new URL(`https://${host}/${author}/${post}/embed`),
        height: ({ type, height }) => type === "setHeight" && height,
    },
};

/** Put the original of a post in place of its words. The line with the source stays below it. */
function showOriginal(link) {
    const { address, height } = ORIGINALS[link.dataset.provider];
    const figure = link.closest(".social-post");
    const frame = document.createElement("iframe");
    frame.title = figure.querySelector("strong").textContent;
    frame.src = address(link.dataset);
    frame.sandbox = SANDBOX;
    const read = (data) => data && typeof data === "object" && height(data);
    onHeight(frame, read, (pixels) => {
        frame.height = pixels;
    });
    // Mastodon reports its height only when asked.
    frame.addEventListener("load", () =>
        frame.contentWindow.postMessage({ type: "setHeight", id: 1 }, new URL(frame.src).origin),
    );

    const caption = link.closest("figcaption");
    for (const part of [...figure.children]) if (part !== caption) part.remove();
    figure.prepend(frame);
    frame.focus({ preventScroll: true });
}

for (const link of document.querySelectorAll(".social-post a[data-provider]")) {
    const name = nameOf(link);
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = texts.showPost.replace("{name}", name);
    button.addEventListener("click", () => {
        const note = document.createElement("small");
        note.textContent = texts.postShown.replace("{name}", name);
        button.replaceWith(note);
        showOriginal(link);
    });
    link.closest("figcaption").append(button);

    // The preview images of its videos lead to the post for anybody without this script.
    for (const video of link.closest(".social-post").querySelectorAll(".play")) {
        video.title = button.textContent;
        video.addEventListener("click", (event) => {
            if (opensElsewhere(event)) return;

            event.preventDefault();
            button.click();
        });
    }
}
