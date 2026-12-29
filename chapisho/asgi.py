# SPDX-License-Identifier: AGPL-3.0-or-later
"""ASGI config

It exposes the ASGI callable as a module-level variable named ``application``.

For more information on this file, see
https://docs.djangoproject.com/en/4.1/howto/deployment/asgi/
"""

import os
from inspect import markcoroutinefunction

from django.conf import settings
from django.core.asgi import get_asgi_application
from django_static_bundle.asgi import wrap
from granian.utils.proxies import wrap_asgi_with_proxy_headers

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "chapisho.settings")

# REMOTE_ADDR then names the reader instead of the proxy.
django = wrap_asgi_with_proxy_headers(
    get_asgi_application(), trusted_hosts=settings.TRUSTED_PROXIES
)

# servestatic takes a function without this mark for an application of ASGI 2.
application = wrap(markcoroutinefunction(django), media=True)
