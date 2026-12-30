# SPDX-License-Identifier: AGPL-3.0-or-later
from typing import override

from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from chapisho.models import Domain, Folder, Image, Membership, Page, Post, Site, Tag, User


@admin.register(User)
class AccountAdmin(UserAdmin):
    def has_add_permission(self, request) -> bool:
        # Accounts join through an invitation, which gives them a passkey; see team.py.
        return False


@admin.register(Site)
class SiteAdmin(admin.ModelAdmin):
    list_display = ("name", "slug", "language")
    # The studio offers the images of the site alone, and shows or explains the other choices.
    exclude = (
        *("description", "picture", "start_page", "ai_bots", "ai_assistants"),
        *("card_style", "card_palette", "card_label", "card_photo", "card_background"),
    )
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


class FixedSiteAdmin(admin.ModelAdmin):
    """For what keeps its site, since its posts or images belong to that site too."""

    @override
    def get_form(self, request, obj=None, change=False, **kwargs):
        form = super().get_form(request, obj, change, **kwargs)

        # Without the permission to change, Django leaves every field out of the form.
        if obj and "site" in form.base_fields:
            # Not a read-only field: Django skips the constraints that name one.
            # A taken name would then answer with a 500.
            field = form.base_fields["site"]
            field.disabled = True
            field.widget.can_add_related = False

        return form


@admin.register(Tag)
class TagAdmin(FixedSiteAdmin):
    list_display = ("name", "slug", "site")
    # Its editor is in the studio.
    exclude = ("description",)
    list_filter = ("site",)


# The studio writes the content and publishes it. A change here would skip its checks.
@admin.register(Post, Page)
class EntryAdmin(admin.ModelAdmin):
    list_display = ("__str__", "site", "author", "status", "published_at", "trashed_at")
    list_filter = ("site", "status")
    search_fields = ("title",)

    def get_queryset(self, request):
        return self.model.everything.all()

    def has_add_permission(self, request) -> bool:
        return False

    def has_change_permission(self, request, obj=None) -> bool:
        return False


@admin.register(Folder)
class FolderAdmin(FixedSiteAdmin):
    list_display = ("name", "site")
    list_filter = ("site",)


@admin.register(Image)
class ImageAdmin(admin.ModelAdmin):
    list_display = ("name", "site", "uploaded_by", "created_at")
    list_filter = ("site",)

    def has_add_permission(self, request) -> bool:
        # An upload here would keep the metadata of the photo.
        return False

    def has_change_permission(self, request, obj=None) -> bool:
        return False
