// SPDX-License-Identifier: AGPL-3.0-or-later
// Loads the page anew if an answer lacks the part that hx-select takes from it.
// htmx would put nothing in its place. An expired session leads to the login page, for example.
document.addEventListener("htmx:before:swap", (event) => {
    const { ctx, tasks } = event.detail;
    const isMissing = ({ type, fragment }) => type === "main" && !fragment.hasChildNodes();
    if (ctx.select && tasks.some(isMissing)) {
        event.preventDefault();
        location.reload();
    }
});
