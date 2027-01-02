# SPDX-License-Identifier: AGPL-3.0-or-later
# URL Configuration
# https://docs.djangoproject.com/en/6.1/topics/http/urls/

import re
from urllib.parse import urlsplit

from django.conf import settings
from django.conf.urls.static import static
from django.urls import URLPattern, include, path, re_path
from django.views.generic import RedirectView, TemplateView

from chapisho import (
    administration,
    bookmarks,
    embeds,
    folders,
    history,
    connections,
    images,
    importing,
    media,
    moderation,
    profile,
    preview,
    overview,
    publishing,
    series,
    site_themes,
    studio,
    tags,
    team,
    theme_uploads,
    trash,
    writing,
)
from chapisho.middleware import STUDIO_PATH
from chapisho.models import Entry, Page, Post
from chapisho.views import closed, favicon, serve_static, studio_robots


def entry_urlpatterns(model: type[Entry]) -> list[URLPattern]:
    """The routes that posts and pages share. Their names end with the kind."""

    kind, kwargs = model._meta.model_name, {"model": model}
    return [
        path("", writing.listing, kwargs, name=f"{kind}s"),
        path("selected/", publishing.change_entries, kwargs, name=f"change_{kind}s"),
        path("new/", writing.new_entry, kwargs, name=f"new_{kind}"),
        path("<int:pk>/", writing.edit, kwargs, name=f"edit_{kind}"),
        path("<int:pk>/save/", writing.save, kwargs, name=f"save_{kind}"),
        path("<int:pk>/lock/", writing.lock, kwargs, name=f"lock_{kind}"),
        path("<int:pk>/locked/", writing.show_locked, kwargs, name=f"locked_{kind}"),
        path("<int:pk>/take/", writing.take, kwargs, name=f"take_{kind}"),
        path("<int:pk>/change/", publishing.change_entry, kwargs, name=f"change_{kind}"),
        path("<int:pk>/card/", writing.show_card, kwargs, name=f"card_{kind}"),
        path("<int:pk>/preview/", preview.open_preview, kwargs, name=f"preview_{kind}"),
        path("<int:pk>/versions/", history.show_versions, kwargs, name=f"versions_{kind}"),
        path(
            "<int:pk>/versions/<int:version_pk>/",
            history.show_versions,
            kwargs,
            name=f"version_{kind}",
        ),
        path(
            "<int:pk>/versions/<int:version_pk>/delete/",
            history.delete_version,
            kwargs,
            name=f"delete_version_{kind}",
        ),
        path(
            "<int:pk>/versions/<int:version_pk>/restore/",
            history.restore_version,
            kwargs,
            name=f"restore_version_{kind}",
        ),
        path("<int:pk>/discard/", history.discard_changes, kwargs, name=f"discard_{kind}"),
    ]


