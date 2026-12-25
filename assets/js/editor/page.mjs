// SPDX-License-Identifier: AGPL-3.0-or-later
// Starts the editor on its page.
import { hasUploads } from "./blocks.mjs";
import { csrfToken, data } from "./data.mjs";
import { gettext } from "./dom.mjs";
import { mountEditor } from "./editor.mjs";
import { forget } from "./images.mjs";
import { formProblem, startSaving } from "./save.mjs";
import { mountTags } from "./tags.mjs";

const title = document.querySelector("[data-editor] .title");
const problem = document.querySelector("#save-problem");
const UPLOADING = gettext("An image is still uploading. Please try again in a moment.");
const newer = document.querySelector("#newer-version");
const details = document.querySelector("#details");
const form = document.querySelector("#details-form");

// An empty address follows the title. The field shows what comes of it.
const address = form.elements.slug;
let suggestion = data.slug;
let isFollowing = address.value === "";
const showAddress = () => {
    // Nothing changes under the fingers of somebody who types there.
    if (isFollowing && document.activeElement !== address) address.value = suggestion;
};
address.addEventListener("input", () => {
    isFollowing = address.value === "";
});
address.addEventListener("focusout", () => {
    if (isFollowing) address.value = suggestion;
});
showAddress();

// Notes and photos have no excerpt.
const excerpt = form.elements.excerpt;
const showExcerpt = (automatic) => {
    if (excerpt) excerpt.placeholder = automatic;
};
showExcerpt(data.excerpt);
const countExcerpt = () => {
    const length = excerpt.value.length;
    document.querySelector("#excerpt-count").textContent = length
        ? `${length} / ${excerpt.maxLength}`
        : "";
};
if (excerpt) {
    excerpt.addEventListener("input", countExcerpt);
    countExcerpt();
}

if (form.elements.tags) mountTags(form.elements.tags, data.tags);

// Lexical reports the first state as a change, before anything can save it.
let saving;
const editor = mountEditor(document.querySelector("#text"), {
    state: data.content,
    kind: data.kind,
    onChange: () => saving?.changed(),
});

saving = startSaving({
    isBusy: hasUploads,
    suggest: (answer) => {
        suggestion = answer.slug;
        showAddress();
        showExcerpt(answer.excerpt);
    },
    missing: (numbers) => {
        forget(numbers);
        editor.redrawImages();
    },
    read: () => ({ title: title.value, content: editor.state() }),
    show: (text) => {
        document.querySelector("#save-state").textContent = text;
    },
    problem: (message, isConflict) => {
        // A save during the upload would otherwise remove the hint at once.
        if (!message && problem.textContent === UPLOADING && hasUploads()) return;

        if (problem.textContent !== message) problem.textContent = message;
        newer.hidden = !isConflict;
    },
});

// Firefox does not know field-sizing, which lets the field grow with its text.
const fit = () => {
    if (CSS.supports("field-sizing", "content")) return;

    title.style.height = "auto";
    title.style.height = `${title.scrollHeight}px`;
};
fit();
if (data.kind === "note") editor.focus();
addEventListener("resize", fit);

const titleChanged = () => {
    // Pasted line breaks. The server stores one line.
    if (title.value.includes("\n")) title.value = title.value.replace(/\s*\n\s*/g, " ");
    fit();
    saving.changed();
};
title.addEventListener("input", titleChanged);
if (title.value !== data.title) titleChanged();

title.addEventListener("keydown", (event) => {
    if (event.key !== "Enter" || event.isComposing) return;

    event.preventDefault();
    editor.focus();
});

if (details.hasAttribute("data-open")) details.showPopover();

/** Whether an upload is unfinished, with a message about it. The text would lack the image. */
function isUploading() {
    if (!hasUploads()) return false;

    problem.textContent = UPLOADING;
    return true;
}

/** Save the text and send the form. Returns false if the page stays, with a message on it. */
async function sendDetails(action) {
    if (isUploading()) return false;

    const revision = await saving.flush();
    // save.mjs has shown the reason. A text to delete needs no saving.
    if (revision === null && action !== "delete") return false;

    const refusal = await formProblem();
    if (refusal) {
        problem.textContent = refusal;
        return false;
    }

    form.elements.revision.value = revision ?? form.elements.revision.value;
    // A login in another tab has changed the token.
    form.elements.csrfmiddlewaretoken.value = csrfToken();
    if (isFollowing) address.value = "";
    // submit() sends no button.
    document.querySelector("#details-action").value = action;
    form.submit();
    return true;
}

let isSending = false;
form.addEventListener("submit", async (event) => {
    event.preventDefault();
    // The second click of a double click.
    if (isSending) return;

    isSending = true;
    isSending = await sendDetails(event.submitter.value);
    // The message is on the page behind the panel.
    if (!isSending) details.hidePopover();
});
// The Back button may show this page again as it was left.
addEventListener("pageshow", () => {
    isSending = false;
    showAddress();
});

document.querySelector("#preview")?.addEventListener("click", async (event) => {
    event.preventDefault();
    if (isUploading()) return;

    const url = event.currentTarget.href;
    // Browsers block a window that opens after a request, so it opens before.
    const tab = open("", "_blank");
    const revision = await saving.flush();
    if (revision === null) return void tab?.close();

    if (tab) tab.location = url;
    else location.assign(url);
});
