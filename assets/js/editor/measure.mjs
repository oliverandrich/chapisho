// SPDX-License-Identifier: AGPL-3.0-or-later
// Measures a frame, so the blog can keep its place free before it loads.

import { onHeight, reportedHeight, SANDBOX } from "../frames.mjs";

// The width of the text on the blog, and on a phone.
const WIDTHS = { height: 720, narrowHeight: 342 };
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

/** The heights that the frame at `url` reports, by the field of the block. A silent one has none.
 * In Firefox, a frame of this page follows no `<meta http-equiv="refresh">`, as Datawrapper sends
 * it. The height from the code stays then, and the blog corrects it once the frame has loaded. */
export async function measureFrame(url) {
    const found = await Promise.all(
        Object.entries(WIDTHS).map(async ([field, width]) => [field, await measure(url, width)]),
    );
    return Object.fromEntries(found.filter(([, height]) => height));
}
