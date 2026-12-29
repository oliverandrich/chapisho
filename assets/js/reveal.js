// SPDX-License-Identifier: AGPL-3.0-or-later
// The button beside a password field shows and hides the input. HTML has none for it.
document.addEventListener("click", (event) => {
    const button = event.target.closest?.("[data-reveal]");
    if (!button) return;

    const field = document.getElementById(button.dataset.reveal);
    const isShown = field.type === "password";
    field.type = isShown ? "text" : "password";
    button.setAttribute("aria-pressed", isShown);
});
