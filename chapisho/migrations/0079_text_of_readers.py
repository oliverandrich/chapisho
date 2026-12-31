# SPDX-License-Identifier: AGPL-3.0-or-later

from django.contrib.postgres.indexes import GinIndex, OpClass
from django.db import migrations, models
from django.db.models.functions import Upper

MOVED = (
    *("title", "content", "excerpt", "cover", "search_text", "search_vector"),
    *("revision", "edited_by", "updated_at"),
)
RENAMED = (
    *("title", "content", "excerpt", "cover", "search_text", "search_vector"),
    "updated_at",
)
FIELDS = (
    ("title", models.CharField(blank=True, max_length=250, verbose_name="title")),
    ("excerpt", models.CharField(blank=True, max_length=300, verbose_name="excerpt")),
    ("cover", models.JSONField(blank=True, default=dict, verbose_name="cover image")),
)


def search_indexes(kind):
    return [
        migrations.AddIndex(
            model_name=kind,
            index=GinIndex(fields=["search_vector"], name=f"{kind}_search_vector"),
        ),
        migrations.AddIndex(
            model_name=kind,
            index=GinIndex(
                OpClass(Upper("search_text"), name="gin_trgm_ops"), name=f"{kind}_search_text"
            ),
        ),
    ]


def text_of_readers(kind):
    """The fields without the prefix hold what readers see from now on."""

    old = ("search_vector", "search_text", "public_vector", "public_text")
    is_complete = models.Q(published_at__isnull=False, content__isnull=False)
    return [
        migrations.AlterModelOptions(
            name=kind,
            options={"ordering": ["-pk"], "verbose_name": kind, "verbose_name_plural": f"{kind}s"},
        ),
        migrations.RemoveConstraint(model_name=kind, name=f"{kind}_published_is_complete"),
        *(migrations.RemoveIndex(model_name=kind, name=f"{kind}_{name}") for name in old),
        *(migrations.RemoveField(model_name=kind, name=name) for name in MOVED),
        *(
            migrations.RenameField(model_name=kind, old_name=f"public_{name}", new_name=name)
            for name in RENAMED
        ),
        *(migrations.AlterField(kind, name, field) for name, field in FIELDS),
        *search_indexes(kind),
        migrations.AddConstraint(
            model_name=kind,
            constraint=models.CheckConstraint(
                condition=~models.Q(status="published") | is_complete,
                name=f"{kind}_published_is_complete",
            ),
        ),
        *search_indexes(f"{kind}draft"),
    ]


class Migration(migrations.Migration):

    dependencies = [("chapisho", "0078_fill_drafts")]

    operations = [*text_of_readers("post"), *text_of_readers("page")]
