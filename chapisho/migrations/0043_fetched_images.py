# SPDX-License-Identifier: AGPL-3.0-or-later

import json
from itertools import chain

from django.db import migrations, models

from chapisho import content

# The blocks whose images come from other sites.
PREVIEWS = {"embed", "bookmark", "social-post"}


def shown(state, *, by_previews):
    """The numbers of the images that these blocks of a content show, or all other blocks."""

    nodes = content.root_nodes(state)
    chosen = [node for node in nodes if (node.get("type") in PREVIEWS) == by_previews]
    return content.image_ids({"root": {"type": "root", "children": chosen}})


def mark_fetched(apps, schema_editor):
    """Images that only the previews of other sites show were most likely fetched from there."""

    previews, others = set(), set()

    def read(state, cover, card):
        if state:
            previews.update(shown(state, by_previews=True))
            others.update(shown(state, by_previews=False))
        others.update({(cover or {}).get("image"), card})

    for name in ("Post", "Page"):
        entries = apps.get_model("chapisho", name)._base_manager.all()
        for entry in entries.iterator():
            read(entry.content, entry.cover, entry.card_image_id)
            read(entry.public_content, entry.public_cover, None)

    versions = apps.get_model("chapisho", "EntryVersion").objects
    for version in versions.prefetch_related("revision__version_set"):
        for stored in version.revision.version_set.all():
            fields = json.loads(stored.serialized_data)[0]["fields"]
            read(fields["content"], fields["cover"], fields["card_image"])

    sites = apps.get_model("chapisho", "Site")._base_manager
    others.update(chain.from_iterable(sites.values_list("picture", "card_background")))

    images = apps.get_model("chapisho", "Image").objects
    images.filter(pk__in=previews - others).update(is_fetched=True)


class Migration(migrations.Migration):
    dependencies = [
        ("chapisho", "0042_link_posts"),
    ]

    operations = [
        migrations.AddField(
            model_name="image",
            name="is_fetched",
            field=models.BooleanField(default=False, editable=False),
        ),
        migrations.AddField(
            model_name="image",
            name="unused_since",
            field=models.DateTimeField(editable=False, null=True),
        ),
        migrations.RunPython(mark_fetched, migrations.RunPython.noop, elidable=True),
    ]
