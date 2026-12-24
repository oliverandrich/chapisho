# SPDX-License-Identifier: AGPL-3.0-or-later
# URL Configuration
# https://docs.djangoproject.com/en/6.1/topics/http/urls/

import re
from urllib.parse import urlsplit

from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path, re_path

from chapisho import studio
from chapisho.views import serve_static

urlpatterns = [
    path("", studio.home, name="home"),
    path("sites/<slug:site>/", studio.overview, name="site"),
    # Sign-in, invitations, passkeys and recovery codes; see django-ithibati's docs.
    path("", include("ithibati.urls")),
    # Admin area
    path("admin/", admin.site.urls),
    path("events/", include("django_pg_sse.urls")),
    # Django browser reload
    path("__reload__/", include("django_browser_reload.urls")),
]

# Static files from the app directories in DEBUG. serve_static checks DEBUG per request and
# returns 404 without it; asgi.py serves STATIC_ROOT in production. The blogs serve them too.
static_urlpatterns = []
if not urlsplit(settings.STATIC_URL).netloc:
    prefix = re.escape(settings.STATIC_URL.lstrip("/"))
    static_urlpatterns += [re_path(rf"^{prefix}(?P<path>.*)$", serve_static)]

if settings.DEBUG:
    static_urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)

urlpatterns += static_urlpatterns
