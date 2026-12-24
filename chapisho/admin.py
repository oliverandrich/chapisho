# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every admin derives from Unfold's ModelAdmin, the ones of other packages included.

Unfold leaves any other ModelAdmin unstyled.
"""

from django.contrib import admin
from django.contrib.auth.admin import GroupAdmin, UserAdmin
from django.contrib.auth.models import Group
from django_periodic_tasks.admin import ScheduledTaskAdmin, TaskExecutionAdmin
from django_periodic_tasks.models import ScheduledTask, TaskExecution
from django_tasks_db.admin import DBTaskResultAdmin
from django_tasks_db.models import DBTaskResult
from unfold.admin import ModelAdmin
from unfold.forms import AdminPasswordChangeForm, UserChangeForm

from chapisho.models import User

# These packages precede the project in INSTALLED_APPS, so their admins are registered by now.
admin.site.unregister([Group, ScheduledTask, TaskExecution, DBTaskResult])


@admin.register(User)
class AccountAdmin(UserAdmin, ModelAdmin):
    form = UserChangeForm
    change_password_form = AdminPasswordChangeForm

    def has_add_permission(self, request) -> bool:
        # Accounts join through an invitation, which gives them a passkey; see /invitations/.
        return False


@admin.register(Group)
class UnfoldGroupAdmin(GroupAdmin, ModelAdmin):
    pass


@admin.register(ScheduledTask)
class UnfoldScheduledTaskAdmin(ScheduledTaskAdmin, ModelAdmin):
    pass


@admin.register(TaskExecution)
class UnfoldTaskExecutionAdmin(TaskExecutionAdmin, ModelAdmin):
    pass


@admin.register(DBTaskResult)
class UnfoldTaskResultAdmin(DBTaskResultAdmin, ModelAdmin):
    pass
