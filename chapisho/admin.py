# SPDX-License-Identifier: AGPL-3.0-or-later
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from chapisho.models import User


@admin.register(User)
class AccountAdmin(UserAdmin):
    def has_add_permission(self, request) -> bool:
        # Accounts join through an invitation, which gives them a passkey; see /invitations/.
        return False
