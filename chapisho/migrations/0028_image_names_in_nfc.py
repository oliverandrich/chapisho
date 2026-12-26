# SPDX-License-Identifier: AGPL-3.0-or-later
from django.db import migrations


class Migration(migrations.Migration):
    """Lets the search find the images that somebody uploaded from macOS before."""

    dependencies = [("chapisho", "0027_social_links")]

    operations = [
        migrations.RunSQL(
            "UPDATE chapisho_image SET name = left(normalize(name, NFC), 100)"
            " WHERE name IS NOT NFC NORMALIZED",
            migrations.RunSQL.noop,
        ),
    ]
