# SPDX-License-Identifier: AGPL-3.0-or-later
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('chapisho', '0085_theme_code'),
    ]

    operations = [
        migrations.CreateModel(
            name='BlogImport',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('address', models.URLField(max_length=500)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('site', models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name='blog_import', to='chapisho.site')),
                ('user', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='+', to=settings.AUTH_USER_MODEL)),
            ],
        ),
        migrations.CreateModel(
            name='ImportedEntry',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('title', models.TextField(blank=True)),
                ('data', models.JSONField(default=dict)),
                ('state', models.CharField(choices=[('waiting', 'Waiting'), ('done', 'Imported'), ('known', 'Was there already'), ('skipped', 'Not imported')], default='waiting', max_length=10)),
                ('problems', models.JSONField(default=list)),
                ('blog_import', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='entries', to='chapisho.blogimport')),
                ('page', models.ForeignKey(null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to='chapisho.page')),
                ('post', models.ForeignKey(null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to='chapisho.post')),
            ],
        ),
        migrations.CreateModel(
            name='OldAddress',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('path', models.CharField(max_length=500)),
                ('page', models.ForeignKey(null=True, on_delete=django.db.models.deletion.CASCADE, related_name='old_addresses', to='chapisho.page')),
                ('post', models.ForeignKey(null=True, on_delete=django.db.models.deletion.CASCADE, related_name='old_addresses', to='chapisho.post')),
                ('site', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='old_addresses', to='chapisho.site')),
            ],
            options={
                'constraints': [models.UniqueConstraint(condition=models.Q(('post__isnull', False)), fields=('site', 'path'), name='old_address_of_one_post'), models.UniqueConstraint(condition=models.Q(('page__isnull', False)), fields=('site', 'path'), name='old_address_of_one_page'), models.CheckConstraint(condition=models.Q(('post__isnull', False), ('page__isnull', False), _connector='XOR'), name='old_address_of_one_entry')],
            },
        ),
    ]
