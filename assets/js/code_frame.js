// SPDX-License-Identifier: AGPL-3.0-or-later
// Shows the code of a block for HTML in the editor. The page has no origin, see code_frame() in
// writing.py, so it reaches the editor through the port of its first message alone.
const place = document.querySelector("#code");

function show({ data }) {
    place.innerHTML = data.html;
    const style = document.createElement("style");
    style.textContent = data.css;
    place.prepend(style);
}

addEventListener(
    "message",
    ({ ports: [port] }) => {
        port.onmessage = show;
        new ResizeObserver(() => port.postMessage(place.offsetHeight)).observe(place);
    },
    { once: true },
);

// A link would replace the preview.
document.addEventListener("click", (event) => {
    if (event.target.closest("a")) event.preventDefault();
});
