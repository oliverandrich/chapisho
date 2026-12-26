// SPDX-License-Identifier: AGPL-3.0-or-later
// Opens the popover whose form came back with an error. HTML alone cannot show one open.
// The click also places it at its button, which showPopover() does not in every browser.
const open = () => document.querySelector("[popovertarget][data-opened]")?.click();

document.addEventListener("htmx:after:swap", open);
open();
