# SPDX-License-Identifier: AGPL-3.0-or-later
"""The admin site: ithibati's passkey sign-in with Unfold's pages. apps.AdminConfig loads it."""

from functools import wraps
from typing import override

from django.conf import settings
from django.views.decorators.csp import csp_override, csp_report_only_override
from ithibati.admin import AdminSite as PasskeyAdminSite
from unfold.sites import UnfoldAdminSite


# PasskeyAdminSite first: its login() and has_permission() must win over Unfold's.
class AdminSite(PasskeyAdminSite, UnfoldAdminSite):
    @override
    def admin_view(self, view, cacheable=False):
        """Admin views get ADMIN_CONTENT_SECURITY_POLICY; the site keeps the strict policy."""
        admin_view = super().admin_view(view, cacheable)

        @wraps(admin_view)
        def with_admin_policy(request, *args, **kwargs):
            # Only the header the settings turn on: DEBUG reports violations, production enforces.
            policy = settings.ADMIN_CONTENT_SECURITY_POLICY
            enforced = csp_override(policy if settings.SECURE_CSP else {})
            reported = csp_report_only_override(policy if settings.SECURE_CSP_REPORT_ONLY else {})
            return enforced(reported(admin_view))(request, *args, **kwargs)

        return with_admin_policy
