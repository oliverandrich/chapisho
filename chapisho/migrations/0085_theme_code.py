# SPDX-License-Identifier: AGPL-3.0-or-later
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('chapisho', '0084_images_in_the_trash'),
    ]

    operations = [
        migrations.RenameField(
            model_name='installation',
            old_name='allows_theme_plugins',
            new_name='allows_theme_code',
        ),
        migrations.AlterField(
            model_name='installation',
            name='allows_theme_code',
            field=models.BooleanField(default=False, help_text='JavaScript runs in the browser of everybody who visits the blog. If the blog shares its domain with the studio, it can do there what the person who is signed in may do. A plugin for Tailwind runs on this server during the upload, and can read and change everything. Only superadmins can upload such a theme. Choose only those whose code you trust.', verbose_name='Themes may bring code'),
        ),
    ]
