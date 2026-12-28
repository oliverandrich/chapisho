# SPDX-License-Identifier: AGPL-3.0-or-later
"""Exceptions from the Content Security Policy of the settings, for single pages."""

from collections.abc import Iterable

from django.conf import settings
from django.http import HttpRequest, HttpResponse
from django.views.decorators.csp import csp_override, csp_report_only_override


def allow_frames(
    request: HttpRequest, response: HttpResponse, sources: Iterable[str]
) -> HttpResponse:
    """Let the page load frames from `sources` as well."""

    # DEBUG sets the second one, and production the first.
    for override, policy in (
        (csp_override, settings.SECURE_CSP),
        (csp_report_only_override, settings.SECURE_CSP_REPORT_ONLY),
    ):
        if policy:
            allowed = policy | {"frame-src": [*policy["frame-src"], *sources]}
            response = override(allowed)(lambda _request, shown=response: shown)(request)

    return response
