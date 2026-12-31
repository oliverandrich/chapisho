# SPDX-License-Identifier: AGPL-3.0-or-later
"""The form field for the description of a site, a tag or a series.

Its small editor, assets/js/editor/description.mjs, stores the same JSON as that of the posts.
"""

import json
from typing import Any

from django import forms
from django.core.exceptions import ValidationError
from django.utils.translation import gettext as _
from django.utils.translation import gettext_noop
from lucide.templatetags.lucide import lucide

from chapisho import content

MAX_LENGTH = 1000
# With the elements and the addresses of links, which nobody sees in the text.
MAX_HTML = 10 * MAX_LENGTH

# What the toolbar for selected text shows.
TOOLBAR_TEXTS = [
    gettext_noop("Apply link"),
    gettext_noop("Bold"),
    gettext_noop("Code"),
    gettext_noop("Format text"),
    gettext_noop("Italic"),
    gettext_noop("Link"),
    gettext_noop("Link address"),
    gettext_noop("Paste or type a link"),
    gettext_noop("Remove link"),
    gettext_noop("This is no address. One starts with https:// or mailto:, for example."),
    gettext_noop("Strikethrough"),
]
TOOLBAR_ICONS = ["bold", "check", "code", "italic", "link", "strikethrough", "trash-2"]


class DescriptionInput(forms.Textarea):
    template_name = "studio/_description_input.html"

    def get_context(self, name: str, value: Any, attrs: dict | None) -> dict[str, Any]:
        data = {
            "texts": {text: _(text) for text in TOOLBAR_TEXTS},
            "icons": {icon: lucide(icon) for icon in TOOLBAR_ICONS},
        }
        return super().get_context(name, value, attrs) | {"data": data}


class DescriptionField(forms.JSONField):
    widget = DescriptionInput

    def prepare_value(self, value: Any) -> Any:
        # The script takes an empty field for a text that nobody wrote yet.
        return super().prepare_value(value) if value else ""

    def clean(self, value: Any) -> dict:
        state = super().clean(value) or {}
        try:
            # PostgreSQL stores this character nowhere in JSON, which writes it like that.
            if "\\u0000" in json.dumps(state):
                raise content.ContentError("The description holds a null character.")
            html = content.render_description(state)
        except content.ContentError as error:
            message = _("This text could not be saved. Please reload the page.")
            raise ValidationError(message) from error

        words = content.plain_text(html).strip()
        if len(words) > MAX_LENGTH or len(html) > MAX_HTML:
            message = _("Please write at most %(number)s characters, with short links.")
            raise ValidationError(message % {"number": MAX_LENGTH})
        return state if words else {}
