# SPDX-License-Identifier: AGPL-3.0-or-later

from django.contrib.postgres.indexes import GinIndex, OpClass
from django.db import migrations
from django.db.models.functions import Upper


class Migration(migrations.Migration):
    # Not part of 0071, since PostgreSQL adds no index in the transaction that filled the rows.

    dependencies = [
        ("chapisho", "0071_fill_search_vector"),
    ]

    operations = [
        operation
        for name in ("page", "post")
        for operation in (
            migrations.AddIndex(
                model_name=name,
                index=GinIndex(fields=["search_vector"], name=f"{name}_search_vector"),
            ),
            migrations.AddIndex(
                model_name=name,
                index=GinIndex(
                    OpClass(Upper("search_text"), name="gin_trgm_ops"),
                    name=f"{name}_search_text",
                ),
            ),
        )
    ]
