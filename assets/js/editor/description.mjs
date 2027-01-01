// SPDX-License-Identifier: AGPL-3.0-or-later
// The small editor for a description: paragraphs with bold words and links, but no blocks.
import {
    $createParagraphNode,
    $getRoot,
    buildEditorFromExtensions,
    defineExtension,
    HistoryExtension,
    LinkExtension,
    mergeRegister,
    registerMarkdownShortcuts,
    registerRichText,
    TRANSFORMERS,
} from "../../vendor/lexical/lexical.mjs";
import { registerAutolink } from "./autolink.mjs";
import { readData } from "./data.mjs";
import { PlainTextPaste } from "./paste.mjs";
import { registerToolbar } from "./toolbar.mjs";

// Lexical makes only nodes that it knows. Without the extension for headings and quotes, those of
// a pasted page become paragraphs.
const SHORTCUTS = TRANSFORMERS.filter(({ type }) => type === "text-format");

const mount = (root, field) =>
    buildEditorFromExtensions(
        defineExtension({
            name: "chapisho-description",
            namespace: "chapisho-description",
            theme: {
                paragraph: "not-first:mt-3",
                link: "text-accent underline underline-offset-3",
                text: {
                    bold: "font-bold",
                    italic: "italic",
                    code: "rounded bg-zinc-100 px-1.5 py-0.5 font-mono text-[0.88em] dark:bg-zinc-800",
                    strikethrough: "line-through",
                    underline: "underline",
                    underlineStrikethrough: "[text-decoration-line:underline_line-through]!",
                },
            },
            onError: (error) => {
                throw error;
            },
            // Without a state, Lexical starts with an empty paragraph.
            ...(field.value && { $initialEditorState: field.value }),
            dependencies: [HistoryExtension, LinkExtension, PlainTextPaste],
            register: (editor) =>
                mergeRegister(
                    registerRichText(editor),
                    registerAutolink(editor),
                    registerMarkdownShortcuts(editor, SHORTCUTS),
                    registerToolbar(editor, root.parentElement),
                    editor.registerUpdateListener(({ editorState }) => {
                        const isEmpty = editorState.read(() => !$getRoot().getTextContent().trim());
                        field.value = isEmpty ? "" : JSON.stringify(editorState);
                    }),
                ),
        }),
    );

/** The browser calls these methods also for an element that htmx puts into the page or takes away. */
class DescriptionEditor extends HTMLElement {
    connectedCallback() {
        readData();
        const root = this.querySelector("[role=textbox]");
        const field = this.querySelector("textarea");
        const label = this.closest(".form-field").querySelector("label");
        // HTML joins a label with the fields of a form alone.
        label.id ||= `${this.id}_label`;
        root.setAttribute("aria-labelledby", label.id);
        root.contentEditable = "true";

        this.editor = mount(root, field);
        this.editor.setRootElement(root);
        this.listeners = new AbortController();
        const { signal } = this.listeners;
        label.addEventListener("click", () => this.editor.focus(), { signal });
        // add_form.mjs empties the field.
        field.addEventListener(
            "input",
            () => {
                if (field.value) return;
                this.editor.update(() => $getRoot().clear().append($createParagraphNode()));
            },
            { signal },
        );
    }

    disconnectedCallback() {
        this.listeners.abort();
        this.editor.dispose();
    }
}

customElements.define("description-editor", DescriptionEditor);
