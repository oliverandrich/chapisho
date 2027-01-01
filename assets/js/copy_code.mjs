// SPDX-License-Identifier: AGPL-3.0-or-later
// Puts a button on each piece of code that copies its text. HTML cannot write to the clipboard.

const { copy, copied } = document.querySelector("script[data-copy]").dataset;
// Copy and check from https://lucide.dev.
const ICONS = {
    copy:
        '<rect width="14" height="14" x="8" y="8" rx="2"/>' +
        '<path d="M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2"/>',
    copied: '<path d="M20 6 9 17l-5-5"/>',
};
const DURATION = 2000;

function addButton(code) {
    // Before the button is in there.
    const text = code.textContent;
    const button = document.createElement("button");
    button.type = "button";
    button.title = copy;
    button.ariaLabel = copy;
    const draw = (name) => {
        button.innerHTML = `<svg viewBox="0 0 24 24" aria-hidden="true">${ICONS[name]}</svg>`;
    };
    draw("copy");
    // Screen readers do not read a name that changes on the focused button.
    const status = document.createElement("span");
    status.role = "status";

    let timer = 0;
    button.addEventListener("click", async () => {
        await navigator.clipboard.writeText(text);
        draw("copied");
        status.textContent = copied;
        clearTimeout(timer);
        timer = setTimeout(() => {
            draw("copy");
            status.textContent = "";
        }, DURATION);
    });

    const box = document.createElement("span");
    box.className = "copy-code";
    box.append(button, status);
    // Inside, since themes style `pre` by its place among the other blocks.
    code.prepend(box);
}

// Browsers offer the clipboard only over HTTPS and on localhost.
if (navigator.clipboard)
    for (const code of document.querySelectorAll("pre > code"))
        // A block for HTML belongs to its author.
        if (!code.closest(".custom-html")) addButton(code);
