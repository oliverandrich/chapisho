# SPDX-License-Identifier: AGPL-3.0-or-later
"""Exceptions from the Content Security Policy of the settings, for single pages."""

from collections.abc import Iterable, Mapping

from django.conf import settings
from django.http import HttpRequest, HttpResponse
from django.views.decorators.csp import csp_override, csp_report_only_override


def extend(
    request: HttpRequest,
    response: HttpResponse,
    additions: Mapping[str, Iterable[str]],
    instead: Mapping[str, Iterable[str]] | None = None,
) -> HttpResponse:
    """Let the page load from more sources, by the directive that admits them.

    Those of `instead` take the place of what the settings admit.
    """

    # DEBUG sets the second one, and production the first.
    for override, policy in (
        (csp_override, settings.SECURE_CSP),
        (csp_report_only_override, settings.SECURE_CSP_REPORT_ONLY),
    ):
        if policy:
            present = policy | (instead or {})
            added = {name: [*present.get(name, ()), *more] for name, more in additions.items()}
            response = override(present | added)(lambda _request, shown=response: shown)(request)

    return response


def allow_frames(
    request: HttpRequest, response: HttpResponse, sources: Iterable[str]
) -> HttpResponse:
    """Let the page load frames from `sources` as well."""

    return extend(request, response, {"frame-src": sources})
