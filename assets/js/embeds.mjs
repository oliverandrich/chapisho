// SPDX-License-Identifier: AGPL-3.0-or-later
// Plays the videos of a blog in place, and shows the originals of posts and the frames of other
// sites. Until a click, nothing loads from the provider, so it learns nothing about the readers of the page.

const NAMES = { youtube: "YouTube", vimeo: "Vimeo", tiktok: "TikTok", x: "X", bluesky: "Bluesky" };
/** Whom a click tells about the reader. A host stands for any other site or server. */
const nameOf = ({ dataset: { host, provider } }) =>
    host?.replace(/^www\./, "") ?? NAMES[provider];
// In pixels. A long post with several images needs less.
const MAX_HEIGHT = 5000;
// Any site or server may be behind a frame. It must not send the reader to another page.
const SANDBOX = "allow-same-origin allow-scripts allow-popups allow-popups-to-escape-sandbox";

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
    vimeo: ({ video, key }, link) => {
        const url = new URL(video, "https://player.vimeo.com/video/");
        url.searchParams.set("autoplay", 1);
        url.searchParams.set("dnt", 1);
        // An unlisted video needs it.
        if (key) url.searchParams.set("h", key);
        const start = seconds(new URLSearchParams(link.hash.slice(1)).get("t"));
        if (start) url.hash = `t=${start}s`;
        return url;
    },
    tiktok: ({ video }) => {
        const url = new URL(video, "https://www.tiktok.com/player/v1/");
        url.searchParams.set("autoplay", 1);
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
    frame: (_details, link) => link,
};

/** The height that a frame reports in one of the usual forms, some of them in a string. */
function reportedHeight(message) {
    let data = message;
    try {
        if (typeof message === "string") data = JSON.parse(message);
    } catch {
        return 0;
    }

    // AMP, which Datawrapper follows, and Embedly.
    if (data?.type === "embed-size" || data?.context === "iframe.resize") return Number(data.height);
    // Instagram.
    return data?.type === "MEASURE" ? Number(data.details?.height) : 0;
}

/** Call `apply` with each height in pixels that `read` finds in a message of the frame. */
function onHeight(frame, read, apply) {
    addEventListener("message", ({ source, data }) => {
        if (source !== frame.contentWindow) return;

        const pixels = Math.ceil(read(data));
        if (pixels > 0) apply(Math.min(pixels, MAX_HEIGHT));
    });
}

/** Give a frame its own height. The themes give it the shape of a video otherwise. */
function fitHeight(frame, height) {
    const apply = (pixels) => {
        // A border of the theme is part of the height.
        const border = frame.offsetHeight - frame.clientHeight;
        frame.style.height = `${pixels + border}px`;
    };
    if (height > 0) apply(Math.min(height, MAX_HEIGHT));
    onHeight(frame, reportedHeight, apply);
}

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
    if (link.dataset.provider === "frame") fitHeight(frame, Number(link.dataset.height ?? 0));
    // It stands where somebody just clicked, so the page need not scroll there.
    frame.focus({ preventScroll: true });
}

/** Name the source of a loaded frame as a caption, since charts and maps have no room for a bar. */
function addCaption(link, source) {
    const { title } = link.dataset;
    const caption = document.createElement("figcaption");
    link.replaceWith(caption);
    link.textContent = title ?? nameOf(link);
    caption.append(link, title ? ` · ${source}` : "");
}

/** Whether a click opens a new tab or saves the link. */
const opensElsewhere = (event) =>
    event.ctrlKey || event.metaKey || event.shiftKey || event.altKey;

const texts = document.querySelector("script[data-video-hint]").dataset;

for (const link of document.querySelectorAll(".video a[data-provider]")) {
    const name = nameOf(link);
    const isFrame = link.dataset.provider === "frame";
    const hint = document.createElement("small");
    hint.textContent = (isFrame ? texts.frameHint : texts.videoHint).replace("{name}", name);
    link.after(hint);

    const start = (event) => {
        if (opensElsewhere(event)) return;

        event.preventDefault();
        link.removeEventListener("click", start);
        play(link);
        if (isFrame) {
            hint.remove();
            addCaption(link, texts.framePlaying.replace("{name}", name));
        } else {
            hint.textContent = texts.videoPlaying.replace("{name}", name);
        }
    };
    link.addEventListener("click", start);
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
