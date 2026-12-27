// SPDX-License-Identifier: AGPL-3.0-or-later
// For forms that send themselves on a change, without a button.

/**
 * Returns a function that sends a form of the `place`, an element that matches `selector`.
 * Until the answer is there, the place sends nothing more and takes no clicks. Two requests at
 * once could be stored in the wrong order. Keys arrive as clicks too.
 * The listeners sit on the document, since htmx swaps the page without loading it again.
 */
export function sendingOnce(selector) {
    document.addEventListener("click", (event) => {
        if (event.target.closest?.(selector)?.ariaBusy === "true") event.preventDefault();
    });

    // After a lost connection the place stays. Otherwise the answer replaces it.
    document.addEventListener("htmx:finally:request", ({ detail }) => {
        detail.ctx.sourceElement?.closest?.(selector)?.removeAttribute("aria-busy");
    });

    return (place, form = place) => {
        if (place.ariaBusy === "true") return;

        place.setAttribute("aria-busy", "true");
        form.requestSubmit();
    };
}

/**
 * Calls `send` for a change that somebody made before the module was there, on a slow connection.
 * Until the page is loaded, htmx may not have started, and the browser would replace the page.
 */
export function whenLoaded(send) {
    if (document.readyState === "complete") send();
    else window.addEventListener("load", send);
}
