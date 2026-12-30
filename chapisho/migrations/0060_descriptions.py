# SPDX-License-Identifier: AGPL-3.0-or-later
from django.db import migrations, models

MODELS = {"site": "tagline", "tag": "description", "series": "description"}


def state_of(text: str) -> dict:
    """The plain text as the JSON of the editor."""

    if not text:
        return {}

    block = {"direction": None, "format": "", "indent": 0, "version": 1}
    words = {"type": "text", "text": text, "format": 0, "detail": 0, "mode": "normal"}
    words |= {"style": "", "version": 1}
    line = {"type": "paragraph", "children": [words], "textFormat": 0, "textStyle": "", **block}
    return {"root": {"type": "root", "children": [line], **block}}


def convert(apps, schema_editor):
    for name in MODELS:
        model = apps.get_model("chapisho", name)
        for item in model.objects.exclude(former=""):
            # Without save(), which could change more than this field.
            model.objects.filter(pk=item.pk).update(description=state_of(item.former))


class Migration(migrations.Migration):
    dependencies = [("chapisho", "0059_series")]

    operations = [
        *(migrations.RenameField(model, old, "former") for model, old in MODELS.items()),
        *(
            migrations.AddField(
                model,
                "description",
                models.JSONField(blank=True, default=dict, verbose_name="description"),
            )
            for model in MODELS
        ),
        migrations.RunPython(convert),
        *(migrations.RemoveField(model, "former") for model in MODELS),
    ]
