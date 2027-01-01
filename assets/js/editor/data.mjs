// SPDX-License-Identifier: AGPL-3.0-or-later
// What the page brings along: the saved state, the images, the addresses and the texts.
export const data = {};

/**
 * Read the data of the present page. description.mjs calls it for each field. htmx may have replaced
 * the page before this module ran, and the browser never runs a module again that failed.
 */
export function readData() {
    const element = document.querySelector("#editor-data");
    if (element) Object.assign(data, JSON.parse(element.textContent));
}

readData();

/** The token of the cookie, which a new sign-in in another tab changes, or that of the page. */
export function csrfToken() {
    return (
        document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/)?.[1] ??
        document.querySelector('meta[name="csrf-token"]').content
    );
}

/** Ask the studio. Throws an error with the `status` of a refusal, also if the session has ended. */
export async function request(url, options) {
    const response = await fetch(url, options);
    // Without a session, the answer is the page to sign in.
    if (response.ok && !response.redirected) return response;

    throw Object.assign(new Error(String(response.status)), { status: response.status });
}
