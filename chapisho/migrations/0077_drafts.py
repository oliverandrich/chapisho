# SPDX-License-Identifier: AGPL-3.0-or-later

import django.contrib.postgres.search
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


def draft_of(kind):
    fields = [
        ("title", models.CharField(blank=True, max_length=250, verbose_name="title")),
        ("content", models.JSONField(blank=True, default=dict, verbose_name="content")),
        ("excerpt", models.CharField(blank=True, max_length=300, verbose_name="excerpt")),
        ("cover", models.JSONField(blank=True, default=dict, verbose_name="cover image")),
        ("search_text", models.TextField(blank=True, editable=False)),
        (
            "search_vector",
            django.contrib.postgres.search.SearchVectorField(editable=False, null=True),
        ),
        ("revision", models.PositiveIntegerField(default=0, editable=False)),
        ("updated_at", models.DateTimeField(auto_now=True)),
        (
            "entry",
            models.OneToOneField(
                on_delete=django.db.models.deletion.CASCADE,
                primary_key=True,
                related_name="draft",
                serialize=False,
                to=f"chapisho.{kind}",
            ),
        ),
        (
            "edited_by",
            models.ForeignKey(
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="+",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
    ]
    return migrations.CreateModel(
        name=f"{kind.title()}Draft",
        fields=fields,
        options={
            "verbose_name": f"draft of a {kind}",
            "verbose_name_plural": f"drafts of {kind}s",
            "abstract": False,
        },
    )


class Migration(migrations.Migration):

    dependencies = [("chapisho", "0076_post_checks")]

    operations = [draft_of("post"), draft_of("page")]
