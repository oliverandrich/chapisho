# SPDX-License-Identifier: AGPL-3.0-or-later
"""The URLs of a site's own domains. HostMiddleware selects them; urls.py serves the studio."""

from django.urls import path

from chapisho import blog, preview
from chapisho.urls import static_urlpatterns

handler404 = blog.not_found

urlpatterns = [
    path("", blog.home, name="home"),
    path("page/<int:number>/", blog.home, name="home_page"),
    path("tag/<slug:slug>/", blog.tag, name="tag"),
    path("tag/<slug:slug>/page/<int:number>/", blog.tag, name="tag_page"),
    path("archive/", blog.archive, name="archive"),
    path("archive/page/<int:number>/", blog.archive, name="archive_page"),
    path("preview/<str:token>/", preview.preview, name="preview"),
    path("<slug:address>/", blog.entry, name="entry"),
    *static_urlpatterns,
]
