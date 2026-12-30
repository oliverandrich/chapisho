// SPDX-License-Identifier: AGPL-3.0-or-later
// Shows the code of a block for HTML in the editor. The page has no origin, see code_frame() in
// writing.py, so it reaches the editor through the port of its first message alone.

// The braces keep the names from the scripts of the block.
{
    const place = document.querySelector(".custom-html");

    const show = ({ data }) => {
        place.innerHTML = data.html;
        if (!data.isRunning) return;

        // A browser runs no script that came as a text, but a new element with the same code.
        for (const script of place.querySelectorAll("script")) {
            const copy = document.createElement("script");
            for (const { name, value } of script.attributes) copy.setAttribute(name, value);
            if (/^(|module|(text|application)\/(x-)?(java|ecma)script)$/i.test(script.type)) {
                // Without an origin, Safari hides the errors of a script inside the page.
                copy.src = URL.createObjectURL(new Blob([script.textContent], { type: "text/javascript" }));
                // As on the blog, one runs after the other.
                copy.async = false;
            } else {
                copy.textContent = script.textContent;
            }
            script.replaceWith(copy);
        }
    };

    addEventListener(
        "message",
        ({ ports: [port] }) => {
            port.onmessage = show;
            new ResizeObserver(() =>
                port.postMessage({ height: document.body.getBoundingClientRect().height }),
            ).observe(document.body);
            const tell = (error) => port.postMessage({ error: String(error) });
            addEventListener("error", ({ message }) => tell(message));
            addEventListener("unhandledrejection", ({ reason }) => tell(reason));
        },
        { once: true },
    );

    // A link would replace the preview.
    document.addEventListener("click", (event) => {
        if (event.target.closest("a")) event.preventDefault();
    });
}
