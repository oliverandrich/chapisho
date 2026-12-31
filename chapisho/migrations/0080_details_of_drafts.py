# SPDX-License-Identifier: AGPL-3.0-or-later

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('chapisho', '0079_text_of_readers'),
    ]

    operations = [
        migrations.RemoveField(
            model_name='page',
            name='restored_from',
        ),
        migrations.RemoveField(
            model_name='post',
            name='restored_from',
        ),
        migrations.AddField(
            model_name='pagedraft',
            name='card_image',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to='chapisho.image', verbose_name='preview image'),
        ),
        migrations.AddField(
            model_name='pagedraft',
            name='card_is_drawn',
            field=models.BooleanField(default=False, editable=False),
        ),
        migrations.AddField(
            model_name='pagedraft',
            name='published_at',
            field=models.DateTimeField(blank=True, null=True, verbose_name='published at'),
        ),
        migrations.AddField(
            model_name='pagedraft',
            name='share_description',
            field=models.CharField(blank=True, max_length=300, verbose_name='description when shared'),
        ),
        migrations.AddField(
            model_name='pagedraft',
            name='share_title',
            field=models.CharField(blank=True, max_length=250, verbose_name='title when shared'),
        ),
        migrations.AddField(
            model_name='pagedraft',
            name='slug',
            field=models.SlugField(blank=True, max_length=100, verbose_name='address'),
        ),
        migrations.AddField(
            model_name='postdraft',
            name='card_image',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to='chapisho.image', verbose_name='preview image'),
        ),
        migrations.AddField(
            model_name='postdraft',
            name='card_is_drawn',
            field=models.BooleanField(default=False, editable=False),
        ),
        migrations.AddField(
            model_name='postdraft',
            name='is_unlisted',
            field=models.BooleanField(default=False, editable=False),
        ),
        migrations.AddField(
            model_name='postdraft',
            name='mastodon_text',
            field=models.TextField(blank=True, editable=False),
        ),
        migrations.AddField(
            model_name='postdraft',
            name='new_series',
            field=models.CharField(blank=True, editable=False, max_length=100),
        ),
        migrations.AddField(
            model_name='postdraft',
            name='new_tags',
            field=models.JSONField(default=list, editable=False),
        ),
        migrations.AddField(
            model_name='postdraft',
            name='password',
            field=models.CharField(blank=True, editable=False, max_length=128),
        ),
        migrations.AddField(
            model_name='postdraft',
            name='published_at',
            field=models.DateTimeField(blank=True, null=True, verbose_name='published at'),
        ),
        migrations.AddField(
            model_name='postdraft',
            name='reference',
            field=models.CharField(blank=True, max_length=1000, verbose_name='refers to'),
        ),
        migrations.AddField(
            model_name='postdraft',
            name='reference_kind',
            field=models.CharField(choices=[('reply', 'Reply'), ('like', 'Like'), ('repost', 'Share')], default='reply', max_length=10),
        ),
        migrations.AddField(
            model_name='postdraft',
            name='reference_title',
            field=models.CharField(blank=True, editable=False, max_length=200),
        ),
        migrations.AddField(
            model_name='postdraft',
            name='series',
            field=models.ForeignKey(editable=False, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to='chapisho.series'),
        ),
        migrations.AddField(
            model_name='postdraft',
            name='share_description',
            field=models.CharField(blank=True, max_length=300, verbose_name='description when shared'),
        ),
        migrations.AddField(
            model_name='postdraft',
            name='share_title',
            field=models.CharField(blank=True, max_length=250, verbose_name='title when shared'),
        ),
        migrations.AddField(
            model_name='postdraft',
            name='shares_on_mastodon',
            field=models.BooleanField(editable=False, null=True),
        ),
        migrations.AddField(
            model_name='postdraft',
            name='slug',
            field=models.SlugField(blank=True, max_length=100, verbose_name='address'),
        ),
        migrations.AddField(
            model_name='postdraft',
            name='tags',
            field=models.ManyToManyField(blank=True, related_name='+', to='chapisho.tag'),
        ),
    ]
