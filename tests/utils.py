# SPDX-License-Identifier: AGPL-3.0-or-later
import os
import runpy
from unittest import mock

from django.urls import URLPattern, URLResolver, get_resolver, reverse
from environs import Env

# manage.py sets it. settings.SETTINGS_MODULE is None under the test runner's override_settings.
SETTINGS_MODULE = os.environ["DJANGO_SETTINGS_MODULE"]
# The name of the project package, such as acme_shop.
PACKAGE = SETTINGS_MODULE.rpartition(".")[0]


def evaluate_settings(**environ: str) -> dict:
    """Evaluate the settings module against `environ` alone, without reading `.env`."""

    with mock.patch.dict(os.environ, environ, clear=True), mock.patch.object(Env, "read_env"):
        return runpy.run_module(SETTINGS_MODULE)


def site_patterns(resolver: URLResolver, prefix: str = ""):
    """The studio's URL patterns that name a site."""

    for pattern in resolver.url_patterns:
        route = prefix + str(pattern.pattern)
        if isinstance(pattern, URLResolver):
            yield from site_patterns(pattern, route)
        elif isinstance(pattern, URLPattern) and "site" in pattern.pattern.converters:
            yield route, pattern


def site_urls(slug: str) -> list[tuple[str, str]]:
    """The name and the address of every studio page about the site `slug`."""

    urls = []
    for _route, pattern in site_patterns(get_resolver()):
        # The checks of the site and the role come first, so the object need not exist.
        others = dict.fromkeys(pattern.pattern.converters.keys() - {"site"}, 1)
        urls.append((pattern.name, reverse(pattern.name, kwargs={"site": slug, **others})))

    return urls
