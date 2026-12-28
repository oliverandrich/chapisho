// SPDX-License-Identifier: AGPL-3.0-or-later
// Plays the videos of a blog in place. Until a click, each one is a link to its provider,
// so the provider learns nothing about the readers of the page.

const NAMES = { youtube: "YouTube", vimeo: "Vimeo", tiktok: "TikTok" };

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
    // Anybody may run a server for PeerTube. It must not send the reader to another page.
    if (link.dataset.host)
        frame.sandbox = "allow-same-origin allow-scripts allow-popups allow-forms";
    frame.src = PLAYERS[link.dataset.provider](link.dataset, new URL(link.href));

    link.querySelector("picture, img")?.remove();
    link.before(frame);
    link.closest(".video").classList.add("playing");
    // It stands where somebody just clicked, so the page need not scroll there.
    frame.focus({ preventScroll: true });
}

const { videoHint, videoPlaying } = document.querySelector("script[data-video-hint]").dataset;
for (const link of document.querySelectorAll(".video a[data-provider]")) {
    const name = link.dataset.host ?? NAMES[link.dataset.provider];
    const hint = document.createElement("small");
    hint.textContent = videoHint.replace("{name}", name);
    link.after(hint);

    const start = (event) => {
        // Such as a click that opens a new tab.
        if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;

        event.preventDefault();
        link.removeEventListener("click", start);
        play(link);
        hint.textContent = videoPlaying.replace("{name}", name);
    };
    link.addEventListener("click", start);
}
