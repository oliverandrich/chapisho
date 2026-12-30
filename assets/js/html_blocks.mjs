// SPDX-License-Identifier: AGPL-3.0-or-later
// Gives the frames of blocks for HTML on a page the height of their content, and follows the links
// to their parts.

import { onHeight, setHeight } from "./frames.mjs";

for (const frame of document.querySelectorAll(".custom-html > iframe[srcdoc]")) {
    onHeight(
        frame,
        (data) => data?.blockHeight,
        (pixels) => setHeight(frame, pixels),
    );
    addEventListener("message", ({ source, data }) => {
        if (source !== frame.contentWindow || !Number.isFinite(data?.partTop)) return;

        scrollTo({ top: scrollY + frame.getBoundingClientRect().top + data.partTop });
    });
    // The frame may have been faster than this script.
    frame.contentWindow.postMessage("height", "*");
}
