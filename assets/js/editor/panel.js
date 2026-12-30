// SPDX-License-Identifier: AGPL-3.0-or-later
// Opens the panel with the details again after a form or a reload, until somebody closes it.
// The browser forgets an open popover with its page. This is no module, so it runs before the
// browser shows the page, and nothing moves.
{
    const details = document.querySelector("#details");
    // The address of the form names the post, also on the page with a refused form.
    const key = `details:${details.querySelector("form").getAttribute("action")}`;
    // Above a narrow page, the panel would cover the message about the result.
    const isBeside = matchMedia("(min-width: 72rem)").matches;

    if (details.hasAttribute("data-refused") || (isBeside && sessionStorage.getItem(key))) {
        details.toggleAttribute("data-still", true);
        details.showPopover();
        requestAnimationFrame(() =>
            requestAnimationFrame(() => details.removeAttribute("data-still")),
        );
    }
    details.addEventListener("toggle", ({ newState }) => {
        if (newState === "open") sessionStorage.setItem(key, "open");
        else sessionStorage.removeItem(key);
    });
}
