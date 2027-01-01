// SPDX-License-Identifier: AGPL-3.0-or-later
// Starts the editor on its page.
import { hasUploads } from "./blocks.mjs";
import { mountCard } from "./card.mjs";
import { mountCover } from "./cover.mjs";
import { csrfToken, data } from "./data.mjs";
import { whenEdited } from "./details.mjs";
import { el, gettext } from "./dom.mjs";
import { mountEditor } from "./editor.mjs";
import { forget } from "./images.mjs";
import { hold, keep } from "./lock.mjs";
import { formProblem, startSaving } from "./save.mjs";
import { mountTags } from "./tags.mjs";

// Only writing waits for it, further down.
const held = hold();

const title = document.querySelector("[data-title]");
const excerpt = document.querySelector("[data-excerpt]");
const problem = document.querySelector("#save-problem");
const UPLOADING = gettext("An image is still uploading. Please try again in a moment.");
const newer = document.querySelector("#newer-version");
const details = document.querySelector("#details");
const form = document.querySelector("#details-form");

const { password, removes_password: remover } = form.elements;
// Belong to the request, not to the details.
const OTHERS = new Set(["csrfmiddlewaretoken", "revision", "window", "action"]);
/** The named fields of the panel as a query. valueOf() returns null for one that is not sent. */
function query(valueOf) {
    const found = new URLSearchParams();
    for (const field of form.elements) {
        if (!field.name || OTHERS.has(field.name) || field.type === "submit") continue;

        const value = valueOf(field);
        if (value !== null) found.append(field.name, value);
    }
    return found.toString();
}
// What the server put into the page. The browser may have restored other values, and people type
// before this script arrives. Read before mountTags(), which hides its field.
const storedDetails = query((field) => {
    if (field.type === "checkbox") return field.defaultChecked ? "on" : null;
    if (!field.options) return field.defaultValue;

    const chosen = [...field.options].find((option) => option.defaultSelected);
    return (chosen ?? field.options[0]).value;
});
/** What the panel holds now. */
const readDetails = () =>
    query((field) => {
        if (field === address) return isFollowing ? "" : field.value;
        // Not the beginning of one. The server has it once somebody leaves the field.
        if (field === password && field === document.activeElement) return "";
        if (field.type === "checkbox") return field.checked ? "on" : null;
        return field.value;
    });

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

// Neither HTML nor htmx writes to the clipboard.
const copy = details.querySelector("[data-copy]");
copy?.addEventListener("click", async () => {
    await navigator.clipboard.writeText(copy.dataset.copy);
    const text = copy.querySelector("[data-copied]");
    text.textContent = text.dataset.copied;
});

if (form.elements.tags) mountTags(form.elements.tags, data.tags);

let card, cover;
/** Show again what images.mjs knows about the images. */
const redrawImages = () => {
    editor.redrawImages();
    cover?.draw();
};
/** Whether an image for the text, above it or for shared links is still on its way. */
const isBusy = () =>
    hasUploads() || Boolean(cover?.isUploading()) || Boolean(card?.isUploading());
const uploadEnded = () => {
    if (problem.textContent === UPLOADING && !isBusy()) problem.textContent = "";
};

// Lexical reports the first state as a change, before anything can save it.
let saving;
for (const name of ["input", "change"]) form.addEventListener(name, () => saving?.changed());

// The reasons of the server why it did not store a field. None before the first answer.
let refused = null;
/** Show them below their fields, but not while somebody types there. */
function showRefused() {
    for (const box of refused ? form.querySelectorAll(".form-field") : []) {
        if (box.contains(document.activeElement)) continue;

        const message = refused[box.querySelector("[name]")?.name] ?? "";
        let line = box.querySelector(".error-message");
        if (!line && message) {
            line = el("p", { className: "error-message", role: "alert" });
            box.append(line);
        }
        if (!line) continue;

        if (line.textContent !== message) line.textContent = message;
        line.hidden = !message;
        const field = box.querySelector("input:not([type=hidden]), select, textarea");
        field.setAttribute("aria-invalid", String(Boolean(message)));
    }
}
// The next field has the focus after this event.
form.addEventListener("focusout", () => setTimeout(showRefused));

