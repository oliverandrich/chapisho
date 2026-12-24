# SPDX-License-Identifier: AGPL-3.0-or-later
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from chapisho.models import Domain, Membership, Site, User


@admin.register(User)
class AccountAdmin(UserAdmin):
    def has_add_permission(self, request) -> bool:
        # Accounts join through an invitation, which gives them a passkey; see /invitations/.
        return False


@admin.register(Site)
class SiteAdmin(admin.ModelAdmin):
    list_display = ("name", "slug", "language")
    prepopulated_fields = {"slug": ("name",)}  # noqa: RUF012


# Not inlines of a site: an inline form skips the constraints that name the site.
# A second primary domain would then answer with a 500.
@admin.register(Domain)
class DomainAdmin(admin.ModelAdmin):
    list_display = ("host", "site", "is_primary")
    list_filter = ("site",)


@admin.register(Membership)
class MembershipAdmin(admin.ModelAdmin):
    list_display = ("user", "site", "role")
    list_filter = ("site", "role")
