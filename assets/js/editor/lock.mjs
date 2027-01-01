// SPDX-License-Identifier: AGPL-3.0-or-later
// Holds the entry for this window, so that no other one edits it meanwhile. See locks.py.
import { csrfToken, data } from "./data.mjs";

const PAUSE = 30_000;
// Nobody waits longer for the editor. The next request follows, and the server checks each save.
const PATIENCE = 5_000;
// Where a page leaves its name for the next one in the same tab. It is there only between two
// pages, since a browser copies the storage into a duplicated tab.
const KEY = "chapisho-window";

/** Returns the status, 0 without an answer, and the message of a refusal. */
async function ask(fields, options) {
    try {
        const response = await fetch(data.urls.lock, {
            method: "POST",
            body: new URLSearchParams({ window: data.window, revision: data.revision, ...fields }),
            headers: { "X-CSRFToken": csrfToken() },
            redirect: "manual",
            ...options,
        });
        const isRefused = response.status === 409 || response.status === 423;
        return { status: response.status, ...(isRefused ? await response.json() : {}) };
    } catch {
        return { status: 0 };
    }
}

function leave() {
    sessionStorage.setItem(KEY, data.window);
    ask({ leaves: "1" }, { keepalive: true });
}

/** Take the entry before anybody writes. Does not return if another page replaces this one. */
export async function hold() {
    const former = data.former || (sessionStorage.getItem(KEY) ?? "");
    sessionStorage.removeItem(KEY);
    // Before the request, since somebody may leave while it is on its way.
    addEventListener("pagehide", leave);
    const { status } = await ask({ former }, { signal: AbortSignal.timeout(PATIENCE) });
    if (status !== 409 && status !== 423) return;

    // This window holds nothing, and the next page may need the name of the former one.
    removeEventListener("pagehide", leave);
    if (status === 423) {
        location.replace(data.urls.locked);
    } else {
        // The text of this page is an older one, such as after a save that was still on its way.
        sessionStorage.setItem(KEY, former);
        location.reload();
    }
    await new Promise(() => {});
}

/**
 * Keep the entry until the page closes, or until `saving` has stopped, see save.mjs. It stops with
 * the message once another window has the entry.
 */
export function keep(saving) {
    const timer = setInterval(async () => {
        // This window shows an older text, so it must not take the entry back.
        if (saving.isStopped()) return clearInterval(timer);

        const { status, message } = await ask({ revision: saving.revision() });
        if (status !== 409 && status !== 423) return;

        saving.stop(message, status === 423);
    }, PAUSE);

    // The Back button may show the page as it was left, and by now it may be an older text.
    addEventListener("pageshow", (event) => {
        if (event.persisted) location.reload();
    });
}