# Everything about one site. Each of these views gets its address as `site`.
site_urlpatterns = [
    path("", overview.overview, name="site"),
    path("trash/", trash.show_trash, name="trash"),
    path("trash/selected/", trash.change_trash, name="change_trash"),
    path("delete/", studio.delete_site, name="delete_site"),
    path("settings/", studio.site_settings, name="site_settings"),
    path("settings/icon/", studio.change_icon, name="change_icon"),
    path("settings/icon/remove/", studio.remove_icon, name="remove_icon"),
    path("settings/access/", studio.access_settings, name="access_settings"),
    path("settings/writing/", studio.writing_settings, name="writing_settings"),
    path("settings/look/", studio.look_settings, name="look_settings"),
    path("settings/look/start/", studio.change_start_page, name="change_start_page"),
    path("settings/look/covers/", studio.change_covers, name="change_covers"),
    path("settings/look/authors/", studio.change_authors, name="change_authors"),
    path("settings/look/verification/", studio.change_verification, name="change_verification"),
    path("settings/look/frames/", studio.change_frames, name="change_frames"),
    path("settings/look/themes/<slug:name>/", studio.choose_theme, name="choose_theme"),
    path(
        "settings/look/themes/<slug:name>/preview/",
        preview.open_theme_preview,
        name="preview_theme",
    ),
    path(
        "settings/look/themes/<slug:name>/settings/",
        studio.change_theme_settings,
        name="change_theme_settings",
    ),
    path(
        "settings/look/themes/<slug:name>/images/<slug:key>/",
        studio.change_theme_image,
        name="change_theme_image",
    ),
    path(
        "settings/look/themes/<slug:name>/images/<slug:key>/remove/",
        studio.remove_theme_image,
        name="remove_theme_image",
    ),
    path(
        "settings/look/themes/<slug:name>/settings/preview/",
        preview.link_theme_preview,
        name="link_theme_preview",
    ),
    path(
        "settings/look/themes/<slug:name>/waiting/",
        preview.open_waiting_preview,
        name="preview_waiting_theme",
    ),
    path(
        "settings/look/themes/<slug:name>/take-over/",
        theme_uploads.take_over_theme,
        name="take_over_theme",
    ),
    path(
        "settings/look/themes/<slug:name>/discard/",
        theme_uploads.discard_theme,
        name="discard_theme",
    ),
    path(
        "settings/look/themes/<slug:name>/delete/", theme_uploads.delete_theme, name="delete_theme"
    ),
    path(
        "settings/look/themes/<slug:name>/download/",
        theme_uploads.download_theme,
        name="download_theme",
    ),
    path("settings/look/upload/", theme_uploads.upload_theme, name="upload_theme"),
    path("settings/preview-images/", studio.card_settings, name="card_settings"),
    path("settings/preview-images/example/", studio.preview_card, name="preview_card"),
    path("settings/menus/", studio.menu_settings, name="menu_settings"),
    path("settings/menus/<slug:place>/", studio.add_link, name="add_link"),
    path("settings/menus/<int:pk>/move/", studio.move_link, name="move_link"),
    path("settings/menus/<int:pk>/delete/", studio.delete_link, name="delete_link"),
    path("settings/ai-bots/", studio.ai_settings, name="ai_settings"),
    path("settings/mastodon/", connections.mastodon_settings, name="mastodon_settings"),
    path("settings/mastodon/callback/", connections.mastodon_callback, name="mastodon_callback"),
    path(
        "settings/mastodon/disconnect/", connections.disconnect_mastodon, name="disconnect_mastodon"
    ),
    path("settings/mastodon/default/", connections.mastodon_default, name="mastodon_default"),
    path("settings/mastodon/credit/", connections.mastodon_credit, name="mastodon_credit"),
    path("settings/bluesky/", connections.bluesky_settings, name="bluesky_settings"),
    path("posts/<int:pk>/mastodon/", connections.mastodon_preview, name="mastodon_preview"),
    path("settings/import/", importing.import_settings, name="import_settings"),
    path("settings/domains/", studio.domain_settings, name="domain_settings"),
    path("settings/domains/add/", studio.add_domain, name="add_domain"),
    path("settings/domains/<int:pk>/primary/", studio.make_primary, name="make_primary"),
    path("settings/domains/<int:pk>/delete/", studio.delete_domain, name="delete_domain"),
    path("team/", team.team, name="team"),
    path("team/<int:pk>/role/", team.change_role, name="change_role"),
    path("team/<int:pk>/remove/", team.remove_member, name="remove_member"),
    path(
        "team/invitations/<int:pk>/withdraw/", team.withdraw_invitation, name="withdraw_invitation"
    ),
    path("posts/new/link/", writing.new_link, name="new_link"),
    path("markdown/", writing.read_markdown, name="read_markdown"),
    path("embeds/", embeds.load_embed, name="load_embed"),
    path("bookmarks/", bookmarks.load_bookmark, name="load_bookmark"),
    path("diagrams/", writing.draw_diagram, name="draw_diagram"),
    path("highlights/", writing.highlight_code, name="highlight_code"),
    path("code/", writing.check_code, name="check_code"),
    path("code/frame/", writing.code_frame, name="code_frame"),
    path("images/", images.upload_image, name="upload_image"),
    path("images/<int:pk>/", images.image_data, name="image"),
    path("media/", media.media, name="media"),
    path("media/<int:pk>/", media.edit_image, name="edit_image"),
    path("media/choose/", media.choose_images, name="choose_images"),
    path("media/trash/", media.trash_images, name="trash_images"),
    path("media/view/", media.choose_view, name="media_view"),
    path("media/move/", folders.move_images, name="move_images"),
    path("media/folders/", folders.create_folder, name="create_folder"),
    path("media/folders/<int:pk>/rename/", folders.rename_folder, name="rename_folder"),
    path("media/folders/<int:pk>/delete/", folders.delete_folder, name="delete_folder"),
    path("mentions/", moderation.mentions, name="mentions"),
    path("mentions/selected/", moderation.change_mentions, name="change_mentions"),
    path("mentions/<int:pk>/", moderation.change_mention, name="change_mention"),
    path("mentions/<int:pk>/answer/", moderation.answer_mention, name="answer_mention"),
    path("mentions/<int:pk>/answer/count/", moderation.count_answer, name="count_answer"),
    path("mentions/checked/", moderation.decided_mentions, name="decided_mentions"),
    path("mentions/blocked/", moderation.blocked_hosts, name="blocked_hosts"),
    path("mentions/blocked/<int:pk>/", moderation.lift_block, name="lift_block"),
    path("tags/", tags.tags, name="tags"),
    path("tags/selected/", tags.delete_tags, name="delete_tags"),
    path("tags/<int:pk>/", tags.edit_tag, name="edit_tag"),
    path("series/", series.series, name="series"),
    path("series/new/", series.add_series, name="add_series"),
    path("series/selected/", series.delete_series, name="delete_series"),
    path("series/<int:pk>/", series.edit_series, name="edit_series"),
    path("series/<int:pk>/parts/<int:post_pk>/move/", series.move_part, name="move_part"),
    path("posts/", include(entry_urlpatterns(Post))),
    path("pages/", include(entry_urlpatterns(Page))),
]

