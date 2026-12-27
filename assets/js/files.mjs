// SPDX-License-Identifier: AGPL-3.0-or-later
// The image that somebody drags from the computer onto a page.

export function hasFile({ dataTransfer }) {
    const types = dataTransfer?.types ?? [];
    // An image that somebody drags within a page, such as in a gallery, brings its HTML along.
    return types.includes("Files") && !types.includes("text/html");
}

/** The first image of a drop. Another file stands in, so that the server can say what is wrong. */
export function droppedFile({ dataTransfer }) {
    const files = [...dataTransfer.files];
    return files.find(({ type }) => type.startsWith("image/")) ?? files[0];
}
