# SPDX-License-Identifier: AGPL-3.0-or-later
from typing import Any
from urllib.parse import urlsplit
from zoneinfo import available_timezones

from django.conf import global_settings, settings
from django.contrib.auth.models import AbstractUser, UserManager
from django.core.exceptions import ValidationError
from django.core.management.base import CommandError
from django.db import models
from django.db.models.functions import Lower
from django.utils.text import slugify
from django.utils.translation import gettext_lazy as _
from ithibati.models import Invitation
from ithibati.validators import AddressValidator, UsernameValidator

from chapisho.hosts import HostField, normalize_host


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


def languages() -> list[tuple[str, Any]]:
    """Every language Django knows. A blog may use one that the studio is not translated into."""

    return [(code, _(name)) for code, name in global_settings.LANGUAGES]


def time_zones() -> list[tuple[str, str]]:
    return [(name, name) for name in sorted(available_timezones())]


class SiteQuerySet(models.QuerySet):
    def visible_to(self, user):
        """The sites `user` has a role on; every site for a superadmin."""

        if not user.is_active:
            # Visitors too: AnonymousUser is inactive.
            return self.none()
        if user.is_superuser:
            return self.all()
        return self.filter(memberships__user=user)

    def free_slug(self, name: str) -> str:
        """An unused short name made from `name`, which may hold no ASCII letter at all."""

        # Shorter than the field, so a number fits behind it.
        base = slugify(name)[:40].strip("-_") or "site"
        slug, number = base, 1
        while self.filter(slug=slug).exists():
            number += 1
            slug = f"{base}-{number}"
        return slug


class Site(models.Model):
    """A blog with domains, people and content of its own."""

    name = models.CharField(_("name"), max_length=100)
    # Names the site in the studio's URLs, so it is no public address.
    slug = models.SlugField(_("short name"), unique=True)
    language = models.CharField(_("language"), max_length=15, choices=languages, default="en")
    time_zone = models.CharField(_("time zone"), max_length=64, choices=time_zones, default="UTC")
    created_at = models.DateTimeField(auto_now_add=True)

    objects = SiteQuerySet.as_manager()

    class Meta:
        ordering = ["name"]
        verbose_name = _("site")
        verbose_name_plural = _("sites")

    def __str__(self) -> str:
        return self.name


class Domain(models.Model):
    """A host name of a site. The primary one serves the blog, the others redirect to it."""

    site = models.ForeignKey(Site, on_delete=models.CASCADE, related_name="domains")
    host = HostField(
        _("domain"),
        unique=True,
        error_messages={"unique": _("This domain already belongs to a site.")},
    )
    is_primary = models.BooleanField(_("primary"), default=False)

    class Meta:
        ordering = ["-is_primary", "host"]
        verbose_name = _("domain")
        verbose_name_plural = _("domains")
        constraints = [
            models.UniqueConstraint(
                fields=["site"], condition=models.Q(is_primary=True), name="one_primary_domain"
            ),
        ]

    def __str__(self) -> str:
        return self.host

    def clean(self):
        super().clean()
        studio = normalize_host(urlsplit(settings.SITE_URL).hostname or "")
        if self.host and self.host == studio:
            raise ValidationError({"host": _("This is the domain of the studio.")})


class Membership(models.Model):
    """The role of an account on one site. Superusers need none."""

    class Role(models.TextChoices):
        ADMIN = "admin", _("Admin")
        EDITOR = "editor", _("Editor")
        AUTHOR = "author", _("Author")
        CONTRIBUTOR = "contributor", _("Contributor")

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="memberships"
    )
    site = models.ForeignKey(Site, on_delete=models.CASCADE, related_name="memberships")
    role = models.CharField(_("role"), max_length=20, choices=Role.choices)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = _("membership")
        verbose_name_plural = _("memberships")
        constraints = [
            models.UniqueConstraint(fields=["user", "site"], name="one_role_per_site"),
        ]

    def __str__(self) -> str:
        return f"{self.user}, {self.site}: {self.role}"


class SiteInvitationQuerySet(models.QuerySet):
    def usable(self):
        """The invitations nobody accepted or withdrew, and that have not expired."""

        return self.filter(invitation__in=Invitation.objects.all().usable())


class SiteInvitation(models.Model):
    """The site and the role an invitation of ithibati leads to."""

    invitation = models.OneToOneField(
        Invitation, on_delete=models.CASCADE, related_name="site_invitation"
    )
    site = models.ForeignKey(Site, on_delete=models.CASCADE, related_name="invitations")
    role = models.CharField(_("role"), max_length=20, choices=Membership.Role.choices)

    objects = SiteInvitationQuerySet.as_manager()

    class Meta:
        verbose_name = _("invitation")
        verbose_name_plural = _("invitations")

    def __str__(self) -> str:
        return f"{self.invitation}, {self.site}: {self.role}"
