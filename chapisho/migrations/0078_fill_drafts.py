# SPDX-License-Identifier: AGPL-3.0-or-later

from django.db import migrations

FIELDS = (
    "title, content, excerpt, cover, search_text, search_vector, revision, edited_by_id, updated_at"
)


class Migration(migrations.Migration):
    # Apart from 0077 and 0079, since PostgreSQL changes no table in the transaction that filled it.

    dependencies = [("chapisho", "0077_drafts")]

    operations = [
        migrations.RunSQL(
            f"INSERT INTO chapisho_{kind}draft (entry_id, {FIELDS})"  # noqa: S608
            f" SELECT id, {FIELDS} FROM chapisho_{kind}",
            f"UPDATE chapisho_{kind} SET ({FIELDS}) = (SELECT {FIELDS}"  # noqa: S608
            f" FROM chapisho_{kind}draft WHERE entry_id = id)",
        )
        for kind in ("post", "page")
    ]
