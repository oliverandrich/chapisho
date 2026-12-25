# SPDX-License-Identifier: AGPL-3.0-or-later
"""The URLs of a site's own domains. HostMiddleware selects them; urls.py serves the studio."""

from django.urls import path

from chapisho import blog, preview
from chapisho.urls import static_urlpatterns

urlpatterns = [
    path("", blog.home, name="home"),
    path("preview/<str:token>/", preview.preview, name="preview"),
    *static_urlpatterns,
]
