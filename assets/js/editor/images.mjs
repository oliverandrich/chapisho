// SPDX-License-Identifier: AGPL-3.0-or-later
// The images behind the numbers in the text. The text holds no address.
import { csrfToken, data } from "./data.mjs";
import { gettext } from "./dom.mjs";

const known = new Map(
    Object.entries(data.images).map(([number, image]) => [Number(number), image]),
);
const pending = new Map();

export const imageData = (number) => known.get(number);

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

                known.set(number, response.ok ? await response.json() : { missing: true });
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

/** Send a file and return the number of the stored image. The message of an error is for people. */
async function send(file) {
    const body = new FormData();
    body.append("file", file);
    const failure = gettext("The upload failed. Please try again.");

    let response;
    try {
        response = await fetch(data.urls.images, {
            method: "POST",
            body,
            headers: { "X-CSRFToken": csrfToken() },
        });
    } catch {
        throw new Error(failure);
    }

    const isJson = response.headers.get("Content-Type")?.startsWith("application/json");
    const answer = isJson ? await response.json() : {};
    if (!response.ok || !answer.image) throw new Error(answer.message ?? failure);

    const { image, ...details } = answer;
    known.set(image, details);
    return image;
}
