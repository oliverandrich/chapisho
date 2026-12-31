# SPDX-License-Identifier: AGPL-3.0-or-later

from django.db import migrations

from chapisho import content


def fill(apps, schema_editor):
    """Note the images of all entries and of their published versions."""

    use_model = apps.get_model("chapisho", "ImageUse")
    sites = dict(apps.get_model("chapisho", "Image").objects.values_list("pk", "site"))
    for name in ("post", "page"):
        # The default manager of these models leaves out the trash.
        entries = apps.get_model("chapisho", name)._base_manager.order_by("pk")
        fields = ("content", "cover", "public_content", "public_cover", "card_image")
        owners, rows = {}, []

        def add(pk, place, positions):
            for number, position in positions.items():
                if number in sites and sites[number] == owners[pk]:
                    key = {f"{name}_id": pk, "image_id": number}
                    rows.append(use_model(place=place, position=position, **key))

        found = entries.values_list("pk", "site", *fields)
        for pk, site, text, cover, public, public_cover, card in found.iterator(chunk_size=100):
            owners[pk] = site
            add(pk, "working", dict.fromkeys(content.image_ids(content.with_cover(text, cover))))
            shown = content.image_ids(content.with_cover(public or {}, public_cover)) | {card}
            placed = content.placed_image_ids(public or {})
            positions = {number: position for position, number in enumerate(placed)}
            add(pk, "public", dict.fromkeys(shown) | positions)

        kept = {}
        versions = apps.get_model("reversion", "Version").objects.filter(
            content_type__app_label="chapisho",
            content_type__model=name,
            revision__entry_version__reason="published",
        )
        for key, numbers in versions.values_list("object_id", "revision__entry_version__image_ids"):
            kept.setdefault(int(key), set()).update(numbers)
        for pk in kept.keys() & owners.keys():
            add(pk, "version", dict.fromkeys(kept[pk]))
        use_model.objects.bulk_create(rows, batch_size=1000)


class Migration(migrations.Migration):

    dependencies = [
        ("chapisho", "0068_image_uses"),
        ("contenttypes", "0002_remove_content_type_name"),
        ("reversion", "0002_add_index_on_version_for_content_type_and_db"),
    ]

    operations = [
        migrations.RunPython(fill, migrations.RunPython.noop, elidable=True),
        migrations.RemoveField(model_name="entryversion", name="image_ids"),
    ]
