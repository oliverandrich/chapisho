# SPDX-License-Identifier: AGPL-3.0-or-later

from django.db import migrations

SHARED = "slug, published_at, card_image_id, card_is_drawn, share_title, share_description"
OF_POSTS = (
    f"{SHARED}, reference, reference_title, reference_kind, is_unlisted, password,"
    " shares_on_mastodon, mastodon_text, series_id"
)
# What an entry has that readers have never seen.
EMPTY = (
    "slug = '', published_at = NULL, card_image_id = NULL, card_is_drawn = false,"
    " share_title = '', share_description = ''"
)
EMPTY_POST = (
    f"{EMPTY}, reference = '', reference_title = '', reference_kind = 'reply',"
    " is_unlisted = false, password = '', shares_on_mastodon = NULL, mastodon_text = '',"
    " series_id = NULL, series_position = 0"
)
UNSEEN = "updated_at IS NULL AND status <> 'published'"


def copied(kind, fields, empty):
    """The details move into the draft. Back, those of an entry that nobody has published return."""

    entry, draft = f"chapisho_{kind}", f"chapisho_{kind}draft"
    use = f"INSERT INTO chapisho_imageuse ({kind}_id, image_id, place)"
    return [
        migrations.RunSQL(
            f"UPDATE {draft} SET ({fields}) ="  # noqa: S608
            f" (SELECT {fields} FROM {entry} WHERE id = entry_id)",
            f"UPDATE {entry} SET ({fields}) ="  # noqa: S608
            f" (SELECT {fields} FROM {draft} WHERE entry_id = id) WHERE {UNSEEN}",
        ),
        # A draft shows its preview image too.
        migrations.RunSQL(
            f"{use} SELECT entry_id, card_image_id, 'working' FROM {draft}"  # noqa: S608
            " WHERE card_image_id IS NOT NULL ON CONFLICT DO NOTHING",
            # Runs before the entries get their images back.
            f"{use} SELECT entry_id, card_image_id, 'public' FROM {draft}"  # noqa: S608
            f" WHERE card_image_id IS NOT NULL AND entry_id IN"
            f" (SELECT id FROM {entry} WHERE {UNSEEN}) ON CONFLICT DO NOTHING",
        ),
        migrations.RunSQL(
            f"DELETE FROM chapisho_imageuse WHERE place = 'public' AND {kind}_id IN"  # noqa: S608
            f" (SELECT id FROM {entry} WHERE {UNSEEN})",
            migrations.RunSQL.noop,
        ),
        migrations.RunSQL(
            f"UPDATE {entry} SET {empty} WHERE {UNSEEN}",  # noqa: S608
            migrations.RunSQL.noop,
        ),
    ]


class Migration(migrations.Migration):
    # Apart from 0080, since PostgreSQL changes no table in the transaction that filled it.

    dependencies = [("chapisho", "0080_details_of_drafts")]

    operations = [
        migrations.RunSQL(
            "INSERT INTO chapisho_postdraft_tags (postdraft_id, tag_id)"
            " SELECT post_id, tag_id FROM chapisho_post_tags",
            "INSERT INTO chapisho_post_tags (post_id, tag_id)"  # noqa: S608
            " SELECT postdraft_id, tag_id FROM chapisho_postdraft_tags"
            f" JOIN chapisho_post ON chapisho_post.id = postdraft_id WHERE {UNSEEN}"
            " ON CONFLICT DO NOTHING",
        ),
        migrations.RunSQL(
            "DELETE FROM chapisho_post_tags WHERE post_id IN"  # noqa: S608
            f" (SELECT id FROM chapisho_post WHERE {UNSEEN})",
            migrations.RunSQL.noop,
        ),
        *copied("post", OF_POSTS, EMPTY_POST),
        *copied("page", SHARED, EMPTY),
    ]
