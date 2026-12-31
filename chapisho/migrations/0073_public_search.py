# SPDX-License-Identifier: AGPL-3.0-or-later

from django.contrib.postgres.search import SearchVectorField
from django.db import migrations, models

from chapisho.content import search_text
from chapisho.search_index import stored_vector


def fill(apps, schema_editor):
    fields = ["public_title", "public_excerpt", "public_content"]
    for name, others in (("Post", ["reference_title", "reference"]), ("Page", [])):
        # The default manager of these models leaves out the trash.
        entries = apps.get_model("chapisho", name)._base_manager
        # Not save(), which would change updated_at.
        rows = entries.order_by("pk").values_list("pk", *fields, *others)
        for pk, title, excerpt, content, *more in rows.iterator(chunk_size=100):
            text = search_text(title, excerpt, content, {}, *more)
            entries.filter(pk=pk).update(public_search_text=text)

        for site in apps.get_model("chapisho", "Site").objects.all():
            vector = stored_vector(site.language, "public_")
            entries.filter(site=site).update(public_search_vector=vector)


class Migration(migrations.Migration):

    dependencies = [
        ("chapisho", "0072_search_indexes"),
    ]

    operations = [
        operation
        for name in ("page", "post")
        for operation in (
            migrations.AddField(
                model_name=name,
                name="public_search_text",
                field=models.TextField(blank=True, default="", editable=False),
                preserve_default=False,
            ),
            migrations.AddField(
                model_name=name,
                name="public_search_vector",
                field=SearchVectorField(editable=False, null=True),
            ),
        )
    ] + [migrations.RunPython(fill, migrations.RunPython.noop)]
