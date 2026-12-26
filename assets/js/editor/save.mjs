// SPDX-License-Identifier: AGPL-3.0-or-later
// Saves the working copy while somebody writes.
import { coverOf } from "./cover.mjs";
import { csrfToken, data } from "./data.mjs";
import { gettext } from "./dom.mjs";
import { descriptionsSaved, unsavedDescriptions } from "./images.mjs";

const PAUSE = 1000;
const RETRY = 5000;
// No answer, or one of a proxy that got none. The server may have saved the state.
const LOST = new Set([0, 502, 503, 504]);
// A browser refuses a larger body for a request that may outlive its page.
const KEEPALIVE_BYTES = 60_000;

/** Why a state is not saved yet. Each of these may pass, so another attempt follows. */
function reason(status) {
    if (status === 401) {
        return gettext("You are signed out. Sign in again in another tab, then go on here.");
    }
    if (status === 403 || status === 404) return gettext("You may no longer change this text.");
    return gettext("Not saved yet. The next attempt follows in a moment.");
}

/** Why the server would not take a form now, or "". A login page would replace what it holds. */
export async function formProblem() {
    try {
        const response = await fetch(data.urls.edit, { method: "HEAD", redirect: "manual" });
        return response.type === "opaqueredirect" ? reason(401) : "";
    } catch {
        return gettext("The server does not answer. Please try again in a moment.");
    }
}

/**
 * Save what read() returns, a second after a change at the latest.
 *
 * show() receives the state for the page's header, problem() a message or "".
 * suggest() receives the address that the saved title gives.
 * missing() receives the numbers of added images that the server no longer has.
 * One request runs at a time. A state that got no answer goes out again unchanged,
 * so the server recognizes it if only the answer was lost.
 * New descriptions of images travel along, once each.
 * isBusy() tells whether something unfinished, such as an upload, would be lost with the page.
 */
export function startSaving({ read, show, problem, suggest, missing, isBusy }) {
    let revision = data.revision;
    const current = () => JSON.stringify({ ...read(), descriptions: unsavedDescriptions() });
    // The fields may hold more by now: people type before the scripts arrive.
    let saved = JSON.stringify({
        ...read(),
        title: data.title,
        excerpt: data.excerpt,
        cover: data.cover && coverOf(data.cover),
        descriptions: {},
    });
    let unanswered = null;
    let timer = null;
    let running = false;
    let request = Promise.resolve();
    let stopped = false;
    let isLeaving = false;

    const isDirty = () => unanswered !== null || current() !== saved;

    function plan(delay) {
        if (stopped || running || timer !== null) return;
        timer = setTimeout(() => send(), delay);
    }

    async function answerOf(state, keepalive) {
        const body = JSON.stringify({ ...JSON.parse(state), revision, shown: data.shown });
        const headers = { "Content-Type": "application/json", "X-CSRFToken": csrfToken() };
        const fits = new Blob([body]).size < KEEPALIVE_BYTES;
        // The login page would answer a followed redirect.
        const response = await fetch(data.urls.save, {
            method: "POST",
            body,
            headers,
            redirect: "manual",
            keepalive: keepalive && fits,
        });
        if (response.type === "opaqueredirect") return { status: 401 };

        const isJson = response.headers.get("Content-Type")?.startsWith("application/json");
        return { status: response.status, ...(isJson ? await response.json() : {}) };
    }

    function send(options) {
        if (!running) request = attempt(options);
        return request;
    }

    async function attempt({ keepalive = false } = {}) {
        clearTimeout(timer);
        timer = null;
        if (stopped) return;

        const state = unanswered ?? current();
        if (state === saved) {
            problem("");
            return void show(gettext("Saved"));
        }

        running = true;
        unanswered = state;
        show(gettext("Saving …"));
        const answer = await answerOf(state, keepalive).catch(() => ({ status: 0 }));
        running = false;

        if (answer.status === 200) {
            revision = answer.revision;
            const { descriptions, ...rest } = JSON.parse(state);
            descriptionsSaved(descriptions);
            saved = JSON.stringify({ ...rest, descriptions: {} });
            unanswered = null;
            problem("");
            suggest(answer.slug);
            if (answer.missing) missing(answer.missing);
            if (isDirty()) plan(PAUSE);
            else show(gettext("Saved"));
        } else if (answer.status === 409) {
            stopped = true;
            show("");
            problem(answer.message, true);
        } else if (answer.status === 400 && answer.message) {
            // The next change may repair it, a repetition would not.
            unanswered = null;
            show("");
            problem(answer.message);
            if (current() !== state) plan(PAUSE);
        } else {
            // The server refused the state for sure, so the next attempt may send a newer one.
            if (!LOST.has(answer.status)) unanswered = null;
            show("");
            problem(reason(answer.status));
            plan(RETRY);
        }
    }

    document.addEventListener("visibilitychange", () => {
        if (document.visibilityState === "hidden") send({ keepalive: true });
    });
    addEventListener("beforeunload", (event) => {
        // Only once: the page stays if the request fails or is stopped.
        if (!isLeaving && (isDirty() || isBusy())) event.preventDefault();
        isLeaving = false;
    });
    // While capturing, because the fields inside a block keep their keys to themselves.
    document.addEventListener(
        "keydown",
        (event) => {
            if (event.key.toLowerCase() !== "s" || !(event.metaKey || event.ctrlKey)) return;

            event.preventDefault();
            send();
        },
        true,
    );

    /** Save everything, and return the revision it got, or null if something is not saved. */
    async function flush() {
        // Somebody may write on during a request.
        for (let attempt = 0; attempt < 5; attempt += 1) {
            await request;
            if (stopped) return null;
            if (!isDirty()) return revision;

            await send();
        }
        return null;
    }

    /** The page is left next to delete the text, so the browser asks nothing. */
    function leave() {
        isLeaving = true;
    }

    // The part of the page that the server drew may have changed before this script arrived.
    if (isDirty()) plan(PAUSE);

    return { changed: () => plan(PAUSE), flush, leave };
}
