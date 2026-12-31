# SPDX-License-Identifier: AGPL-3.0-or-later

from django.contrib.postgres.operations import TrigramExtension
from django.contrib.postgres.search import SearchVectorField
from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ("chapisho", "0069_fill_image_uses"),
    ]

    operations = [
        TrigramExtension(),
        migrations.AddField(
            model_name="page",
            name="search_vector",
            field=SearchVectorField(editable=False, null=True),
        ),
        migrations.AddField(
            model_name="post",
            name="search_vector",
            field=SearchVectorField(editable=False, null=True),
        ),
    ]
