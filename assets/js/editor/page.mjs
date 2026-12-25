// SPDX-License-Identifier: AGPL-3.0-or-later
// Starts the editor on its page.
import { hasUploads } from "./blocks.mjs";
import { data } from "./data.mjs";
import { mountEditor } from "./editor.mjs";
import { startSaving } from "./save.mjs";

const title = document.querySelector("[data-editor] .title");
const problem = document.querySelector("#save-problem");
const newer = document.querySelector("#newer-version");
// Lexical reports the first state as a change, before anything can save it.
let saving;
const editor = mountEditor(document.querySelector("#text"), {
    state: data.content,
    onChange: () => saving?.changed(),
});

saving = startSaving({
    isBusy: hasUploads,
    read: () => ({ title: title.value, content: editor.state() }),
    show: (text) => {
        document.querySelector("#save-state").textContent = text;
    },
    problem: (message, isConflict) => {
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
