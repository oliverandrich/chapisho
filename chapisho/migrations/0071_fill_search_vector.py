# SPDX-License-Identifier: AGPL-3.0-or-later

from django.db import migrations

from chapisho.content import search_text
from chapisho.search_index import stored_vector


def fill(apps, schema_editor):
    # The default manager of these models leaves out the trash.
    post, page = (apps.get_model("chapisho", name)._base_manager for name in ("Post", "Page"))

    # The page that a post refers to was not part of its text before.
    fields = ("title", "excerpt", "content", "cover", "reference_title", "reference")
    referring = post.exclude(reference="").order_by("pk").values_list("pk", *fields)
    for pk, *texts in referring.iterator(chunk_size=100):
        # Not save(), which would change updated_at and with it the order of the list.
        post.filter(pk=pk).update(search_text=search_text(*texts))

    for site in apps.get_model("chapisho", "Site").objects.all():
        for entries in (post, page):
            entries.filter(site=site).update(search_vector=stored_vector(site.language))


class Migration(migrations.Migration):

    dependencies = [
        ("chapisho", "0070_search_vector"),
    ]

    operations = [
        migrations.RunPython(fill, migrations.RunPython.noop),
    ]
