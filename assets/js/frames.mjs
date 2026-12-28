// SPDX-License-Identifier: AGPL-3.0-or-later
// What the blog and the editor know about frames of other sites.

// Any site or server may be behind a frame. It must not send the reader to another page.
export const SANDBOX = "allow-same-origin allow-scripts allow-popups allow-popups-to-escape-sandbox";
// In pixels. A long post with several images needs less.
export const MAX_HEIGHT = 5000;

/** The frame of another site, for the blog and for the block in the editor. */
export function siteFrame(url, title) {
    const frame = document.createElement("iframe");
    frame.title = title;
    frame.allow = "encrypted-media; fullscreen; picture-in-picture";
    frame.allowFullscreen = true;
    frame.referrerPolicy = "strict-origin-when-cross-origin";
    frame.sandbox = `${SANDBOX} allow-forms`;
    frame.loading = "lazy";
    frame.src = url;
    return frame;
}

/** The height that a frame reports in one of the usual forms, some of them in a string. */
export function reportedHeight(message) {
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

/** Call `apply` with each height in pixels that `read` finds in a message of the frame, until
 * `signal` ends it. */
export function onHeight(frame, read, apply, signal) {
    const listen = ({ source, data }) => {
        if (source !== frame.contentWindow) return;

        const pixels = Math.ceil(read(data));
        if (pixels > 0) apply(Math.min(pixels, MAX_HEIGHT));
    };
    addEventListener("message", listen, { signal });
}

/** Give a frame `pixels` for its content. A border of the theme is part of the height. */
export function setHeight(frame, pixels) {
    frame.style.height = `${pixels + frame.offsetHeight - frame.clientHeight}px`;
}
