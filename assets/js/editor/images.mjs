// SPDX-License-Identifier: AGPL-3.0-or-later
// The images behind the numbers in the text. The text holds no address.
import { csrfToken, data } from "./data.mjs";
import { gettext } from "./dom.mjs";

const known = new Map(
    Object.entries(data.images).map(([number, image]) => [Number(number), image]),
);
const pending = new Map();

export const imageData = (number) => known.get(number);

// The descriptions that the server does not have yet, by the number of the image.
const unsaved = new Map();
let onDescribed = () => {};

/** Note the address, the size and the description of an image. One that is not saved yet is newer. */
export const learn = (number, details) =>
    known.set(number, { ...details, alt: unsaved.get(number) ?? details.alt });

/** Let `callback` run after every new description. */
export function whenDescribed(callback) {
    onDescribed = callback;
}

/** Change the description of an image. It belongs to the image, so every use shows it. */
export function describe(number, text) {
    known.set(number, { ...known.get(number), alt: text });
    unsaved.set(number, text);
    onDescribed();
}

export const unsavedDescriptions = () => Object.fromEntries(unsaved);

/** The server has these descriptions now. Somebody may have written on meanwhile. */
export function descriptionsSaved(saved) {
    for (const [number, text] of Object.entries(saved))
        if (unsaved.get(Number(number)) === text) unsaved.delete(Number(number));
}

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

function send(file) {
    const failure = gettext("The upload failed. Please try again.");
    return post(data.urls.images, "file", file, failure).then(({ image }) => image);
}

/** Let the server fetch the preview image of a video. Returns its number and the title. */
export const loadVideo = (url) =>
    post(
        data.urls.videos,
        "url",
        url,
        gettext("The server does not answer. Please try again in a moment."),
    );

/** Let the server read a page. Returns its title, description, site and image, which is 0 without one. */
export async function loadBookmark(url) {
    const failure = gettext("The server does not answer. Please try again in a moment.");
    const { isOk, answer } = await ask(data.urls.bookmarks, "url", url, failure);
    if (!isOk || !("title" in answer)) throw new Error(answer.message ?? failure);

    const { title, description, site, image, ...details } = answer;
    if (image) learn(image, details);
    return { title, description, site, image };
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

/** Send a value and return the stored image. The message of an error is for people. */
async function post(address, name, value, failure) {
    const { isOk, answer } = await ask(address, name, value, failure);
    if (!isOk || !answer.image) throw new Error(answer.message ?? failure);

    const { image, title, ...details } = answer;
    learn(image, details);
    return { image, title };
}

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
