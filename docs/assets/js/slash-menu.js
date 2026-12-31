// SPDX-License-Identifier: AGPL-3.0-or-later
// The landing page's table of contents as the slash menu of Chapisho's editor.
// "/" opens it anywhere on that page, and typing narrows the list.
// Without this script the contents are plain links.

function mount(home, signal) {
  const contents = home.querySelector("nav.slash");
  const button = home.querySelector(".slash-button");
  const list = [...contents.querySelectorAll("a")];

  const box = document.createElement("dialog");
  box.className = "slash";
  box.setAttribute("aria-label", "Jump to a section");
  box.innerHTML = `<p class="line"><input type="text" role="combobox" aria-expanded="true"
      aria-controls="slash-list" aria-autocomplete="list" aria-label="Section"
      placeholder="Jump to …" autocomplete="off" spellcheck="false"></p>
    <div id="slash-list" role="listbox" aria-label="Sections"></div>
    <p class="none" role="status" hidden>No section has this word.</p>`;
  const input = box.querySelector("input");
  const options = list.map((link, n) => {
    const option = link.cloneNode(true);
    option.id = `slash-${n}`;
    option.tabIndex = -1;
    option.setAttribute("role", "option");
    return option;
  });
  box.querySelector("#slash-list").append(...options);
  home.append(box);

  const shown = () => options.filter((option) => !option.hidden);
  const select = (chosen) => {
    for (const option of options) option.setAttribute("aria-selected", option === chosen);
    input.setAttribute("aria-activedescendant", chosen?.id ?? "");
    chosen?.scrollIntoView({ block: "nearest" });
  };
  const filter = () => {
    const words = input.value.toLowerCase().split(/\s+/);
    for (const option of options) {
      const text = `${option.textContent} ${option.dataset.words}`.toLowerCase();
      option.hidden = !words.every((word) => text.includes(word));
    }
    box.querySelector(".none").hidden = shown().length > 0;
    select(shown()[0]);
  };
  const open = () => {
    input.value = "";
    filter();
    box.showModal();
  };

  input.addEventListener("input", filter, { signal });
  input.addEventListener(
    "keydown",
    (event) => {
      const step = { ArrowDown: 1, ArrowUp: -1 }[event.key];
      const chosen = options.find((option) => option.ariaSelected === "true");
      if (step) {
        event.preventDefault();
        const found = shown();
        select(found.at((found.indexOf(chosen) + step) % found.length));
      } else if (event.key === "Enter") {
        event.preventDefault();
        chosen?.click();
      }
    },
    { signal },
  );
  box.addEventListener(
    "click",
    // A click beside the box hits the dialog itself, and one on a section closes it as well.
    (event) => (event.target === box || event.target.closest("a")) && box.close(),
    { signal },
  );
  button.addEventListener("click", open, { signal });
  addEventListener(
    "keydown",
    (event) => {
      // The search of the theme lies in a shadow root, which hides its field from `target`.
      const [field] = event.composedPath();
      const isTyping = field.closest?.("input, textarea, select, [contenteditable]");
      if (event.key !== "/" || isTyping || event.metaKey || event.ctrlKey || box.open) return;

      // The theme would open its search. That stays reachable through its own shortcut.
      event.preventDefault();
      event.stopImmediatePropagation();
      open();
    },
    { signal, capture: true },
  );

  // A phone has no such key at hand, only the button.
  if (matchMedia("(hover: hover)").matches) {
    contents.querySelector("[data-hint]").textContent = "Press / anywhere on this page";
  }
  // The button would cover the contents, and they do the same.
  const seen = new IntersectionObserver(([entry]) => {
    button.hidden = entry.isIntersecting;
  });
  seen.observe(contents);
  signal.addEventListener("abort", () => {
    seen.disconnect();
    box.remove();
  });
}

let mounted = new AbortController();
// The theme emits document$ on the first load and after each instant navigation.
window.document$.subscribe(() => {
  mounted.abort();
  mounted = new AbortController();
  const home = document.querySelector(".home");
  if (home) mount(home, mounted.signal);
});
