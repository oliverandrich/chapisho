// SPDX-License-Identifier: AGPL-3.0-or-later
// Plays the videos of a blog in place. Until a click, each one is a link to its provider,
// so the provider learns nothing about the readers of the page.

const NAMES = { youtube: "YouTube", vimeo: "Vimeo" };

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
};

function play(link, hint) {
    const frame = document.createElement("iframe");
    frame.title = link.textContent;
    frame.width = 560;
    frame.height = 315;
    frame.allow = "autoplay; encrypted-media; fullscreen; picture-in-picture";
    frame.allowFullscreen = true;
    // The site sends no referrer to others, but YouTube plays nothing without one.
    frame.referrerPolicy = "strict-origin-when-cross-origin";
    frame.src = PLAYERS[link.dataset.provider](link.dataset, new URL(link.href));

    hint.remove();
    link.replaceWith(frame);
    frame.focus();
}

const text = document.querySelector("script[data-video-hint]").dataset.videoHint;
for (const link of document.querySelectorAll(".video a[data-provider]")) {
    const hint = document.createElement("small");
    hint.textContent = text.replace("{name}", NAMES[link.dataset.provider]);
    link.after(hint);
    link.addEventListener("click", (event) => {
        // Such as a click that opens a new tab.
        if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
        event.preventDefault();
        play(link, hint);
    });
}
