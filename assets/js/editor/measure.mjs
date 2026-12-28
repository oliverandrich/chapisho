// SPDX-License-Identifier: AGPL-3.0-or-later
// Measures a frame, so the blog can keep its place free before it loads.

import { onHeight, reportedHeight, SANDBOX } from "../frames.mjs";

// The width of the text on the blog, of a wide block, and on a phone. The full width depends on the
// window of the reader, so its height is an estimate.
const WIDTHS = { regular: 720, wide: 1020, full: 1280 };
const NARROW = 342;
// A frame reports its height again while its images load. One that is silent has none to report.
const QUIET = 2500;
const LONGEST = 8000;

function measure(url, width) {
    return new Promise((resolve) => {
        const frame = document.createElement("iframe");
        // Browsers pause a frame outside of the window, so it lies unseen inside. It is low, since
        // some pages report at least the height of their frame.
        frame.className = "pointer-events-none fixed top-0 left-0 -z-10 opacity-0";
        frame.width = width;
        frame.height = 100;
        frame.sandbox = SANDBOX;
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
        onHeight(frame, reportedHeight, apply, listening.signal);
        frame.addEventListener("load", wait);
        frame.src = url;
        document.body.append(frame);
    });
}

/** The heights that the frame at `url` reports in a block of this size. They are 0 for a silent one.
 * On a page with an editable area, Firefox lets no frame follow a `<meta http-equiv="refresh">`.
 * Datawrapper sends one for an address without the number of the version, which its code has. */
export async function measureFrame(url, size) {
    const [height, narrowHeight] = await Promise.all([
        measure(url, WIDTHS[size]),
        measure(url, NARROW),
    ]);
    return { height, narrowHeight };
}
