// SPDX-License-Identifier: AGPL-3.0-or-later
// Sorts pasted code into the parts of a block for HTML.

const STYLE = /<style\b[^>]*>([\s\S]*?)<\/style\s*>/gi;
const BODY = /<body\b[^>]*>([\s\S]*)<\/body\s*>/i;

/** The HTML without its <style> elements, and what they hold. Of a whole page, the body counts.
 * It changes the text and not a parsed page, so the lines stay as somebody wrote them. */
export function splitCode(text) {
    const styles = [];
    const rest = text.replace(STYLE, (_element, css) => {
        styles.push(css.replace(/^\s*\n/, "").trimEnd());
        return "";
    });
    return { html: (BODY.exec(rest)?.[1] ?? rest).trim(), css: styles.join("\n\n") };
}
