// SPDX-License-Identifier: AGPL-3.0-or-later
// Keeps the scroll position and the history after a form that leads back to its page.
// htmx scrolls to the top after every boosted request and adds an entry to the history.
let answer = null;

document.addEventListener("htmx:before:swap", ({ detail }) => {
    answer = detail;
});

// Follows at once and names the address of the answer, before anything is swapped.
document.addEventListener("htmx:before:history:update", ({ detail: { history } }) => {
    const { ctx, tasks } = answer;
    const { pathname, search } = new URL(history.path, location.href);
    if (ctx.request.method !== "POST" || pathname !== location.pathname) {
        return;
    }

    if (search === location.search) {
        history.type = "replace";
    }
    // A view may ask for a position with HX-Reswap.
    if (!ctx.hx.reswap) {
        for (const { swapSpec } of tasks.filter(({ type }) => type === "main")) {
            swapSpec.show = "none";
        }
    }
});
