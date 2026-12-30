// SPDX-License-Identifier: AGPL-3.0-or-later
// Runs in the frame of a block for HTML and tells the page how high the block is.

// The braces keep the names from the scripts of the block.
{
    // A script may replace everything inside of it.
    const { body } = document;
    const tell = () =>
        parent.postMessage({ blockHeight: body.getBoundingClientRect().height }, "*");

    new ResizeObserver(tell).observe(body);
    // The page may have missed the first message.
    addEventListener("message", ({ source }) => {
        if (source === parent) tell();
    });

    // The address of the page is the base of all links, but it has no part of this name.
    addEventListener("click", (event) => {
        const link = event.target.closest?.('a[href^="#"]');
        const part = link && document.getElementById(decodeURIComponent(link.hash.slice(1)));
        if (!part || event.defaultPrevented) return;

        event.preventDefault();
        part.scrollIntoView();
        // Safari scrolls the frame alone, and the rest is up to the page.
        parent.postMessage({ partTop: part.getBoundingClientRect().top }, "*");
    });
}
