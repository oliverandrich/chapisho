# SPDX-License-Identifier: AGPL-3.0-or-later
from django.conf import settings
from django.contrib.auth.models import AbstractUser, UserManager
from django.core.exceptions import ValidationError
from django.core.management.base import CommandError
from django.db import models
from django.db.models.functions import Lower
from django.utils.translation import gettext_lazy as _
from ithibati.validators import AddressValidator, UsernameValidator


class AccountManager(UserManager):
    def create_superuser(self, *args, **kwargs):
        # createsuperuser would make an account without a passkey, which never signs in.
        # A CommandError, so the command prints the message instead of a traceback.
        raise CommandError(
            "Accounts sign in with passkeys. Run `manage.py claim` for the first administrator."
        )


class User(AbstractUser):
    """The account model. It exists before the first migration, so it can gain fields later."""

    # Both fields are nullable, so one migration serves every mode and the other stays empty.
    username = models.CharField(
        _("username"),
        max_length=30,
        unique=True,
        null=True,
        blank=True,
        validators=[UsernameValidator()],
        error_messages={"unique": _("A user with that username already exists.")},
    )
    email = models.EmailField(
        _("email address"),
        unique=True,
        null=True,
        blank=True,
        validators=[AddressValidator()],
        error_messages={"unique": _("A user with that email address already exists.")},
    )

    # Django keeps USERNAME_FIELD out of migrations, so the setting needs none.
    USERNAME_FIELD = "email" if settings.ACCOUNT_IDENTITY == "email" else "username"
    EMAIL_FIELD = "email"
    REQUIRED_FIELDS = []

    objects = AccountManager()

    class Meta(AbstractUser.Meta):
        constraints = [
            # One account per address, whatever its case: logins by email must find exactly one.
            models.UniqueConstraint(
                Lower("email"), condition=~models.Q(email=""), name="user_email_unique"
            ),
        ]

    @classmethod
    def normalize_username(cls, username):
        # Identifiers are stored in lower case, so "Ada" and "ada" are one account.
        username = super().normalize_username(username)
        if not isinstance(username, str):
            return username
        return username.strip().lower() or None

    def clean(self):
        super().clean()
        # AbstractUser.clean() turns a missing address into "", which a second account repeats.
        self.email = self.normalize_username(self.email)
        if not self.get_username():
            # An account without it cannot sign in, and ithibati.E002 stops the next migrate.
            raise ValidationError({self.USERNAME_FIELD: _("This field is required.")})

    def save(self, *args, **kwargs):
        self.username = self.normalize_username(self.username)
        self.email = self.normalize_username(self.email)
        super().save(*args, **kwargs)
