# SPDX-License-Identifier: AGPL-3.0-or-later
# URL Configuration
# https://docs.djangoproject.com/en/6.1/topics/http/urls/

import re
from urllib.parse import urlsplit

from django.conf import settings
from django.conf.urls.static import static
from django.urls import include, path, re_path
from django.views.generic import RedirectView, TemplateView

from chapisho import (
    administration,
    bookmarks,
    embeds,
    folders,
    history,
    connections,
    images,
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
    writing,
)
from chapisho.middleware import STUDIO_PATH
from chapisho.models import Page, Post
from chapisho.views import closed, favicon, serve_static, studio_robots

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
    path("sites/<slug:site>/", overview.overview, name="site"),
    path("sites/<slug:site>/delete/", studio.delete_site, name="delete_site"),
    path("sites/<slug:site>/settings/", studio.site_settings, name="site_settings"),
    path("sites/<slug:site>/settings/icon/", studio.change_icon, name="change_icon"),
    path("sites/<slug:site>/settings/icon/remove/", studio.remove_icon, name="remove_icon"),
    path("sites/<slug:site>/settings/access/", studio.access_settings, name="access_settings"),
    path("sites/<slug:site>/settings/writing/", studio.writing_settings, name="writing_settings"),
    path("sites/<slug:site>/settings/look/", studio.look_settings, name="look_settings"),
    path(
        "sites/<slug:site>/settings/look/start/", studio.change_start_page, name="change_start_page"
    ),
    path("sites/<slug:site>/settings/look/covers/", studio.change_covers, name="change_covers"),
    path("sites/<slug:site>/settings/look/authors/", studio.change_authors, name="change_authors"),
    path(
        "sites/<slug:site>/settings/look/verification/",
        studio.change_verification,
        name="change_verification",
    ),
    path("sites/<slug:site>/settings/look/frames/", studio.change_frames, name="change_frames"),
    path(
        "sites/<slug:site>/settings/look/themes/<slug:name>/",
        studio.choose_theme,
        name="choose_theme",
    ),
    path(
        "sites/<slug:site>/settings/look/themes/<slug:name>/preview/",
        preview.open_theme_preview,
        name="preview_theme",
    ),
    path(
        "sites/<slug:site>/settings/look/themes/<slug:name>/settings/",
        studio.change_theme_settings,
        name="change_theme_settings",
    ),
    path(
        "sites/<slug:site>/settings/look/themes/<slug:name>/images/<slug:key>/",
        studio.change_theme_image,
        name="change_theme_image",
    ),
    path(
        "sites/<slug:site>/settings/look/themes/<slug:name>/images/<slug:key>/remove/",
        studio.remove_theme_image,
        name="remove_theme_image",
    ),
    path(
        "sites/<slug:site>/settings/look/themes/<slug:name>/settings/preview/",
        preview.link_theme_preview,
        name="link_theme_preview",
    ),
    path(
        "sites/<slug:site>/settings/look/themes/<slug:name>/waiting/",
        preview.open_waiting_preview,
        name="preview_waiting_theme",
    ),
    path(
        "sites/<slug:site>/settings/look/themes/<slug:name>/take-over/",
        theme_uploads.take_over_theme,
        name="take_over_theme",
    ),
    path(
        "sites/<slug:site>/settings/look/themes/<slug:name>/discard/",
        theme_uploads.discard_theme,
        name="discard_theme",
    ),
    path(
        "sites/<slug:site>/settings/look/themes/<slug:name>/delete/",
        theme_uploads.delete_theme,
        name="delete_theme",
    ),
    path(
        "sites/<slug:site>/settings/look/themes/<slug:name>/download/",
        theme_uploads.download_theme,
        name="download_theme",
    ),
    path(
        "sites/<slug:site>/settings/look/upload/", theme_uploads.upload_theme, name="upload_theme"
    ),
    path("sites/<slug:site>/settings/preview-images/", studio.card_settings, name="card_settings"),
    path(
        "sites/<slug:site>/settings/preview-images/example/",
        studio.preview_card,
        name="preview_card",
    ),
    path("sites/<slug:site>/settings/menus/", studio.menu_settings, name="menu_settings"),
    path("sites/<slug:site>/settings/menus/<slug:place>/", studio.add_link, name="add_link"),
    path("sites/<slug:site>/settings/menus/<int:pk>/move/", studio.move_link, name="move_link"),
    path(
        "sites/<slug:site>/settings/menus/<int:pk>/delete/", studio.delete_link, name="delete_link"
    ),
    path("sites/<slug:site>/settings/ai-bots/", studio.ai_settings, name="ai_settings"),
    path(
        "sites/<slug:site>/settings/mastodon/",
        connections.mastodon_settings,
        name="mastodon_settings",
    ),
    path(
        "sites/<slug:site>/settings/mastodon/callback/",
        connections.mastodon_callback,
        name="mastodon_callback",
    ),
    path(
        "sites/<slug:site>/settings/mastodon/disconnect/",
        connections.disconnect_mastodon,
        name="disconnect_mastodon",
    ),
    path(
        "sites/<slug:site>/settings/mastodon/default/",
        connections.mastodon_default,
        name="mastodon_default",
    ),
    path(
        "sites/<slug:site>/settings/mastodon/credit/",
        connections.mastodon_credit,
        name="mastodon_credit",
    ),
    path(
        "sites/<slug:site>/posts/<int:pk>/mastodon/",
        connections.mastodon_preview,
        name="mastodon_preview",
    ),
    path("sites/<slug:site>/settings/domains/", studio.domain_settings, name="domain_settings"),
    path("sites/<slug:site>/settings/domains/add/", studio.add_domain, name="add_domain"),
    path(
        "sites/<slug:site>/settings/domains/<int:pk>/primary/",
        studio.make_primary,
        name="make_primary",
    ),
    path(
        "sites/<slug:site>/settings/domains/<int:pk>/delete/",
        studio.delete_domain,
        name="delete_domain",
    ),
    path("sites/<slug:site>/team/", team.team, name="team"),
    path("sites/<slug:site>/team/<int:pk>/role/", team.change_role, name="change_role"),
    path("sites/<slug:site>/team/<int:pk>/remove/", team.remove_member, name="remove_member"),
    path(
        "sites/<slug:site>/team/invitations/<int:pk>/withdraw/",
        team.withdraw_invitation,
        name="withdraw_invitation",
    ),
    path("sites/<slug:site>/posts/", writing.listing, {"model": Post}, name="posts"),
    path(
        "sites/<slug:site>/posts/selected/",
        publishing.change_entries,
        {"model": Post},
        name="change_posts",
    ),
    path("sites/<slug:site>/posts/new/", writing.new_entry, {"model": Post}, name="new_post"),
    path("sites/<slug:site>/posts/new/link/", writing.new_link, name="new_link"),
    path("sites/<slug:site>/posts/<int:pk>/", writing.edit, {"model": Post}, name="edit_post"),
    path("sites/<slug:site>/posts/<int:pk>/save/", writing.save, {"model": Post}, name="save_post"),
    path(
        "sites/<slug:site>/posts/<int:pk>/change/",
        publishing.change_entry,
        {"model": Post},
        name="change_post",
    ),
    path(
        "sites/<slug:site>/posts/<int:pk>/card/",
        writing.show_card,
        {"model": Post},
        name="card_post",
    ),
    path(
        "sites/<slug:site>/posts/<int:pk>/preview/",
        preview.open_preview,
        {"model": Post},
        name="preview_post",
    ),
    path(
        "sites/<slug:site>/posts/<int:pk>/versions/",
        history.show_versions,
        {"model": Post},
        name="versions_post",
    ),
    path(
        "sites/<slug:site>/posts/<int:pk>/versions/<int:version_pk>/",
        history.show_versions,
        {"model": Post},
        name="version_post",
    ),
    path(
        "sites/<slug:site>/posts/<int:pk>/versions/<int:version_pk>/delete/",
        history.delete_version,
        {"model": Post},
        name="delete_version_post",
    ),
    path(
        "sites/<slug:site>/posts/<int:pk>/versions/<int:version_pk>/restore/",
        history.restore_version,
        {"model": Post},
        name="restore_version_post",
    ),
    path(
        "sites/<slug:site>/posts/<int:pk>/discard/",
        history.discard_changes,
        {"model": Post},
        name="discard_post",
    ),
    path("sites/<slug:site>/pages/", writing.listing, {"model": Page}, name="pages"),
    path(
        "sites/<slug:site>/pages/selected/",
        publishing.change_entries,
        {"model": Page},
        name="change_pages",
    ),
    path("sites/<slug:site>/pages/new/", writing.new_entry, {"model": Page}, name="new_page"),
    path("sites/<slug:site>/pages/<int:pk>/", writing.edit, {"model": Page}, name="edit_page"),
    path("sites/<slug:site>/pages/<int:pk>/save/", writing.save, {"model": Page}, name="save_page"),
    path(
        "sites/<slug:site>/pages/<int:pk>/change/",
        publishing.change_entry,
        {"model": Page},
        name="change_page",
    ),
    path(
        "sites/<slug:site>/pages/<int:pk>/card/",
        writing.show_card,
        {"model": Page},
        name="card_page",
    ),
    path(
        "sites/<slug:site>/pages/<int:pk>/preview/",
        preview.open_preview,
        {"model": Page},
        name="preview_page",
    ),
    path(
        "sites/<slug:site>/pages/<int:pk>/versions/",
        history.show_versions,
        {"model": Page},
        name="versions_page",
    ),
    path(
        "sites/<slug:site>/pages/<int:pk>/versions/<int:version_pk>/",
        history.show_versions,
        {"model": Page},
        name="version_page",
    ),
    path(
        "sites/<slug:site>/pages/<int:pk>/versions/<int:version_pk>/delete/",
        history.delete_version,
        {"model": Page},
        name="delete_version_page",
    ),
    path(
        "sites/<slug:site>/pages/<int:pk>/versions/<int:version_pk>/restore/",
        history.restore_version,
        {"model": Page},
        name="restore_version_page",
    ),
    path(
        "sites/<slug:site>/pages/<int:pk>/discard/",
        history.discard_changes,
        {"model": Page},
        name="discard_page",
    ),
    path("sites/<slug:site>/embeds/", embeds.load_embed, name="load_embed"),
    path("sites/<slug:site>/bookmarks/", bookmarks.load_bookmark, name="load_bookmark"),
    path("sites/<slug:site>/diagrams/", writing.draw_diagram, name="draw_diagram"),
    path("sites/<slug:site>/code/", writing.check_code, name="check_code"),
    path("sites/<slug:site>/code/frame/", writing.code_frame, name="code_frame"),
    path("sites/<slug:site>/images/", images.upload_image, name="upload_image"),
    path("sites/<slug:site>/images/<int:pk>/", images.image_data, name="image"),
    path("sites/<slug:site>/media/", media.media, name="media"),
    path("sites/<slug:site>/media/<int:pk>/", media.edit_image, name="edit_image"),
    path("sites/<slug:site>/media/choose/", media.choose_images, name="choose_images"),
    path("sites/<slug:site>/media/delete/", media.delete_images, name="delete_images"),
    path("sites/<slug:site>/media/view/", media.choose_view, name="media_view"),
    path("sites/<slug:site>/media/move/", folders.move_images, name="move_images"),
    path("sites/<slug:site>/media/folders/", folders.create_folder, name="create_folder"),
    path(
        "sites/<slug:site>/media/folders/<int:pk>/rename/",
        folders.rename_folder,
        name="rename_folder",
    ),
    path(
        "sites/<slug:site>/media/folders/<int:pk>/delete/",
        folders.delete_folder,
        name="delete_folder",
    ),
    path("sites/<slug:site>/mentions/", moderation.mentions, name="mentions"),
    path(
        "sites/<slug:site>/mentions/selected/", moderation.change_mentions, name="change_mentions"
    ),
    path("sites/<slug:site>/mentions/<int:pk>/", moderation.change_mention, name="change_mention"),
    path(
        "sites/<slug:site>/mentions/<int:pk>/answer/",
        moderation.answer_mention,
        name="answer_mention",
    ),
    path(
        "sites/<slug:site>/mentions/<int:pk>/answer/count/",
        moderation.count_answer,
        name="count_answer",
    ),
    path(
        "sites/<slug:site>/mentions/checked/", moderation.decided_mentions, name="decided_mentions"
    ),
    path("sites/<slug:site>/mentions/blocked/", moderation.blocked_hosts, name="blocked_hosts"),
    path("sites/<slug:site>/mentions/blocked/<int:pk>/", moderation.lift_block, name="lift_block"),
    path("sites/<slug:site>/tags/", tags.tags, name="tags"),
    path("sites/<slug:site>/tags/selected/", tags.delete_tags, name="delete_tags"),
    path("sites/<slug:site>/tags/<int:pk>/", tags.edit_tag, name="edit_tag"),
    path("sites/<slug:site>/series/", series.series, name="series"),
    path("sites/<slug:site>/series/new/", series.add_series, name="add_series"),
    path("sites/<slug:site>/series/selected/", series.delete_series, name="delete_series"),
    path("sites/<slug:site>/series/<int:pk>/", series.edit_series, name="edit_series"),
    path(
        "sites/<slug:site>/series/<int:pk>/parts/<int:post_pk>/move/",
        series.move_part,
        name="move_part",
    ),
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
    path("administration/themes/", administration.theme_plugins, name="theme_plugins"),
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
