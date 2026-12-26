// SPDX-License-Identifier: AGPL-3.0-or-later
// The calendar of the studio's lists. It fills a hidden field, and htmx watches the form.
// The listener sits on the document, since htmx swaps the page without loading it again.
document.addEventListener("click", ({ target }) => {
    const button = target.closest("[data-calendar] button:enabled");
    if (button?.dataset.step) {
        turn(button);
    } else if (button?.dataset.period !== undefined) {
        choose(button);
    }
});

/** Shows the year before or after. The latest one stands first. */
function turn(button) {
    const { step } = button.dataset;
    const year = button.closest("[data-year]");
    const next = step === "older" ? year.nextElementSibling : year.previousElementSibling;
    year.hidden = true;
    next.hidden = false;

    // A disabled button takes no focus, and the popover would lose it.
    const steps = [...next.querySelectorAll("[data-step]:enabled")];
    (steps.find((other) => other.dataset.step === step) ?? steps[0]).focus();
}

function choose(button) {
    const calendar = button.closest("[data-calendar]");
    const field = calendar.querySelector("input[name=period]");
    field.value = button.dataset.period;
    calendar.querySelector("[data-chosen]").textContent = button.dataset.label;
    for (const other of calendar.querySelectorAll("[aria-pressed]")) {
        other.setAttribute("aria-pressed", other === button);
    }

    calendar.querySelector("[popover]").hidePopover();
    field.dispatchEvent(new Event("input", { bubbles: true }));
}
