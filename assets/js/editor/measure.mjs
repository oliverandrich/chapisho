// SPDX-License-Identifier: AGPL-3.0-or-later
// Measures a frame, so the blog can keep its place free before it loads.

import { MAX_HEIGHT, onHeight, reportedHeight, SANDBOX } from "../frames.mjs";

// The width of the text on the blog, of a wide block, and on a phone. The full width depends on the
// window of the reader, so its height is an estimate.
const WIDTHS = { regular: 720, wide: 1020, full: 1280 };
const NARROW = 342;
// A frame reports its height again while its images load. One that is silent has none to report.
const QUIET = 2500;
const LONGEST = 8000;

/** The height of the page at `url` in a frame of this width. `follow` gets the frame before it
 * loads, a function for each height that it hears of, and a signal for the end. */
function measure(url, width, sandbox, follow) {
    return new Promise((resolve) => {
        const frame = document.createElement("iframe");
        // Browsers pause a frame outside of the window, so it lies unseen inside. It is low, since
        // some pages report at least the height of their frame.
        frame.className = "pointer-events-none fixed top-0 left-0 -z-10 opacity-0";
        frame.width = width;
        frame.height = 100;
        frame.sandbox = sandbox;
        frame.tabIndex = -1;
        frame.ariaHidden = "true";

        let height = 0,
            timer = 0;
        const listening = new AbortController();
        const finish = () => {
            listening.abort();
            clearTimeout(timer);
            clearTimeout(limit);
            frame.remove();
            resolve(height);
        };
        const wait = () => {
            clearTimeout(timer);
            timer = setTimeout(finish, QUIET);
        };
        const limit = setTimeout(finish, LONGEST);
        const apply = (pixels) => {
            height = pixels;
            wait();
        };
        follow(frame, apply, listening.signal);
        frame.addEventListener("load", wait);
        frame.src = url;
        document.body.append(frame);
    });
}

const measureBoth = async (url, size, sandbox, follow) => {
    const [height, narrowHeight] = await Promise.all(
        [WIDTHS[size], NARROW].map((width) => measure(url, width, sandbox, follow)),
    );
    return { height, narrowHeight };
};

/** The heights that the frame at `url` reports in a block of this size. They are 0 for a silent one.
 * On a page with an editable area, Firefox lets no frame follow a `<meta http-equiv="refresh">`.
 * Datawrapper sends one for an address without the number of the version, which its code has. */
export const measureFrame = (url, size) =>
    measureBoth(url, size, SANDBOX, (frame, apply, signal) =>
        onHeight(frame, reportedHeight, apply, signal),
    );

// The answer of code_frame() has the same policy, also for somebody who opens it alone.
export const CODE_SANDBOX = "allow-scripts allow-forms";

/** Talk to the page of code_frame() each time `frame` has loaded. `onLoad` gets the port for the
 * code. A channel ends with its frame, unlike a listener of the window. */
export function connect(frame, onLoad, { onHeight: apply, onError }) {
    frame.addEventListener("load", () => {
        const { port1, port2 } = new MessageChannel();
        port1.onmessage = ({ data: { height, error } }) => {
            if (height >= 0) apply(Math.min(Math.ceil(height), MAX_HEIGHT));
            if (error) onError?.(error);
        };
        frame.contentWindow.postMessage("", "*", [port2]);
        onLoad(port1);
    });
}

/** The heights of the code of a block for HTML in a block of this size. `code` is the message for
 * code_frame.js. */
export const measureCode = (url, size, code) =>
    measureBoth(url, size, CODE_SANDBOX, (frame, apply) =>
        connect(frame, (port) => port.postMessage(code), { onHeight: apply }),
    );
