// SPDX-License-Identifier: AGPL-3.0-or-later
// Opens the trailer of the landing page in a dialog, and loads the video only then.
// Without this script the link leads to the file itself.

document.addEventListener("click", (event) => {
  const link = event.target.closest?.("a.play");
  // Another key or button opens a new tab, as with any link.
  if (!link || event.button || event.metaKey || event.ctrlKey || event.shiftKey) return;

  event.preventDefault();
  // The theme would load the address as a page.
  event.stopImmediatePropagation();

  const box = document.createElement("dialog");
  box.className = "trailer";
  box.setAttribute("aria-label", "Trailer");
  const video = document.createElement("video");
  // It has no sound. Browsers start a video by themselves only if it is muted.
  Object.assign(video, { src: link.href, controls: true, muted: true, playsInline: true });
  const close = document.createElement("button");
  close.type = "button";
  close.setAttribute("aria-label", "Close");
  close.textContent = "×";
  // Safari would draw a ring around the video otherwise.
  close.autofocus = true;
  box.append(video, close);

  box.addEventListener("click", ({ target }) => target !== video && box.close());
  box.addEventListener("close", () => box.remove());
  // The theme replaces this part when somebody goes to another page, and the dialog with it.
  link.closest(".home").append(box);
  box.showModal();
  // A visitor can still start it with the controls.
  video.play().catch(() => {});
}, { capture: true });
