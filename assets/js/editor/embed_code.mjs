// SPDX-License-Identifier: AGPL-3.0-or-later
// Reads what somebody pastes into the block for links: an address, or the code that a site offers
// for embedding. Of a code, only the address, the height and the title are kept.

import { data } from "./data.mjs";
import { pageUrl } from "./toolbar.mjs";

// Python writes a named group as (?P<name>…), JavaScript as (?<name>…).
const whole = (pattern) => new RegExp(`^(?:${pattern.replaceAll("(?P<", "(?<")})$`);

const VIDEOS = data.videos.map((video) => ({ ...video, pattern: whole(video.pattern) }));
/** The provider of the video at `url`, if the address alone tells it. */
export const provider = (url) => VIDEOS.find(({ pattern }) => pattern.test(url));

const FRAMES = data.frames.map(whole);
/** Whether the address alone tells that a block shows more of `url` than a link. */
export const isEmbeddable = (url) => Boolean(provider(url)) || FRAMES.some((each) => each.test(url));

// The frames of videos and posts, each with the address that the server knows. For Vimeo it adds
// the parameter against tracking, and the video gets its shape instead of the height in the code.
const PLAYERS = [
    [/^https:\/\/www\.youtube-nocookie\.com\//, "https://www.youtube.com/"],
    [/^https:\/\/player\.vimeo\.com\/video\//, "https://vimeo.com/"],
];
// Any site may run PeerTube or Mastodon, so the server looks at the page.
const SERVERS = [
    [/^(https:\/\/[^/]+\/videos)\/embed\//, "$1/watch/"],
    [/^(https:\/\/[^/]+\/@[^/]+\/\d+)\/embed\b.*$/, "$1"],
];
const frame = (url, height = 0, title = "") => ({ url, platform: "frame", height, title });

const replaced = (address, pairs) =>
    pairs.reduce((url, [pattern, page]) => url.replace(pattern, page), address);

/** The address of the post that a script would put in place of the quote. */
function quoted(quote) {
    const { instgrmPermalink, embedUrl } = quote.dataset;
    const links = [...quote.querySelectorAll("a[href]")];
    // The words of a post may hold links too. The one to the post stands behind them, but Reddit
    // begins with it.
    const link = links.at(quote.classList.contains("reddit-embed-bq") ? 0 : -1);
    return instgrmPermalink || embedUrl || quote.getAttribute("cite") || link?.href;
}

function readFrame(element) {
    // Some codes leave out the protocol.
    const source = (element.getAttribute("src") ?? "").trim().replace(/^\/\//, "https://");
    // The server admits neither blanks nor umlauts in the address of a frame.
    const address = URL.canParse(source) ? new URL(source).href : "";
    if (!address.startsWith("https://")) return null;

    // A playlist is no video, so it stays a frame.
    const video = replaced(address, PLAYERS);
    if (isEmbeddable(video)) return { url: video };

    const page = replaced(address, SERVERS);
    if (page !== address) return { url: page };

    // Others are relative to a box around the frame, whose shape gets lost.
    const [, height] =
        /^\s*(\d+)(?:px)?\s*$/.exec(element.getAttribute("height") ?? "") ??
        /(?:^|[;\s])height:\s*(\d+)(?:\.\d+)?px/.exec(element.dataset.style ?? "") ??
        [];
    return frame(address, Number(height ?? 0), element.title.trim());
}

/** The fields of an embed for a link or a code, or null if it names no address. */
export function readEmbed(text) {
    if (!text.includes("<")) {
        const url = pageUrl(text);
        return url ? { url } : null;
    }

    // No script runs in this document, and nothing loads. Safari applies the policy of the page to
    // it, which refuses styles.
    const inert = text.replace(/\sstyle\s*=/gi, " data-style=");
    const page = new DOMParser().parseFromString(inert, "text/html");
    const quote = page.querySelector("blockquote");
    if (quote) {
        const url = pageUrl(quoted(quote));
        return url ? { url: replaced(url, SERVERS) } : null;
    }

    const element = page.querySelector("iframe");
    return element ? readFrame(element) : null;
}
