# SPDX-License-Identifier: AGPL-3.0-or-later
import unicodedata

from django.db import migrations

FIELDS = ("public_content", "public_cover", "content", "cover")


def images_in(value):
    """The images of a content or a cover. Earlier versions may have stored anything."""

    if not isinstance(value, dict):
        return []
    if "root" not in value:
        return [value]

    root = value["root"]
    nodes = root.get("children") if isinstance(root, dict) else None
    found = []
    for node in nodes if isinstance(nodes, list) else []:
        if not isinstance(node, dict):
            continue
        if node.get("type") == "image":
            found.append(node)
        elif node.get("type") == "gallery" and isinstance(node.get("images"), list):
            found += [item for item in node["images"] if isinstance(item, dict)]
    return found


def move_to_images(apps, schema_editor):
    """Take the descriptions out of the texts. The entry changed last decides about an image."""

    Image = apps.get_model("chapisho", "Image")
    entries = []
    for name in ("Post", "Page"):
        model = apps.get_model("chapisho", name)
        rows = model.objects.order_by().values_list("updated_at", "pk")
        entries += [(updated_at, name, pk) for updated_at, pk in rows]

    texts = {}
    for _updated_at, name, pk in sorted(entries):
        objects = apps.get_model("chapisho", name).objects
        entry = objects.only("site_id", *FIELDS).get(pk=pk)
        changed = {}
        for field in FIELDS:
            value = getattr(entry, field)
            for image in images_in(value):
                if "alt" not in image:
                    continue

                changed[field] = value
                alt, number = image.pop("alt"), image.get("image")
                if isinstance(alt, str) and isinstance(number, int) and alt.strip():
                    alt = " ".join(unicodedata.normalize("NFC", alt).split())
                    texts[entry.site_id, number] = alt[:1000]
        if changed:
            # update() leaves the date of the last change alone.
            objects.filter(pk=pk).update(**changed)

    for (site, number), alt in texts.items():
        Image.objects.filter(site=site, pk=number, alt="").update(alt=alt)


class Migration(migrations.Migration):
    """Each use of an image had a description of its own. Now the image has one for all."""

    dependencies = [("chapisho", "0030_image_texts")]

    operations = [migrations.RunPython(move_to_images, migrations.RunPython.noop)]
