// SPDX-License-Identifier: AGPL-3.0-or-later
// Sorts pasted code into the parts of a block for HTML.

// A script that loads a file, or that holds data, stays where it is. The server names it then.
const PARTS =
    /<style\b[^>]*>([\s\S]*?)<\/style\s*>|<script(?:\s+type=["']?(?:module|text\/javascript)["']?)?\s*>([\s\S]*?)<\/script\s*>/gi;
const BODY = /<body\b[^>]*>([\s\S]*)<\/body\s*>/i;

/** The HTML without its <style> and <script> elements, and what they hold. Of a whole page, the
 * body counts. It changes the text and not a parsed page, so the lines stay as somebody wrote them. */
export function splitCode(text) {
    const css = [],
        js = [];
    const rest = text.replace(PARTS, (_element, style, script) => {
        (style === undefined ? js : css).push((style ?? script).replace(/^\s*\n/, "").trimEnd());
        return "";
    });
    return {
        html: (BODY.exec(rest)?.[1] ?? rest).trim(),
        css: css.join("\n\n"),
        js: js.join("\n\n"),
    };
}