# Everything below /studio/, since a blog may share the domain; see middleware.py.
studio_urlpatterns = [
    path("", studio.home, name="home"),
    # A template, so the icons carry the hashed names of the static files.
    path(
        "manifest.webmanifest",
        TemplateView.as_view(
            template_name="manifest.webmanifest", content_type="application/manifest+json"
        ),
        name="manifest",
    ),
    path("new-site/", studio.new_site, name="new_site"),
    path("sites/<slug:site>/", include(site_urlpatterns)),
    path("profile/", profile.profile, name="profile"),
    path("profile/photo/", profile.photo, name="photo"),
    path("profile/photo/delete/", profile.remove_photo, name="remove_photo"),
    path("profile/links/", profile.add_link, name="add_profile_link"),
    path("profile/links/<int:pk>/move/", profile.move_link, name="move_profile_link"),
    path("profile/links/<int:pk>/delete/", profile.delete_link, name="delete_profile_link"),
    path("join/", team.join_site, name="join"),
    # Before ithibati's own pages: there, any account could invite people without a site.
    re_path(r"^invitations/", closed),
    # Sign-in, registration, passkeys and recovery codes; see django-ithibati's docs.
    path("", include("ithibati.urls")),
    path("administration/accounts/", administration.accounts, name="accounts"),
    path("administration/accounts/<int:pk>/", administration.change_account, name="change_account"),
    path(
        "administration/accounts/<int:pk>/delete/",
        administration.delete_account,
        name="delete_account",
    ),
    path("administration/tasks/", administration.background_tasks, name="background_tasks"),
    path("administration/tasks/<int:pk>/run/", administration.run_task, name="run_task"),
    path("administration/tasks/<int:pk>/pause/", administration.pause_task, name="pause_task"),
    path("administration/tasks/<int:pk>/times/", administration.change_times, name="change_times"),
    path("administration/themes/", administration.theme_code, name="theme_code"),
    path("administration/failures/", administration.task_failures, name="task_failures"),
    path("administration/failures/delete/", administration.delete_failures, name="delete_failures"),
    path(
        "administration/failures/<uuid:pk>/delete/",
        administration.delete_failure,
        name="delete_failure",
    ),
    path("events/", include("django_pg_sse.urls")),
    # Django browser reload
    path("__reload__/", include("django_browser_reload.urls")),
]

# A blog on this domain takes the place of these; see blog_urls.py.
urlpatterns = [
    path("", RedirectView.as_view(pattern_name="home")),
    path("robots.txt", studio_robots, name="robots"),
    path("favicon.ico", favicon),
    path(STUDIO_PATH.removeprefix("/"), include(studio_urlpatterns)),
]

# Static files from the app directories in DEBUG. serve_static checks DEBUG per request and
# returns 404 without it; asgi.py serves STATIC_ROOT in production. The blogs serve them too.
static_urlpatterns = [
    path("theme/<str:version>/<path:file>", site_themes.theme_asset, name="theme_asset")
]
if not urlsplit(settings.STATIC_URL).netloc:
    prefix = re.escape(settings.STATIC_URL.lstrip("/"))
    static_urlpatterns += [re_path(rf"^{prefix}(?P<path>.*)$", serve_static)]

if settings.DEBUG:
    static_urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)

urlpatterns += static_urlpatterns
