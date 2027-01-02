// SPDX-License-Identifier: AGPL-3.0-or-later
// The images behind the numbers in the text. The text holds no address.
import { csrfToken, data } from "./data.mjs";
import { gettext } from "./dom.mjs";

const known = new Map(
    Object.entries(data.images).map(([number, image]) => [Number(number), image]),
);
const pending = new Map();

export const imageData = (number) => known.get(number);

/** The numbers of the known images whose address is in the text. */
export const imagesIn = (text) =>
    [...known].filter(([, { src }]) => src && text.includes(src)).map(([number]) => number);

/** Note the address, the size and the description of an image. */
export const learn = (number, details) => known.set(number, details);

/** Note images that the server no longer has. */
export function forget(numbers) {
    for (const number of numbers) known.set(number, { missing: true });
}

/** Look up an image the page does not know, such as one copied from another post. */
export function lookUp(number) {
    if (!pending.has(number)) {
        pending.set(
            number,
            (async () => {
                const response = await fetch(`${data.urls.images}${number}/`);
                if (!response.ok && response.status !== 404)
                    throw new Error(String(response.status));

                learn(number, response.ok ? await response.json() : { missing: true });
            })().catch(() => pending.delete(number)),
        );
    }
    return pending.get(number);
}

const AT_ONCE = 2;
let underWay = 0;
const waiting = [];

/** Send a file once fewer than AT_ONCE others travel, so a gallery leaves room for other requests. */
export async function sendImage(file) {
    if (underWay >= AT_ONCE) await new Promise((resolve) => waiting.push(resolve));
    else underWay += 1;

    try {
        return await send(file);
    } finally {
        // The next file takes over the place.
        if (waiting.length) waiting.shift()();
        else underWay -= 1;
    }
}

async function send(file) {
    const failure = gettext("The upload failed. Please try again.");
    const { isOk, answer } = await ask(data.urls.images, "file", file, failure);
    if (!isOk || !answer.image) throw new Error(answer.message ?? failure);

    const { image, ...details } = answer;
    learn(image, details);
    return image;
}

/** Let the server read a page. Returns its title, description, site and image, which is 0 without one. */
export const loadBookmark = (url) => load(data.urls.bookmarks, url);

/** Let the server read the page at a link. Returns the `type` of the block for it, and what that shows. */
export const loadEmbed = (url) => load(data.urls.embeds, url);

async function load(address, url) {
    const failure = gettext("The server does not answer. Please try again in a moment.");
    const { isOk, answer } = await ask(address, "url", url, failure);
    if (!isOk || !("image" in answer || "pictures" in answer))
        throw new Error(answer.message ?? failure);

    // A post of somebody else has several.
    const { image, src, width, height, alt, pictures = {}, ...details } = answer;
    if (image) learn(image, { src, width, height, alt });
    for (const [number, picture] of Object.entries(pictures)) learn(Number(number), picture);
    return { image, ...details };
}

/** Let the server draw a diagram. Returns the SVG, or the reason why there is none.
 * `isLost` tells that no answer came, so another attempt may help. */
export async function drawDiagram(code) {
    const failure = gettext("The server does not answer. Please try again in a moment.");
    try {
        const { isOk, answer } = await ask(data.urls.diagrams, "code", code, failure);
        if (isOk && "svg" in answer) return answer;
    } catch {
        // The same message as for an answer that is none.
    }
    return { svg: "", error: failure, isLost: true };
}

/** Let the server clean the code of a block for HTML. Returns it as the blog shows it, with the
 * `problems` that somebody should know. `isLost` tells that no answer came. */
export async function checkCode(code) {
    const failure = gettext("The server does not answer. Please try again in a moment.");
    try {
        const { isOk, answer } = await ask(data.urls.code, "code", JSON.stringify({ html: code }), failure);
        if (isOk && "html" in answer) return answer;
        if (answer.message) return { problems: [answer.message] };
    } catch {
        // The same message as for an answer that is none.
    }
    return { problems: [failure], isLost: true };
}

/** Let the server turn Markdown into blocks, as the editor stores them. */
export async function readMarkdown(text) {
    const failure = gettext("The server does not answer. Please try again in a moment.");
    const { isOk, answer } = await ask(data.urls.markdown, "text", text, failure);
    if (!isOk || !answer.blocks) throw new Error(answer.message ?? failure);
    return answer.blocks;
}

/** Send a value. The message of an error is for people. */
async function ask(address, name, value, failure) {
    const body = new FormData();
    body.append(name, value);

    let response;
    try {
        response = await fetch(address, {
            method: "POST",
            body,
            headers: { "X-CSRFToken": csrfToken() },
        });
    } catch {
        throw new Error(failure);
    }

    const isJson = response.headers.get("Content-Type")?.startsWith("application/json");
    return { isOk: response.ok, answer: isJson ? await response.json() : {} };
}
