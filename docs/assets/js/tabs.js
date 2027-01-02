// SPDX-License-Identifier: AGPL-3.0-or-later
// Shows the reasons of the landing page one at a time, as tabs.
// The theme's own tabs exist only in Markdown, and no link to a section opens them.
// Without this script all of them stand below each other.

function mount(box, signal) {
  const tabs = [...box.querySelectorAll("[role=tab]")];
  const panelOf = (tab) => document.getElementById(tab.getAttribute("aria-controls"));

  const show = (chosen) => {
    for (const tab of tabs) {
      tab.setAttribute("aria-selected", tab === chosen);
      tab.tabIndex = tab === chosen ? 0 : -1;
      panelOf(tab).hidden = tab !== chosen;
    }
  };
  const showTarget = (hash) => {
    const tab = tabs.find((tab) => `#${tab.getAttribute("aria-controls")}` === hash);
    if (tab) show(tab);
    return tab;
  };

  for (const tab of tabs) {
    tab.addEventListener("click", () => show(tab), { signal });
    panelOf(tab).setAttribute("role", "tabpanel");
    panelOf(tab).setAttribute("aria-labelledby", tab.id);
  }
  box.addEventListener(
    "keydown",
    (event) => {
      const at = tabs.indexOf(event.target);
      const next = { ArrowRight: at + 1, ArrowLeft: at - 1, Home: 0, End: -1 }[event.key];
      if (at < 0 || next === undefined) return;

      event.preventDefault();
      const tab = tabs.at(next % tabs.length);
      show(tab);
      tab.focus();
    },
    { signal },
  );
  // A link to a hidden section has to open it before the browser scrolls there.
  document.addEventListener(
    "click",
    (event) => {
      // The theme turns "#speed" into a whole address.
      const link = event.target.closest?.("a[href]");
      if (link?.origin === location.origin && link.pathname === location.pathname) showTarget(link.hash);
    },
    { signal, capture: true },
  );

  const follow = () => {
    const tab = showTarget(location.hash);
    if (tab) panelOf(tab).scrollIntoView();
  };
  // The buttons of the browser, and an address that somebody types.
  addEventListener("popstate", follow, { signal });

  show(tabs[0]);
  box.querySelector("[role=tablist]").hidden = false;
  follow();
}

let mounted = new AbortController();
// The theme emits document$ on the first load and after each instant navigation.
window.document$.subscribe(() => {
  mounted.abort();
  mounted = new AbortController();
  const box = document.querySelector(".home .reasons");
  if (box) mount(box, mounted.signal);
});