/** Show what the server made of the details. */
function detailsStored({ errors, ending, series, has_password: hasPassword }, sent) {
    refused = errors;
    showRefused();

    const end = form.querySelector("[data-ending]");
    if (end) end.textContent = ending;
    data.series = series;
    editor.redrawImages();
    if (!password) return;

    // The server has done both now. The next request must neither set it again nor remove it.
    const given = new URLSearchParams(sent);
    const isSame = given.get("password") === password.value;
    if (isSame && password !== document.activeElement) password.value = "";
    if (given.has("removes_password")) remover.checked = false;
    for (const each of form.querySelectorAll("[data-password-set]")) each.hidden = !hasPassword;
}

// Enter must not publish. The disabled button in editor.html holds back a text field, but
// Chromium still submits the form from a date field.
form.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && event.target.matches("input")) event.preventDefault();
});

let ready;
const isReady = new Promise((resolve) => (ready = resolve));
let isSending = false;
// Before the editor is there, or the browser would send the form itself, without what somebody
// typed above the text by then.
form.addEventListener("submit", async (event) => {
    event.preventDefault();
    // The second click of a double click.
    if (isSending) return;

    isSending = true;
    await isReady;
    isSending = await sendDetails(event.submitter.value);
    // In a narrow window, the message is on the page behind the panel.
    if (!isSending && !matchMedia("(min-width: 72rem)").matches) details.hidePopover();
});

await held;
const editor = mountEditor(document.querySelector("#text"), {
    state: data.content,
    kind: data.kind,
    onChange: () => saving?.changed(),
});

// Only articles and pages of a site that uses covers have a place for one.
if (data.cover)
    cover = mountCover(document.querySelector("#cover"), {
        cover: data.cover,
        changed: () => saving.changed(),
        uploadEnded,
    });

/** Another window holds the entry. What stands here can only be copied. */
function freeze() {
    for (const field of [title, excerpt]) field.readOnly = true;
    editor.freeze();
    const coverPlace = document.querySelector("#cover");
    if (coverPlace) coverPlace.inert = true;
    details.inert = true;
}

saving = startSaving({
    isBusy,
    details: storedDetails,
    answered: (answer, state) => {
        suggestion = answer.slug;
        showAddress();
        document.querySelector("#entry-state").innerHTML = answer.state;
        if (answer.details) detailsStored(answer.details, state.details);
    },
    stored: () => {
        // The panel stays open while somebody writes.
        if (details.matches(":popover-open")) showExamples();
    },
    missing: (numbers) => {
        forget(numbers);
        redrawImages();
    },
    read: () => ({
        title: title.value,
        excerpt: excerpt.value,
        cover: cover?.value() ?? null,
        content: editor.state(),
        details: readDetails(),
    }),
    show: (text) => {
        document.querySelector("#save-state").textContent = text;
    },
    problem: (message, isConflict, isTaken) => {
        // A save during the upload would otherwise remove the hint at once.
        if (!message && problem.textContent === UPLOADING && isBusy()) return;

        if (problem.textContent !== message) problem.textContent = message;
        newer.hidden = !isConflict;
        if (isTaken) freeze();
    },
});
keep(saving);

whenEdited(redrawImages);

const lines = [title, excerpt];
if (data.kind === "note" || (data.kind === "link" && data.title)) editor.focus();

// The limit matters to those who come close to it.
const countExcerpt = () => {
    const { length } = excerpt.value;
    const isClose = length > excerpt.maxLength - 60;
    excerpt.nextElementSibling.textContent = isClose ? `${length} / ${excerpt.maxLength}` : "";
};
countExcerpt();

const lineChanged = () => {
    for (const field of lines) {
        // Pasted line breaks. The server stores one line.
        if (field.value.includes("\n")) field.value = field.value.replace(/\s*\n\s*/g, " ");
    }
    countExcerpt();
    saving.changed();
};
for (const field of lines) field.addEventListener("input", lineChanged);
if (title.value !== data.title || excerpt.value !== data.excerpt) lineChanged();

// Enter leads to the text, past the excerpt, which most texts go without.
for (const field of lines) {
    field.addEventListener("keydown", (event) => {
        if (event.key !== "Enter" || event.isComposing) return;

        event.preventDefault();
        editor.focus();
    });
}

// The arrow keys move from line to line, as in one text.
const isPlain = (event) =>
    !(event.isComposing || event.shiftKey || event.altKey || event.metaKey || event.ctrlKey);
const isAt = (field, place) => field.selectionStart === place && field.selectionEnd === place;
title.addEventListener("keydown", (event) => {
    if (event.key !== "ArrowDown" || !isPlain(event) || !isAt(title, title.value.length)) return;

    event.preventDefault();
    if (data.hasExcerpt) excerpt.focus();
    else editor.focus();
});
excerpt.addEventListener("keydown", (event) => {
    if (!isPlain(event)) return;

    if (event.key === "ArrowDown" && isAt(excerpt, excerpt.value.length)) {
        event.preventDefault();
        editor.focus();
    } else if (event.key === "ArrowUp" && isAt(excerpt, 0)) {
        event.preventDefault();
        title.focus();
    }
});

card = mountCard(document.querySelector("#card"), {
    field: form.elements.card_image,
    drawn: form.elements.card_is_drawn,
    title: form.elements.share_title,
    description: form.elements.share_description,
    state: () => [cover?.value(), editor.state()],
    save: () => saving.flush(),
    uploadEnded,
});

// The closed section names the choice. Pages have no series.
const series = document.querySelector("#series");
function showSeries() {
    const { value, selectedOptions } = form.elements.series;
    series.querySelector("[data-chosen]").textContent =
        value === "new" ? form.elements.new_series.value : value && selectedOptions[0].text;
}
series?.addEventListener("input", showSeries);
// A refused form may hold another choice than the post.
if (series) showSeries();

const mastodon = document.querySelector("#mastodon");
/** Show what other sites will show of the text. htmx loads the status for Mastodon. */
const showExamples = async () => {
    card.show();
    await saving.flush();
    mastodon?.dispatchEvent(new Event("saved"));
};
details.addEventListener("toggle", (event) => {
    if (event.newState === "open") showExamples();
});
// Somebody or panel.js opened the panel before this script was there.
if (details.matches(":popover-open")) showExamples();

/** Whether an upload is unfinished, with a message about it. The text would lack the image. */
function isUploading() {
    if (!isBusy()) return false;

    // Nothing is saved any more after a conflict, which matters more.
    if (newer.hidden) problem.textContent = UPLOADING;
    return true;
}

/** Save the text and send the form. Returns false if the page stays, with a message on it. */
async function sendDetails(action) {
    // A text for the trash needs neither its images nor saving.
    const isTrashing = action === "trash";
    if (!isTrashing && isUploading()) return false;

    const revision = await saving.flush();
    // save.mjs has shown the reason.
    if (revision === null && !isTrashing) return false;

    const refusal = await formProblem();
    if (refusal) {
        problem.textContent = refusal;
        return false;
    }

    form.elements.window.value = data.window;
    form.elements.revision.value = revision ?? form.elements.revision.value;
    // A login in another tab has changed the token.
    form.elements.csrfmiddlewaretoken.value = csrfToken();
    if (isFollowing) address.value = "";
    // submit() sends no button.
    document.querySelector("#details-action").value = action;
    if (isTrashing) saving.leave();
    form.submit();
    return true;
}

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

ready();
