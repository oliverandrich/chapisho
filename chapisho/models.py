# SPDX-License-Identifier: AGPL-3.0-or-later
import secrets
import unicodedata
from collections.abc import Callable, Iterable, Mapping
from datetime import datetime, timedelta
from functools import reduce
from operator import or_
from pathlib import Path
from typing import Any, cast
from uuid import uuid4
from zoneinfo import available_timezones

from django.conf import global_settings, settings
from django.contrib.auth.models import AbstractUser, UserManager
from django.contrib.postgres.indexes import GinIndex, OpClass
from django.contrib.postgres.search import SearchVectorField
from django.core.exceptions import ValidationError
from django.core.management.base import CommandError
from django.core.validators import RegexValidator
from django.db import models, transaction
from django.db.models.functions import Coalesce, Lower, Upper
from django.dispatch import Signal
from django.utils import timezone
from django.utils.safestring import SafeString
from django.utils.text import slugify
from django.utils.translation import get_language, gettext, pgettext_lazy
from django.utils.translation import gettext_lazy as _
from ithibati.models import Invitation
from ithibati.validators import AddressValidator, UsernameValidator
from pictures.models import Picture, PictureField, PictureFieldFile

from chapisho import social
from chapisho.content import (
    COVER_TEXT_LENGTH,
    excerpt,
    host_name,
    image_ids,
    is_empty,
    placed_image_ids,
    plain_text,
    render_description,
    search_text,
    with_cover,
)
from chapisho.hosts import HostField
from chapisho.search_index import vector_of

GERMAN_LETTERS = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue"})


def make_slug(text: str, fallback: str, language: str) -> str:
    """An address made from `text`, which may hold no ASCII letter at all."""

    if language.partition("-")[0] == "de":
        # Other languages write the same letters, but do not spell them out like this.
        text = unicodedata.normalize("NFC", text).lower().translate(GERMAN_LETTERS)

    # slugify() drops the ß, which has no decomposition. The cut leaves room for a number.
    return slugify(text.replace("ß", "ss"))[:80].strip("-_") or fallback


# How many characters the address of an entry or a tag may have.
SLUG_LENGTH = 100


def number_until_free(base: str, is_taken: Callable[[str], bool]) -> str:
    """`base`, or `base` with the first number that is not taken."""

    slug, number = base, 1
    while is_taken(slug):
        number += 1
        ending = f"-{number}"
        slug = base[: SLUG_LENGTH - len(ending)] + ending
    return slug


# Without 0, 1, l and o, which look like others.
CODE_CHARACTERS = "abcdefghijkmnpqrstuvwxyz23456789"
CODE_LENGTH = 4
# For the address of an unlisted post, which nobody may find by trying.
SECRET_LENGTH = 16


def make_code(length: int = CODE_LENGTH) -> str:
    """A random code. It holds a digit, so it is never a word, such as the address of a page."""

    while True:
        code = "".join(secrets.choice(CODE_CHARACTERS) for _ in range(length))
        if any(character.isdigit() for character in code):
            return code


class AccountManager(UserManager):
    def create_superuser(self, *args, **kwargs):
        # createsuperuser would make an account without a passkey, which never signs in.
        # A CommandError, so the command prints the message instead of a traceback.
        raise CommandError(
            "Accounts sign in with passkeys. Run `chapisho claim` for the first administrator."
        )


def photo_path(user: User, name: str) -> str:
    """A path that cannot be guessed and tells nothing about the person."""

    return f"people/{secrets.token_urlsafe(16)}.jpg"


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

    NAME_LENGTH = 80
    BIO_LENGTH = 200

    # What a blog may show. The username is the login, and an address in the other mode.
    name = models.CharField(_("name"), max_length=NAME_LENGTH, blank=True)
    bio = models.CharField(_("about the person"), max_length=BIO_LENGTH, blank=True)
    # Of the person's page on each blog. No blog has one without it.
    slug = models.SlugField(
        _("address of the page"), max_length=SLUG_LENGTH, unique=True, null=True, blank=True
    )
    # photo.py crops it to a square.
    photo = models.FileField(_("photo"), upload_to=photo_path, blank=True)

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

    @property
    def display_name(self) -> str:
        """What the studio calls the person. A blog shows `name` alone."""

        return self.name or self.get_username()

    @property
    def unique_name(self) -> str:
        """For a place where two people of the same name could be mixed up."""

        username = self.get_username()
        return f"{self.name} ({username})" if self.name else username

    def is_taken(self, slug: str) -> bool:
        """Whether the page of another person has or had this address."""

        former = AuthorAddress.objects.exclude(user=self.pk)
        others = User.objects.exclude(pk=self.pk)
        return others.filter(slug=slug).exists() or former.filter(slug=slug).exists()

    def free_slug(self) -> str:
        """A slug made from the name, never from the username."""

        base = make_slug(self.name, "author", get_language() or "")
        return number_until_free(base, self.is_taken)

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


class AuthorAddress(models.Model):
    """A former address of a person's pages. It redirects and never goes to somebody else."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="addresses")
    slug = models.SlugField(max_length=SLUG_LENGTH, unique=True)

    def __str__(self) -> str:
        return self.slug


class ProfileLink(models.Model):
    """A link to a person elsewhere, such as at Mastodon."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="links")
    position = models.PositiveIntegerField(default=0)
    url = models.CharField(_("address"), max_length=500)
    # The key in social.SERVICES, for the icon.
    service = models.CharField(_("service"), max_length=20)

    class Meta:
        ordering = ["position", "pk"]
        verbose_name = _("link of a person")
        verbose_name_plural = _("links of people")

    def __str__(self) -> str:
        return social.title(self.service, self.url)

    @property
    def icon(self) -> str:
        return social.icon(self.service)

    @property
    def handle(self) -> str:
        return social.handle(self.url) if self.service == "mastodon" else ""


def languages() -> list[tuple[str, Any]]:
    """Every language Django knows. A blog may use one that the studio is not translated into."""

    return [(code, _(name)) for code, name in global_settings.LANGUAGES]


def time_zones() -> list[tuple[str, str]]:
    return [(name, name) for name in sorted(available_timezones())]


# Sent with the keys of the `sites` whose readers should see something else.
pages_outdated = Signal()


class SiteQuerySet(models.QuerySet):
    def renew_pages(self) -> None:
        """Drop the finished pages that page_cache.py keeps of these sites."""

        self.update(pages_version=uuid4())
        self.report()

    def renew_lists(self) -> None:
        """Drop the lists and feeds alone, and keep the pages of the posts."""

        self.update(lists_version=uuid4())
        self.report()

    def report(self) -> None:
        pages_outdated.send(sender=self.model, sites=list(self.values_list("pk", flat=True)))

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


class Described(models.Model):
    """What has a description with bold words and links, in the JSON of the editor."""

    description = models.JSONField(_("description"), default=dict, blank=True)

    class Meta:
        abstract = True

    @property
    def description_html(self) -> SafeString:
        return render_description(self.description)

    @property
    def description_text(self) -> str:
        return " ".join(plain_text(self.description_html).split())


def icon_path(site: Site, name: str) -> str:
    """A new path each time, since browsers keep an icon for long."""

    return f"sites/{secrets.token_urlsafe(16)}.png"


class Site(Described):
    """A blog with domains, people and content of its own."""

    # Two of the sizes in site_icon.py, in pixels.
    SMALL_ICON = 64
    MEDIUM_ICON = 192

    class AIBots(models.TextChoices):
        IGNORE = "ignore", _("Ignore")
        # The editor has blocks too, which are another word in other languages.
        BLOCK = "block", pgettext_lazy("choice about AI bots", "Block")
        SUPPORT = "support", _("Support")

    # cards.py draws them.
    class CardStyle(models.TextChoices):
        LINES = "lines", pgettext_lazy("style of an image", "Lines")
        GRADIENT = "gradient", pgettext_lazy("style of an image", "Gradient")
        SHAPES = "shapes", pgettext_lazy("style of an image", "Shapes")
        BACKGROUND = "background", _("Your own image")

    class CardPalette(models.TextChoices):
        PINK = "pink", _("Pink")
        RED = "red", _("Red")
        ORANGE = "orange", _("Orange")
        GREEN = "green", _("Green")
        TEAL = "teal", _("Teal")
        BLUE = "blue", _("Blue")
        VIOLET = "violet", _("Violet")
        GREY = "grey", _("Grey")

    name = models.CharField(_("name"), max_length=100)
    copyright = models.CharField(
        _("copyright"),
        max_length=200,
        blank=True,
        help_text=_("Stands after the © at the end of each page. If empty, the name stands there."),
    )
    # Names the site in the studio's URLs, so it is no public address.
    slug = models.SlugField(_("short name"), unique=True)
    # site_icon.py makes it a square.
    icon = models.FileField(_("icon"), upload_to=icon_path, blank=True)
    # In pixels. None belongs to an icon from before the smaller sizes, a single file.
    icon_side = models.PositiveSmallIntegerField(null=True, editable=False)
    # Without one, the blog starts with the latest posts, as it does while nobody can open the page.
    start_page = models.ForeignKey(
        "Page",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        verbose_name=_("start page"),
        help_text=_("With a page here, the posts are at /blog/."),
    )
    language = models.CharField(_("language"), max_length=15, choices=languages, default="en")
    time_zone = models.CharField(_("time zone"), max_length=64, choices=time_zones, default="UTC")
    ai_bots = models.CharField(
        _("AI bots"), max_length=10, choices=AIBots.choices, default=AIBots.IGNORE
    )
    # An exception to BLOCK. The other choices admit assistants anyway.
    ai_assistants = models.BooleanField(
        _("Let AI assistants read a page when somebody asks them to"),
        default=False,
        help_text=_("Such as when somebody gives ChatGPT a link to your blog."),
    )
    # The images that other sites show with a link.
    card_style = models.CharField(
        _("style"), max_length=20, choices=CardStyle.choices, default=CardStyle.LINES
    )
    card_palette = models.CharField(
        _("colour"), max_length=20, choices=CardPalette.choices, default=CardPalette.PINK
    )
    card_label = models.BooleanField(_("Show the name of the site above the title"), default=True)
    card_photo = models.BooleanField(
        _("Show the photo of the author"),
        default=False,
        help_text=_("People upload it in their account. Without one, the corner stays empty."),
    )
    # It stays when somebody tries another style.
    card_background = models.ForeignKey(
        "Image",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        verbose_name=_("background"),
    )
    # Turning it off hides them and keeps those of the entries.
    shows_covers = models.BooleanField(
        _("Cover images for articles and pages"),
        default=False,
        help_text=_("The editor then has a place for one above the title."),
    )
    shows_authors = models.BooleanField(
        _("Show the author below each post"),
        default=False,
        help_text=_(
            "With the name, photo and links of the profile."
            " A person without a name there is left out."
        ),
    )
    verifies_authors = models.BooleanField(
        _("Authors may verify the blog as their website"),
        default=True,
        help_text=_(
            "Mastodon then marks it with a check in their profile. The start page holds an"
            " invisible link to the account of everybody in the team who has a public post."
        ),
    )
    requires_alt_texts = models.BooleanField(
        _("Images need an alt text"),
        default=True,
        help_text=_(
            "Posts and pages can only be published once each of their images has a description."
        ),
    )
    frames_wait = models.BooleanField(
        _("Load the content of other sites only after a click"),
        default=True,
        help_text=_(
            "Such as music, charts and maps. Otherwise their provider learns the IP address of"
            " everybody who reads the post, and your privacy policy should mention it."
            " Videos from YouTube and PeerTube always wait for a click."
        ),
    )
    # A hash from make_password(), or empty.
    password = models.CharField(max_length=128, blank=True, editable=False)
    # The name of a folder, chosen in the studio, which offers the installed ones.
    theme = models.CharField(max_length=50, default="default", editable=False)
    # The values of the settings that each theme declares, by the name of the theme.
    theme_settings = models.JSONField(default=dict, blank=True, editable=False)
    # The version of an uploaded theme that a preview shows. The database does not hold it.
    theme_version = ""
    # The first failure of the theme since somebody chose it.
    theme_error = models.CharField(max_length=500, blank=True, editable=False)
    # They name the state of all pages, and that of the lists and feeds. Random ones, since save()
    # may write an older number back.
    pages_version = models.UUIDField(default=uuid4, editable=False)
    lists_version = models.UUIDField(default=uuid4, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    objects = SiteQuerySet.as_manager()

    class Meta:
        ordering = ["name"]
        verbose_name = _("site")
        verbose_name_plural = _("sites")

    def __str__(self) -> str:
        return self.name

    def icon_name(self, side: int) -> str:
        """The file with one of the smaller sizes, which site_icon.py stores beside the icon."""

        name = str(self.icon)
        return f"{name.removesuffix('.png')}-{side}.png" if self.icon_side else name

    def icon_image(self, side: int) -> dict[str, Any]:
        """The icon in one of the smaller sizes, or as large as it is."""

        width = min(side, self.icon_side) if self.icon_side else self.MEDIUM_ICON
        return {
            "src": self.icon.storage.url(self.icon_name(side)),
            "width": width,
            "height": width,
        }

    @property
    def small_icon_url(self) -> str:
        return self.icon_image(self.SMALL_ICON)["src"]

    @property
    def uses_background(self) -> bool:
        return self.card_style == self.CardStyle.BACKGROUND

    @property
    def primary_domain(self) -> Domain | None:
        return Domain.objects.filter(site=self, is_primary=True).first()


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


class MastodonAccount(models.Model):
    """The account on Mastodon that belongs to a blog. mastodon.py connects it."""

    site = models.OneToOneField(Site, on_delete=models.CASCADE, related_name="mastodon")
    server = HostField()
    username = models.TextField()
    url = models.TextField()
    # encryption.py reads the last two.
    client_id = models.TextField()
    client_secret = models.TextField()
    token = models.TextField()
    connected_at = models.DateTimeField(auto_now_add=True)
    # What the form of a new post proposes.
    shares_by_default = models.BooleanField(_("Share new posts"), default=True)
    # The number of the last notification that reactions.py has read.
    notified_id = models.TextField(blank=True)
    # Whether the server refused the last question for them.
    is_refused = models.BooleanField(default=False)

    class Meta:
        verbose_name = _("Mastodon account")
        verbose_name_plural = _("Mastodon accounts")

    def __str__(self) -> str:
        """The handle, also for fediverse:creator."""

        return f"@{self.username}@{self.server}"

    def statuses(self) -> models.QuerySet[MastodonStatus]:
        """Those of this account, without those of a former one of the blog."""

        return MastodonStatus.objects.filter(
            site=self.site_id, server=self.server, username=self.username
        )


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


class Tag(Described):
    """A subject of posts on one site."""

    NAME_LENGTH = 60

    site = models.ForeignKey(Site, on_delete=models.CASCADE, related_name="tags")
    name = models.CharField(
        _("name"),
        max_length=NAME_LENGTH,
        # The studio separates tags with commas.
        validators=[RegexValidator(",", _("A tag has no comma."), inverse_match=True)],
    )
    slug = models.SlugField(_("address"), max_length=SLUG_LENGTH)

    class Meta:
        ordering = ["name"]
        verbose_name = _("tag")
        verbose_name_plural = _("tags")
        constraints = [
            models.UniqueConstraint(
                "site",
                Lower("name"),
                name="one_tag_per_name",
                violation_error_message=_("Another tag has this name."),
            ),
            models.UniqueConstraint(fields=["site", "slug"], name="one_tag_per_address"),
        ]

    def __str__(self) -> str:
        return self.name


class Series(Described):
    """Posts of one site that belong together, in an order of their own."""

    NAME_LENGTH = 100

    site = models.ForeignKey(Site, on_delete=models.CASCADE, related_name="series")
    name = models.CharField(_("name"), max_length=NAME_LENGTH)
    slug = models.SlugField(_("address"), max_length=SLUG_LENGTH)
    # Unless the text of a post holds the box itself.
    shows_box = models.BooleanField(_("Show the box at the end of each post"), default=True)

    class Meta:
        ordering = ["name"]
        verbose_name = _("series")
        verbose_name_plural = _("series")
        constraints = [
            models.UniqueConstraint(
                "site",
                Lower("name"),
                name="one_series_per_name",
                violation_error_message=_("Another series has this name."),
            ),
            models.UniqueConstraint(fields=["site", "slug"], name="one_series_per_address"),
        ]

    def __str__(self) -> str:
        return self.name


def unused_slug(model: type[Tag | Series], site: Site, name: str) -> str:
    base = make_slug(name, model._meta.model_name or "", site.language)
    found = model.objects.filter(site=site, slug__startswith=base)
    taken = set(found.values_list("slug", flat=True))
    return number_until_free(base, taken.__contains__)


def called_or_new[T: (Tag, Series)](model: type[T], site: Site, name: str) -> T:
    """The tag or series with this name, which is a new one if the site has none.

    The caller holds the lock of the site, or two requests could add the same name.
    """

    if found := called(model.objects.filter(site=site), name).first():
        return found

    new = model(site=site, name=name, slug=unused_slug(model, site, name))
    new.full_clean()
    new.save()
    return new


# Each word is a condition of its own, so a pasted page would make a huge query.
SEARCH_WORDS = 10


def containing_words(found: models.QuerySet, query: str, fields: Iterable[str]) -> models.QuerySet:
    """Those with every word of the query, each in any of the fields."""

    for word in unicodedata.normalize("NFC", query).split()[:SEARCH_WORDS]:
        found = found.filter(
            reduce(or_, (models.Q((f"{field}__icontains", word)) for field in fields))
        )
    return found


def clean_name(name: str) -> str:
    """The name of a tag or a folder as it is stored."""

    return " ".join(name.split())


def called[T: models.Model](found: models.QuerySet[T], name: str) -> models.QuerySet[T]:
    """Those with this name in any case.

    The database compares, as in the constraints. Python lowers some letters differently.
    """

    return found.alias(key=Lower("name")).filter(key=Lower(models.Value(name)))


class TrashQuerySet(models.QuerySet):
    def trash(self) -> None:
        """Take the rows out of sight. Everything about them stays for a restoration."""

        # save() would date the address of a page anew.
        self.update(trashed_at=timezone.now())

    def trashed(self):
        return self.filter(trashed_at__isnull=False)

    def kept(self):
        """Without the trash."""

        return self.filter(trashed_at__isnull=True)


class Trashable(models.Model):
    """What lies in the trash for a while before a task deletes it."""

    TRASH_DAYS = 30

    # In the trash since then. tasks.empty_trash() deletes the row TRASH_DAYS later.
    trashed_at = models.DateTimeField(null=True, blank=True, editable=False)

    class Meta:
        abstract = True

    @property
    def deleted_on(self) -> datetime | None:
        """When the task deletes it from the trash."""

        return self.trashed_at and self.trashed_at + timedelta(days=self.TRASH_DAYS)


class EntryQuerySet(TrashQuerySet):
    def reachable(self):
        """What readers can open now. A published entry with a later date is scheduled."""

        return self.filter(status=Entry.Status.PUBLISHED, published_at__lte=timezone.now())

    def public(self):
        """The same without the posts that only their link reaches. Lists and feeds show these."""

        found = self.reachable()
        return found.filter(is_unlisted=False) if self.model is Post else found

    def at_stage(self, stage: str):
        """The entries whose `stage` is this one."""

        if stage == Entry.SCHEDULED:
            return self.filter(status=Entry.Status.PUBLISHED, published_at__gt=timezone.now())
        return self.reachable() if stage == Entry.Status.PUBLISHED else self.filter(status=stage)

    def dated(self):
        """With the `date` that people look for: the publication, its plan or the last change."""

        return self.alias(date=Coalesce("published_at", "draft__published_at", "draft__updated_at"))

    def in_series(self):
        """The parts of a series in their order."""

        return self.order_by("series_position", "pk")

    def written(self):
        """Without those that somebody opened in the editor and left empty."""

        return self.filter(draft__revision__gt=0)

    def with_drafts(self):
        """Loads the drafts along, for a list in the studio."""

        found = self.select_related("draft").defer(
            *SEARCH_FIELDS, *(f"draft__{name}" for name in SEARCH_FIELDS)
        )
        # `has_changes` compares the tags.
        return found.prefetch_related("tags", "draft__tags") if self.model is Post else found

    def last_written_first(self):
        """In the order of the last change by somebody in the studio."""

        return self.order_by("-draft__updated_at", "-pk")


# What save() of an entry and of a draft writes for search.py.
SEARCH_FIELDS = ("search_text", "search_vector")


class DraftManager(models.Manager):
    """Leaves out the fields for the search, which are long and which only the database reads."""

    def get_queryset(self):
        return super().get_queryset().defer(*SEARCH_FIELDS)


class EntryManager(models.Manager.from_queryset(EntryQuerySet)):  # ty: ignore[unsupported-base]
    """Leaves out the same fields."""

    def get_queryset(self):
        return super().get_queryset().defer(*SEARCH_FIELDS)


class KeptEntryManager(EntryManager):
    """Leaves out the trash too, so that nothing shows an entry from there by mistake."""

    def get_queryset(self):
        return super().get_queryset().kept()


class Text(models.Model):
    """The text and the details of a post or page, for its readers or in progress."""

    TITLE_LENGTH = 250
    EXCERPT_LENGTH = 300
    # Fields that the search reads besides the text.
    SEARCHED_TOO: tuple[str, ...] = ()

    title = models.CharField(_("title"), max_length=TITLE_LENGTH, blank=True)
    # The JSON of Lexical's editor state. An empty object is an entry nobody wrote in yet.
    content = models.JSONField(_("content"), default=dict, blank=True)
    # Empty stands for the beginning of the text.
    excerpt = models.CharField(_("excerpt"), max_length=EXCERPT_LENGTH, blank=True)
    # The image above the text, as content.read_cover() returns it, or an empty object.
    cover = models.JSONField(_("cover image"), default=dict, blank=True)
    # A draft has none until somebody chooses one. Publishing then makes one from the title, which a
    # post without a title does not have.
    slug = models.SlugField(_("address"), max_length=SLUG_LENGTH, blank=True)
    # Of a draft, the date that somebody plans.
    published_at = models.DateTimeField(_("published at"), null=True, blank=True)
    # Stands for the entry on other sites. Without one, sharing.py chooses.
    card_image = models.ForeignKey(
        "Image",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        verbose_name=_("preview image"),
    )
    # The card with the title, although the text has an image.
    card_is_drawn = models.BooleanField(default=False, editable=False)
    # What other sites show with a link. Empty stands for the words of the entry itself.
    share_title = models.CharField(_("title when shared"), max_length=TITLE_LENGTH, blank=True)
    share_description = models.CharField(
        _("description when shared"), max_length=EXCERPT_LENGTH, blank=True
    )
    # The words for the search. save() keeps both up to date.
    search_text = models.TextField(blank=True, editable=False)
    search_vector = SearchVectorField(null=True, editable=False)

    class Meta:
        abstract = True
        indexes = [
            GinIndex(fields=["search_vector"], name="%(class)s_search_vector"),
            # `icontains` compares in upper case.
            GinIndex(
                OpClass(Upper("search_text"), name="gin_trgm_ops"), name="%(class)s_search_text"
            ),
        ]

    @property
    def may_have_cover(self) -> bool:
        """Whether the entry has a place for a cover image. Notes and photos have none."""

        raise NotImplementedError

    @property
    def shown_content(self) -> dict:
        """The text with its cover as the first image, if the site uses covers."""

        # Most entries have none, and then nothing needs the site.
        cover = self.cover if self.cover and self.may_have_cover else {}
        return with_cover(self.content or {}, cover)

    @property
    def image_ids(self) -> set[int]:
        """The numbers of the images in the text, including a cover out of use."""

        return image_ids(with_cover(self.content or {}, self.cover))

    @property
    def shown_image_ids(self) -> set[int]:
        """The same with the preview image."""

        return self.image_ids | ({self.card_image_id} if self.card_image_id else set())

    def index_text(self, language: str, cover: dict) -> None:
        """Set the fields for the search."""

        others = [getattr(self, name) for name in self.SEARCHED_TOO]
        text = search_text(self.title, self.excerpt, self.content, cover, *others)
        values = (models.Value(each) for each in (self.title, self.excerpt, text))
        self.search_text, self.search_vector = text, vector_of(language, *values)


TEXT = ("title", "content", "excerpt", "cover")


class Entry(Trashable, Text):
    """What posts and pages share: everything that readers see.

    `draft` holds the text and the details in progress. Only publish() copies them.
    """

    # What publishing copies, and what makes an entry differ from its draft.
    COPIED: tuple[str, ...] = (
        *TEXT,
        *("slug", "published_at"),
        *("card_image_id", "card_is_drawn", "share_title", "share_description"),
    )

    # Every entry has one, see save().
    draft: Draft

    class Status(models.TextChoices):
        DRAFT = "draft", _("Draft")
        REVIEW = "review", _("In review")
        PUBLISHED = "published", _("Published")

    # A stage, but no status: time alone ends it.
    SCHEDULED = "scheduled"
    STAGES = [
        *Status.choices[:-1],
        (SCHEDULED, _("Scheduled")),
        (Status.PUBLISHED.value, Status.PUBLISHED.label),
    ]

    site = models.ForeignKey(Site, on_delete=models.CASCADE, related_name="%(class)ss")
    author = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="%(class)ss",
        verbose_name=_("author"),
    )

    # Empty until the first publication.
    content = models.JSONField(null=True, editable=False)
    status = models.CharField(
        _("status"), max_length=20, choices=Status.choices, default=Status.DRAFT
    )
    # The last change that readers saw.
    updated_at = models.DateTimeField(null=True, editable=False)

    # Names the state of the page that readers see, like Site.pages_version.
    page_version = models.UUIDField(default=uuid4, editable=False)
    # The updated_at whose links announcing.py has read.
    announced_at = models.DateTimeField(null=True, editable=False)

    created_at = models.DateTimeField(auto_now_add=True)

    objects = KeptEntryManager()
    # With the trash.
    everything = EntryManager()

    class Meta(Text.Meta):
        abstract = True
        ordering = ["-pk"]
        constraints = [
            models.CheckConstraint(
                condition=~models.Q(status="published")
                | models.Q(published_at__isnull=False, content__isnull=False),
                name="%(class)s_published_is_complete",
            ),
        ]

    def __str__(self) -> str:
        return self.draft.title or f"{self._meta.verbose_name} {self.pk}"

    def save(self, *args, **kwargs):
        is_new = self._state.adding
        fields = kwargs.get("update_fields")
        changed = None if fields is None else set(fields)
        if changed is None or changed & {"title", "excerpt", "content", *self.SEARCHED_TOO}:
            # Without the cover, since a blog may hide it and its caption.
            self.index_text(self.site.language, {})
            if fields is not None:
                kwargs["update_fields"] = {*fields, *SEARCH_FIELDS}

        with transaction.atomic():
            super().save(*args, **kwargs)
            self.store_image_uses(changed)
            if is_new:
                (PostDraft if isinstance(self, Post) else PageDraft)(entry=self).save()

    def store_image_uses(self, changed: set[str] | None) -> None:
        """Renew the rows of ImageUse if a field with images was saved. None stands for all."""

        if changed is None or {"content", "cover", "card_image"} & changed:
            # A draft has no text for readers.
            placed = placed_image_ids(self.content or {})
            positions = {number: n for n, number in enumerate(placed)}
            public = dict.fromkeys(self.shown_image_ids) | positions
            ImageUse.objects.all().store(self, ImageUse.Place.PUBLIC, public)

    @property
    def label(self) -> str:
        """What the lists of the studio call the entry. Notes have no title."""

        return self.draft.title or excerpt(self.draft.content) or gettext("Untitled")

    @property
    def has_excerpt(self) -> bool:
        """Whether lists shorten the entry. They show notes and photos whole."""

        return True

    @property
    def may_have_cover(self) -> bool:
        return self.site.shows_covers and self.has_excerpt

    @property
    def is_scheduled(self) -> bool:
        return (
            self.status == self.Status.PUBLISHED
            and self.published_at is not None
            and self.published_at > timezone.now()
        )

    @property
    def is_reachable(self) -> bool:
        """Whether readers can open the entry now, as reachable() finds it among the `objects`."""

        is_published = self.status == self.Status.PUBLISHED and not self.is_scheduled
        return is_published and self.trashed_at is None

    @property
    def is_start_page(self) -> bool:
        """Whether the blog starts with this entry, which only a page can do."""

        return False

    @property
    def stage(self) -> str:
        """The status, or "scheduled" while readers wait for the entry."""

        return self.SCHEDULED if self.is_scheduled else self.status

    @property
    def state(self) -> str:
        """What the studio calls the entry's place on the way to its readers."""

        return str(dict(self.STAGES)[self.stage])

    @property
    def has_changes(self) -> bool:
        """Whether the draft of a published entry differs from what readers see."""

        return self.status == self.Status.PUBLISHED and self.differs()

    def differs(self) -> bool:
        return any(getattr(self, name) != getattr(self.draft, name) for name in self.compared)

    @property
    def compared(self) -> Iterable[str]:
        """The fields in which a draft differs from what readers see."""

        return self.COPIED

    @property
    def current(self) -> Text:
        """What readers see, or the draft while they see nothing."""

        return self if self.status == self.Status.PUBLISHED else self.draft

    @transaction.atomic
    def publish(self, date: datetime | None = None) -> None:
        """Show the draft to readers, from its date on or at once. `date` replaces that one.

        Raises ValidationError if another entry has the address.
        """

        draft = self.draft
        # An update keeps the date, unless readers still wait for a planned entry.
        is_new = self.status != self.Status.PUBLISHED or self.is_scheduled
        now = timezone.now()
        planned = date or draft.published_at
        published = planned or (None if is_new else self.published_at) or now

        self.take_address(draft.slug)
        self.take_draft()
        self.published_at, self.updated_at = published, max(now, published)
        self.status = self.Status.PUBLISHED
        self.save()

        draft.slug, draft.published_at = self.slug, published
        draft.save(update_fields=["slug", "published_at"])

    def take_draft(self) -> None:
        """Copy the draft without saving, apart from the address and the date."""

        for name in self.COPIED:
            if name not in {"slug", "published_at"}:
                setattr(self, name, getattr(self.draft, name))

    def reset_draft(self) -> None:
        """Copy what readers see to the draft, without saving."""

        for name in self.COPIED:
            setattr(self.draft, name, getattr(self, name))

    @transaction.atomic
    def restore(self) -> bool:
        """Take the entry out of the trash as it was. Returns whether it needed a new address."""

        Site.objects.select_for_update(no_key=True).get(pk=self.site_id)
        old = self.slug
        if old:
            self.slug = number_until_free(old, self.is_taken)

        # Its address may be new, or the other sites learned that the entry is gone.
        # So announcing.py tells them again.
        self.trashed_at = self.announced_at = None
        self.save(update_fields=["slug", "trashed_at", "announced_at"])
        if self.slug != old and self.draft.slug == old:
            self.draft.slug = self.slug
            self.draft.save(update_fields=["slug"])
        return self.slug != old

    @property
    def address(self) -> str:
        """The path of the entry on its blog, without slashes."""

        raise NotImplementedError

    def address_with(self, slug: str) -> str:
        """The address that the entry has with this slug."""

        raise NotImplementedError

    def is_taken(self, slug: str) -> bool:
        """Whether `slug` would give the entry the address of another post or page."""

        raise NotImplementedError

    def free_slug(self) -> str:
        """A slug made from the title."""

        raise NotImplementedError

    @transaction.atomic
    def take_address(self, slug: str) -> None:
        """Save `slug`, or one made from the title if it is empty.

        Posts and pages share the addresses of a site, which no constraint of one table covers.
        """

        Site.objects.select_for_update(no_key=True).get(pk=self.site_id)
        slug = slug or self.free_slug()
        if self.is_taken(slug):
            raise ValidationError({"slug": _("Another post or page has this address.")})

        self.slug = slug
        self.clean_fields(exclude={field.name for field in self._meta.fields} - {"slug"})
        self.save(update_fields=["slug"])


class PostDetails(models.Model):
    """The details that posts have and pages lack, for the readers or in progress."""

    SEARCHED_TOO = ("reference_title", "reference")

    class Reference(models.TextChoices):
        REPLY = "reply", pgettext_lazy("reference", "Reply")
        LIKE = "like", pgettext_lazy("reference", "Like")
        REPOST = "repost", pgettext_lazy("reference", "Share")

    # The page of another site that the post answers, likes or shares.
    reference = models.CharField(_("refers to"), max_length=1000, blank=True)
    # What that page calls itself. references.py loads it.
    reference_title = models.CharField(max_length=200, blank=True, editable=False)
    reference_kind = models.CharField(
        max_length=10, choices=Reference.choices, default=Reference.REPLY
    )
    # Only the link reaches the post, which ends with `secret` then instead of `code`.
    is_unlisted = models.BooleanField(default=False, editable=False)
    # A hash from make_password(), or empty.
    password = models.CharField(max_length=128, blank=True, editable=False)
    # Whether Mastodon gets the post. Empty until somebody who may publish has chosen.
    shares_on_mastodon = models.BooleanField(null=True, editable=False)
    # Stands there instead of the words of the post.
    mastodon_text = models.TextField(blank=True, editable=False)

    class Meta:
        abstract = True

    @property
    def reference_host(self) -> str:
        return host_name(self.reference)

    @property
    def reference_name(self) -> str:
        return self.reference_title or self.reference_host

    @property
    def ending(self) -> str:
        """The end of the address, which finds the post."""

        raise NotImplementedError

    def address_with(self, slug: str) -> str:
        return f"{slug}-{self.ending}" if slug else self.ending


class Post(PostDetails, Entry):
    """An entry of the blog's timeline and its feeds.

    Its code finds it, so its address may change and two posts may have the same slug.
    """

    COPIED = (
        *Entry.COPIED,
        *("reference", "reference_kind", "is_unlisted", "password"),
        *("shares_on_mastodon", "mastodon_text"),
    )

    draft: PostDraft  # ty: ignore[incompatible-mutable-override]

    class Kind(models.TextChoices):
        ARTICLE = "article", _("Article")
        NOTE = "note", _("Note")
        PHOTO = "photo", _("Photo")
        # Shares the page in `reference`, which its title leads to.
        LINK = "link", _("Link")

    kind = models.CharField(_("kind"), max_length=20, choices=Kind.choices, default=Kind.ARTICLE)
    code = models.CharField(_("code"), max_length=CODE_LENGTH, blank=True, editable=False)
    # Stays once it exists, so the link leads on to a post that became public.
    secret = models.CharField(max_length=SECRET_LENGTH, blank=True, editable=False)
    tags = models.ManyToManyField(Tag, blank=True, related_name="posts", verbose_name=_("tags"))
    # Not part of a version, since a restoration would change the pages of other posts too.
    series = models.ForeignKey(
        Series, on_delete=models.SET_NULL, null=True, editable=False, related_name="parts"
    )
    series_position = models.PositiveIntegerField(default=0, editable=False)

    class Meta(Entry.Meta):
        verbose_name = _("post")
        verbose_name_plural = _("posts")
        indexes = [
            *Entry.Meta.indexes,
            # Has the condition and the order of the lists for readers.
            models.Index(
                fields=["site", "-published_at", "-id"],
                condition=models.Q(status="published", trashed_at__isnull=True, is_unlisted=False),
                name="post_in_lists",
            ),
        ]
        constraints = [
            *Entry.Meta.constraints,
            # Lists and feeds show the text of every other post, whatever its password.
            models.CheckConstraint(
                condition=models.Q(password="") | models.Q(is_unlisted=True),
                name="post_password_is_unlisted",
            ),
            models.CheckConstraint(
                condition=models.Q(is_unlisted=False) | ~models.Q(secret=""),
                name="post_unlisted_has_secret",
            ),
            models.UniqueConstraint(fields=["site", "code"], name="one_post_per_code"),
            models.UniqueConstraint(
                fields=["site", "secret"],
                condition=~models.Q(secret=""),
                name="one_post_per_secret",
            ),
        ]

    def save(self, *args, **kwargs):
        if not self.code:
            self.code = self._free_code()
        super().save(*args, **kwargs)

    @property
    def has_excerpt(self) -> bool:
        return self.kind == self.Kind.ARTICLE

    @property
    def label(self) -> str:
        draft = self.draft
        if draft.reference and not draft.title and is_empty(draft.content):
            kind = self.Reference(draft.reference_kind).label
            return f"{kind}: {draft.reference_name}"
        return super().label

    def _free_code(self) -> str:
        # Two posts created at once draw the same code once in 700,000 times.
        # The constraint then refuses the second one.
        posts, pages = (model.everything.filter(site=self.site_id) for model in (Post, Page))
        while True:
            code = make_code()
            if not (posts.filter(code=code).exists() or pages.filter(slug=code).exists()):
                return code

    def set_unlisted(self, *, is_unlisted: bool) -> None:
        """Take the post out of all lists or bring it back, without saving.

        Only an unlisted post has a password, since the lists and feeds show the text of the others.
        """

        if not is_unlisted:
            self.password = ""
        if is_unlisted:
            self.add_secret()
        if self.is_unlisted and not is_unlisted:
            # The other sites learned that the post is gone, so announcing.py tells them again.
            self.announced_at = None
        self.is_unlisted = is_unlisted

    def add_secret(self) -> None:
        """Set the end of the address for an unlisted post, without saving."""

        self.secret = self.secret or make_code(SECRET_LENGTH)

    @property
    def ending(self) -> str:
        return self.secret if self.is_unlisted else self.code

    def public_address(self, slug: str) -> str:
        """The address in the lists, which stays reserved while only the link reaches the post."""

        return f"{slug}-{self.code}" if slug else self.code

    @property
    def address(self) -> str:
        return self.address_with(self.slug)

    def is_taken(self, slug: str) -> bool:
        return Page.objects.filter(site=self.site_id, slug=self.public_address(slug)).exists()

    def free_slug(self) -> str:
        return make_slug(self.draft.title, "", self.site.language)

    @property
    def shown_tags(self) -> list[Tag]:
        return list(self.tags.all())

    @property
    def shown_series(self) -> Series | None:
        return self.series

    @property
    def compared(self) -> Iterable[str]:
        # The draft of a public post may keep one, which publishing drops.
        ignored = set() if self.draft.is_unlisted else {"password"}
        return set(self.COPIED) - ignored

    def differs(self) -> bool:
        draft = self.draft
        if super().differs() or draft.new_tags or draft.new_series:
            return True
        if self.series_id != draft.series_id:
            return True
        # all() uses what with_drafts() loaded.
        return {tag.pk for tag in self.tags.all()} != {tag.pk for tag in draft.tags.all()}

    def take_draft(self) -> None:
        draft = self.draft
        if not draft.is_unlisted:
            draft.password = ""
        # Compares with the present value.
        self.set_unlisted(is_unlisted=draft.is_unlisted)
        super().take_draft()
        self.reference_title = draft.reference_title

        self.set_tags([tag.name for tag in draft.shown_tags])
        self.set_series(draft.new_series or draft.series)
        # The new ones exist now.
        draft.tags.set(self.tags.all())
        draft.series, draft.new_tags, draft.new_series = self.series, [], ""
        draft.save(update_fields=["password", "series", "new_tags", "new_series"])

    def reset_draft(self) -> None:
        super().reset_draft()
        draft = self.draft
        draft.reference_title = self.reference_title
        draft.tags.set(self.tags.all())
        draft.series, draft.new_tags, draft.new_series = self.series, [], ""

    @transaction.atomic
    def set_tags(self, names: Iterable[str]) -> None:
        """Replace the tags. Names the site does not know yet become new tags."""

        # Two posts that add the same new tag at once wait for each other here.
        Site.objects.select_for_update(no_key=True).get(pk=self.site_id)
        cleaned = filter(None, map(clean_name, names))
        self.tags.set([called_or_new(Tag, self.site, name) for name in cleaned])

    @transaction.atomic
    def set_series(self, series: Series | str | None) -> None:
        """Move the post to the end of another series, without saving. A new name adds a series."""

        # Two posts that become the last part at once wait for each other here.
        Site.objects.select_for_update(no_key=True).get(pk=self.site_id)
        if isinstance(series, str):
            series = called_or_new(Series, self.site, clean_name(series))
        if series == self.series:
            return

        self.series, self.series_position = series, 0
        if series:
            parts = Post.everything.filter(series=series)
            last = parts.aggregate(last=models.Max("series_position"))["last"]
            self.series_position = (last or 0) + 1


class Page(Entry):
    """An entry outside the timeline, such as an imprint. No feed contains it."""

    # The server answers there itself.
    RESERVED = ("archive", "blog", "media", "photos", "search", "static", "studio", "webmention")

    class Meta(Entry.Meta):
        verbose_name = _("page")
        verbose_name_plural = _("pages")
        constraints = [
            *Entry.Meta.constraints,
            models.UniqueConstraint(
                fields=["site", "slug"],
                condition=~models.Q(slug="") & models.Q(trashed_at__isnull=True),
                name="page_address_unique",
            ),
            models.CheckConstraint(
                condition=~models.Q(status="published", slug=""), name="page_published_has_address"
            ),
        ]

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        if self.status == self.Status.PUBLISHED:
            PageAddress.objects.update_or_create(
                page=self, slug=self.slug, defaults={"used_at": timezone.now()}
            )

    def address_with(self, slug: str) -> str:
        return slug

    @property
    def address(self) -> str:
        return self.slug

    @property
    def is_start_page(self) -> bool:
        return self.site.start_page_id == self.pk and self.is_reachable

    def is_taken(self, slug: str) -> bool:
        if slug in self.RESERVED:
            # A page may have got the address before it was reserved, and keeps it.
            return not Page.objects.filter(pk=self.pk, slug=slug).exists()
        if Page.objects.filter(site=self.site_id, slug=slug).exclude(pk=self.pk).exists():
            return True

        posts = Post.objects.filter(site=self.site_id, code=slug[-CODE_LENGTH:])
        post = posts.only("slug", "code").first()
        return post is not None and post.public_address(post.slug) == slug

    def free_slug(self) -> str:
        base = make_slug(self.draft.title, "page", self.site.language)
        return number_until_free(base, self.is_taken)


# Of the name that each open editor has, see Draft.window.
WINDOW_LENGTH = 32


class Draft(Text):
    """The text and the details of a post or page in progress. The editor saves the text by itself.

    A change locks the entry first, which its draft follows.
    """

    # Counts the saved states, so that an older browser tab cannot overwrite a newer one.
    revision = models.PositiveIntegerField(default=0, editable=False)
    # Who saved it last. A version of that state names them.
    edited_by = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, editable=False, related_name="+"
    )
    updated_at = models.DateTimeField(auto_now=True)
    # The open editor that holds the entry, see locks.py. Empty if none does.
    window = models.CharField(max_length=WINDOW_LENGTH, blank=True, editable=False)
    held_by = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, editable=False, related_name="+"
    )
    held_since = models.DateTimeField(null=True, editable=False)
    # The last request of that window.
    seen_at = models.DateTimeField(null=True, editable=False)

    # Of the entry, in the models below.
    entry: Any

    objects = DraftManager()

    class Meta(Text.Meta):
        abstract = True

    def __str__(self) -> str:
        return self.title or f"{self._meta.verbose_name} {self.pk}"

    def save(self, *args, **kwargs):
        fields = kwargs.get("update_fields")
        if fields is None or {*TEXT, *self.SEARCHED_TOO} & set(fields):
            self.index_text(self.entry.site.language, self.cover)
            if fields is not None:
                kwargs["update_fields"] = {*fields, *SEARCH_FIELDS}

        with transaction.atomic():
            super().save(*args, **kwargs)
            if fields is None or {"content", "cover", "card_image"} & set(fields):
                working = dict.fromkeys(self.shown_image_ids)
                ImageUse.objects.all().store(self.entry, ImageUse.Place.WORKING, working)

    @property
    def may_have_cover(self) -> bool:
        return self.entry.may_have_cover

    def address_with(self, slug: str) -> str:
        """The address that readers will find the entry at, with this slug."""

        return slug

    @property
    def address(self) -> str:
        return self.address_with(self.slug)


class PostDraft(PostDetails, Draft):
    entry = models.OneToOneField(
        Post, on_delete=models.CASCADE, primary_key=True, related_name="draft"
    )
    tags = models.ManyToManyField(Tag, blank=True, related_name="+")
    # The names of tags and of a series that nobody has published yet.
    new_tags = models.JSONField(default=list, editable=False)
    series = models.ForeignKey(
        Series, on_delete=models.SET_NULL, null=True, editable=False, related_name="+"
    )
    new_series = models.CharField(max_length=Series.NAME_LENGTH, blank=True, editable=False)

    class Meta(Draft.Meta):
        verbose_name = _("draft of a post")
        verbose_name_plural = _("drafts of posts")

    @property
    def ending(self) -> str:
        return self.entry.secret if self.is_unlisted else self.entry.code

    def set_tags(self, names: Iterable[str]) -> None:
        """Replace the tags without saving. Names the site does not know wait for publish()."""

        known, new = {}, {}
        for name in filter(None, map(clean_name, names)):
            if tag := called(Tag.objects.filter(site=self.entry.site_id), name).first():
                known[tag.pk] = tag
            else:
                new.setdefault(name.lower(), name)
        self.tags.set(known.values())
        self.new_tags = [*new.values()]

    @property
    def shown_tags(self) -> list[Tag]:
        """All tags. Those that wait for the publication have no number."""

        site = self.entry.site
        new = [
            Tag(site=site, name=name, slug=make_slug(name, "tag", site.language))
            for name in self.new_tags
        ]
        return sorted([*self.tags.all(), *new], key=lambda tag: tag.name)

    @property
    def shown_series(self) -> Series | None:
        """The series, which has no number while it waits for the publication."""

        if not self.new_series:
            return self.series
        site = self.entry.site
        slug = make_slug(self.new_series, "series", site.language)
        return Series(site=site, name=self.new_series, slug=slug)


class PageDraft(Draft):
    entry = models.OneToOneField(
        Page, on_delete=models.CASCADE, primary_key=True, related_name="draft"
    )

    class Meta(Draft.Meta):
        verbose_name = _("draft of a page")
        verbose_name_plural = _("drafts of pages")


class PageAddress(models.Model):
    """An address that a page has or had while it was published. blog.py redirects old ones.

    Several pages may have had the same one. It leads to the last of those that are public.
    """

    page = models.ForeignKey(Page, on_delete=models.CASCADE, related_name="addresses")
    slug = models.SlugField(max_length=SLUG_LENGTH)
    used_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["page", "slug"], name="page_address_once"),
        ]

    def __str__(self) -> str:
        return self.slug


class OldAddress(models.Model):
    """Where a post or page stood on the blog that it was imported from. blog.py redirects it.

    It also tells a second import that the entry is there already.
    """

    site = models.ForeignKey(Site, on_delete=models.CASCADE, related_name="old_addresses")
    # Without the slashes around it. For WordPress also "?p=" with a number, and the name that
    # an entry has in all blogs, which a second import looks for.
    path = models.CharField(max_length=500)
    post = models.ForeignKey(
        Post, on_delete=models.CASCADE, null=True, related_name="old_addresses"
    )
    page = models.ForeignKey(
        Page, on_delete=models.CASCADE, null=True, related_name="old_addresses"
    )

    class Meta:
        constraints = [
            # In Ghost, a post and a page may have the same one.
            models.UniqueConstraint(
                fields=["site", "path"],
                condition=models.Q(post__isnull=False),
                name="old_address_of_one_post",
            ),
            models.UniqueConstraint(
                fields=["site", "path"],
                condition=models.Q(page__isnull=False),
                name="old_address_of_one_page",
            ),
            models.CheckConstraint(
                condition=models.Q(post__isnull=False) ^ models.Q(page__isnull=False),
                name="old_address_of_one_entry",
            ),
        ]

    def __str__(self) -> str:
        return self.path


class BlogImport(models.Model):
    """The last import of another blog into a site. Its page in the studio tells how it went."""

    site = models.OneToOneField(Site, on_delete=models.CASCADE, related_name="blog_import")
    # Who started it. The images and the texts without a member as their author belong to them.
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="+")
    # Of the old blog, which still has the images.
    address = models.URLField(max_length=500)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self) -> str:
        return self.address


class ImportedEntry(models.Model):
    """One post or page of a BlogImport, before and after importing.py brought it in."""

    class State(models.TextChoices):
        WAITING = "waiting", _("Waiting")
        DONE = "done", _("Imported")
        KNOWN = "known", _("Was there already")
        SKIPPED = "skipped", _("Not imported")

    blog_import = models.ForeignKey(BlogImport, on_delete=models.CASCADE, related_name="entries")
    title = models.TextField(blank=True)
    # As ghost.py or wordpress.py read it. Empty once nothing waits for it.
    data = models.JSONField(default=dict)
    state = models.CharField(max_length=10, choices=State.choices, default=State.WAITING)
    # Pairs of an old_blogs.Problem and the words for it.
    problems = models.JSONField(default=list)
    post = models.ForeignKey(Post, on_delete=models.SET_NULL, null=True, related_name="+")
    page = models.ForeignKey(Page, on_delete=models.SET_NULL, null=True, related_name="+")

    def __str__(self) -> str:
        return self.title


def status_source(server: str, number: str) -> str:
    """Identifies a status without a word about its author, so it may stay after a deletion.

    It is no web address, since a webmention with the same source would replace the reply.
    """

    return f"mastodon:{server}/{number}"


class MastodonStatus(models.Model):
    """The status on Mastodon that shares a post. crossposting.py keeps it.

    It outlives the post until the worker has deleted it on the server.
    """

    class Problem(models.TextChoices):
        ACCESS = "access", _("The server no longer accepts the connection.")
        REFUSED = "refused", _("The server refused the post.")
        UNREACHABLE = "unreachable", _("The server did not answer.")
        GONE = "gone", _("Somebody deleted the post on Mastodon.")

    site = models.ForeignKey(Site, on_delete=models.CASCADE, related_name="statuses")
    post = models.OneToOneField(
        Post, on_delete=models.SET_NULL, null=True, related_name="mastodon_status"
    )
    # Another account of the blog may not change it.
    server = HostField()
    username = models.TextField()
    # Empty until the server has it.
    status_id = models.TextField(blank=True)
    url = models.TextField(blank=True)
    # What the server got last.
    text = models.TextField(blank=True)
    # The numbers that the server gave to the images, by image and description.
    media = models.JSONField(default=dict)
    # When the last attempt to create it began, whose answer may have got lost.
    sent_at = models.DateTimeField(null=True)
    # Mastodon creates one status for it, however often the request arrives.
    key = models.UUIDField(default=uuid4, editable=False)
    # When the next request leaves. Empty while the server knows everything.
    due_at = models.DateTimeField(null=True, blank=True, db_index=True)
    tries = models.PositiveSmallIntegerField(default=0)
    problem = models.CharField(max_length=20, choices=Problem.choices, blank=True)
    # When reactions.py compares the reactions again. Empty means at once.
    look_at = models.DateTimeField(null=True)

    def __str__(self) -> str:
        return self.url or str(self.key)

    @property
    def account(self) -> MastodonAccount | None:
        """The one that sent it, while the blog is connected to it."""

        return MastodonAccount.objects.filter(
            site=self.site_id, server=self.server, username=self.username
        ).first()

    @property
    def source(self) -> str:
        return status_source(self.server, self.status_id)


class EntryVersion(models.Model):
    """What django-reversion does not know about a version of a post or page. See versions.py."""

    class Reason(models.TextChoices):
        # The state before somebody went on writing. A task deletes it after EXPIRY_DAYS.
        WRITING = "writing", _("While writing")
        # Kept as long as the entry.
        PUBLISHED = "published", _("Published")

    EXPIRY_DAYS = 30

    revision = models.OneToOneField(
        "reversion.Revision", on_delete=models.CASCADE, related_name="entry_version"
    )
    reason = models.CharField(max_length=20, choices=Reason.choices)
    # The version itself holds numbers, which say nothing once a tag is deleted.
    tag_names = models.JSONField(default=list)
    # Their numbers in the same order.
    tag_ids = models.JSONField(default=list)
    # The date of the revision is that of the text, which may be much older.
    recorded_at = models.DateTimeField(default=timezone.now)

    def __str__(self) -> str:
        return f"{self.get_reason_display()} {self.recorded_at}"


class MentionQuerySet(models.QuerySet):
    def containing(self, query: str):
        return containing_words(self, query, ["author_name", "person", "host", "title", "text"])

    def checked(self):
        """Those that a check has passed. The studio shows no others."""

        return self.exclude(status__in=[Mention.Status.NEW, Mention.Status.DELETED])

    def waiting(self):
        return self.outside_trash().filter(status=Mention.Status.WAITING)

    def outside_trash(self):
        """Without those of an entry in the trash. They return together with it."""

        return self.filter(post__trashed_at__isnull=True, page__trashed_at__isnull=True)

    def from_host(self, host: str):
        """Those from `host` and all hosts below it, the reverse of `covering_hosts()`."""

        same = [host, host.removeprefix("www.")]
        return self.filter(models.Q(host__in=same) | models.Q(host__endswith=f".{host}"))

    def discard(self) -> int:
        """Delete them for good, and return their number.

        Of one from Mastodon the number of the status stays, or the next look would bring it back.
        """

        webmentions = models.Q(origin=Mention.Origin.WEBMENTION)
        # A condition may change with the update, such as one about the person.
        others = list(self.exclude(webmentions).values_list("pk", flat=True))
        number, _models = self.filter(webmentions).delete()
        names = ("person", "url", "author_name", "author_url", "title", "text", "warning", "host")
        number += Mention.objects.filter(pk__in=others).update(
            **dict.fromkeys(names, ""), published_at=None, status=Mention.Status.DELETED
        )
        return number

    def with_entries(self):
        """Loads what names an entry and leads to it. A title may come from the content."""

        unused = ("content", *SEARCH_FIELDS, *(f"draft__{name}" for name in SEARCH_FIELDS))
        return self.select_related("post__site", "page__site", "post__draft", "page__draft").defer(
            *(f"{entry}__{name}" for entry in ("post", "page") for name in unused)
        )


class Mention(models.Model):
    """A page of another site that links to a post or page. mentions.py receives and checks them.

    reactions.py adds what people do with its status on Mastodon, which has a `person`.
    It names a stranger, so deleting one removes everything about it.
    """

    class Kind(models.TextChoices):
        MENTION = "mention", _("Mention")
        REPLY = "reply", _("Reply")
        LIKE = "like", _("Like")
        REPOST = "repost", _("Repost")

    class Status(models.TextChoices):
        # Not checked yet, so nobody sees it.
        NEW = "new", _("New")
        WAITING = "waiting", _("Waiting")
        SHOWN = "shown", _("Shown")
        HIDDEN = "hidden", _("Hidden")
        # Only for one from Mastodon, which discard() empties.
        DELETED = "deleted", _("Deleted")

    class Origin(models.TextChoices):
        # The names that social.py knows, except for the first.
        WEBMENTION = "webmention", _("Webmention")
        MASTODON = "mastodon", "Mastodon"

    TEXT_LENGTH = 500

    site = models.ForeignKey(Site, on_delete=models.CASCADE, related_name="mentions")
    post = models.ForeignKey(
        Post, on_delete=models.CASCADE, null=True, blank=True, related_name="mentions"
    )
    page = models.ForeignKey(
        Page, on_delete=models.CASCADE, null=True, blank=True, related_name="mentions"
    )
    status = models.CharField(
        _("status"), max_length=10, choices=Status.choices, default=Status.NEW
    )

    origin = models.CharField(
        _("origin"), max_length=10, choices=Origin.choices, default=Origin.WEBMENTION
    )
    # What the other site sent. `target` is the address that its page links to.
    source = models.CharField(max_length=1000)
    target = models.CharField(max_length=1000)
    received_at = models.DateTimeField(auto_now_add=True)
    # When the last message came, until a check has answered it.
    requested_at = models.DateTimeField(null=True, blank=True)
    checked_at = models.DateTimeField(null=True, blank=True)

    # What the check found on the page. `host` is the one that answered.
    host = models.CharField(max_length=253)
    kind = models.CharField(_("kind"), max_length=10, choices=Kind.choices, default=Kind.MENTION)
    url = models.CharField(_("address"), max_length=1000, blank=True)
    author_name = models.CharField(_("name"), max_length=100, blank=True)
    author_url = models.CharField(max_length=1000, blank=True)
    title = models.CharField(_("title"), max_length=200, blank=True)
    text = models.CharField(_("text"), max_length=TEXT_LENGTH, blank=True)
    # Covers the text until somebody wants to read it.
    warning = models.CharField(max_length=TEXT_LENGTH, blank=True)
    published_at = models.DateTimeField(null=True, blank=True)

    # On Mastodon, such as "@eve@mastodon.social". Empty for a webmention.
    person = models.CharField(max_length=253, blank=True, db_index=True)
    # The `source` of the reply that this one answers. Empty if it answers the post.
    answers = models.CharField(max_length=1000, blank=True)
    # Whether the account of the blog wrote it.
    is_own = models.BooleanField(default=False)
    # Images and other files of a reply. The blog only links to them.
    attachments = models.PositiveSmallIntegerField(default=0)

    objects = MentionQuerySet.as_manager()

    class Meta:
        ordering = ["-received_at", "-pk"]
        verbose_name = _("webmention")
        verbose_name_plural = _("webmentions")
        indexes = [models.Index(fields=["site", "status"], name="mention_by_status")]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(post=None) ^ models.Q(page=None), name="mention_has_one_entry"
            ),
            models.UniqueConstraint(fields=["post", "source"], name="mention_of_post_once"),
            models.UniqueConstraint(fields=["page", "source"], name="mention_of_page_once"),
        ]

    def __str__(self) -> str:
        return self.source

    @property
    def entry(self) -> Post | Page:
        return cast(Post | Page, self.post or self.page)

    @property
    def origin_icon(self) -> str:
        return social.icon(self.origin)


def avatar_path(avatar: Avatar, name: str) -> str:
    """A path that cannot be guessed and tells nothing about the person."""

    return f"avatars/{secrets.token_urlsafe(16)}.jpg"


class Installation(models.Model):
    """The settings for all sites together, in one row."""

    allows_theme_code = models.BooleanField(
        _("Themes may bring code"),
        default=False,
        help_text=_(
            "JavaScript runs in the browser of everybody who visits the blog. If the blog shares"
            " its domain with the studio, it can do there what the person who is signed in may do."
            " A plugin for Tailwind runs on this server during the upload, and can read and change"
            " everything. Only superadmins can upload such a theme. Choose only those whose code"
            " you trust."
        ),
    )

    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(pk=1), name="one_installation")]

    def __str__(self) -> str:
        return "Installation"

    @classmethod
    def present(cls) -> Installation:
        return cls.objects.first() or cls(pk=1)


class UploadedTheme(models.Model):
    """A theme that somebody uploaded for a site. site_themes.py keeps the files of its versions."""

    site = models.ForeignKey(Site, on_delete=models.CASCADE, related_name="uploaded_themes")
    # From its theme.json. No theme of Chapisho has the same one.
    name = models.CharField(max_length=50)
    version = models.CharField(max_length=32)
    # A newer version of the theme in use, until somebody takes it over.
    waiting = models.CharField(max_length=32, blank=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["site", "name"], name="one_uploaded_theme_per_name")
        ]

    def __str__(self) -> str:
        return self.name


class Avatar(models.Model):
    """A copy of the picture of a person on Mastodon, so that readers load nothing from there.

    avatars.py keeps it while the blog has a reply of this person.
    """

    site = models.ForeignKey(Site, on_delete=models.CASCADE, related_name="avatars")
    person = models.CharField(max_length=253)
    # Where the copy comes from. A new picture has a new address.
    address = models.TextField()
    file = models.FileField(upload_to=avatar_path)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["site", "person"], name="one_avatar_per_person")
        ]

    def __str__(self) -> str:
        return self.person


class BlockedHost(models.Model):
    """A site whose webmentions the blog refuses, with all hosts below `host`.

    With an "@" in front, `host` is a person on Mastodon instead. The two never look the same.
    """

    site = models.ForeignKey(Site, on_delete=models.CASCADE, related_name="blocked_hosts")
    host = models.CharField(max_length=253)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-pk"]
        verbose_name = _("blocked site")
        verbose_name_plural = _("blocked sites")
        constraints = [
            models.UniqueConstraint(fields=["site", "host"], name="blocked_host_once"),
        ]

    def __str__(self) -> str:
        return self.host


class SentMention(models.Model):
    """A page of another site that knows about a link on this blog. announcing.py keeps it.

    Its address answers with 410 after the entry was withdrawn, so it outlives the entry.
    """

    site = models.ForeignKey(Site, on_delete=models.CASCADE, related_name="sent_mentions")
    post = models.ForeignKey(
        Post, on_delete=models.SET_NULL, null=True, blank=True, related_name="sent_mentions"
    )
    page = models.ForeignKey(
        Page, on_delete=models.SET_NULL, null=True, blank=True, related_name="sent_mentions"
    )
    source = models.CharField(max_length=1000)
    target = models.CharField(max_length=1000)
    is_linked = models.BooleanField(default=True)
    is_withdrawn = models.BooleanField(default=False)
    # When the next message leaves. Empty while the other site knows everything.
    due_at = models.DateTimeField(null=True, blank=True, db_index=True)
    tries = models.PositiveSmallIntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["post", "target"], name="sent_from_post_once"),
            models.UniqueConstraint(fields=["page", "target"], name="sent_from_page_once"),
        ]

    def __str__(self) -> str:
        return self.target


class HourlyCount(models.Model):
    """How often something happened in one hour. The cache cannot count without losing some."""

    key = models.CharField(max_length=100)
    hour = models.DateTimeField()
    number = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["key", "hour"], name="one_count_per_hour")]

    def __str__(self) -> str:
        return f"{self.key}: {self.number}"

    @classmethod
    def admits(cls, key: str, limit: int) -> bool:
        """Count one more in this hour, unless `limit` is reached."""

        hour = timezone.now().replace(minute=0, second=0, microsecond=0)
        cls.objects.get_or_create(key=key, hour=hour)
        same = cls.objects.filter(key=key, hour=hour, number__lt=limit)
        return bool(same.update(number=models.F("number") + 1))

    @classmethod
    def take_back(cls, key: str) -> None:
        """Count one less, after admits() counted something that turned out not to matter."""

        last = cls.objects.filter(key=key, number__gt=0).order_by("-hour").values("pk")[:1]
        cls.objects.filter(pk__in=last).update(number=models.F("number") - 1)


class Link(models.Model):
    """A link in a menu of a blog, to one of its pages or to any address."""

    class Place(models.TextChoices):
        MENU = "menu", _("Main menu")
        FOOTER = "footer", _("Footer")
        SOCIAL = "social", _("Social media")

    site = models.ForeignKey(Site, on_delete=models.CASCADE, related_name="links")
    place = models.CharField(_("place"), max_length=10, choices=Place.choices)
    position = models.PositiveIntegerField(default=0)
    # Empty for a page that is called by its own title, and for a service.
    title = models.CharField(_("text"), max_length=60, blank=True)
    page = models.ForeignKey(
        Page, on_delete=models.CASCADE, null=True, blank=True, verbose_name=_("page")
    )
    url = models.CharField(_("address"), max_length=500, blank=True)
    # The key in social.SERVICES, for the icon. Other menus leave it empty.
    service = models.CharField(_("service"), max_length=20, blank=True)

    class Meta:
        ordering = ["position", "pk"]
        verbose_name = _("link")
        verbose_name_plural = _("links")
        constraints = [
            models.CheckConstraint(
                condition=models.Q(page__isnull=False, url="")
                | (
                    models.Q(page__isnull=True)
                    & ~models.Q(url="")
                    & (~models.Q(title="") | ~models.Q(service=""))
                ),
                name="link_has_one_target",
            ),
        ]

    def __str__(self) -> str:
        if self.service:
            return social.title(self.service, self.url)
        return self.title or (self.page.label if self.page else self.url)

    @property
    def icon(self) -> str:
        return social.icon(self.service) if self.service else ""


def image_path(image: Image, name: str) -> str:
    """A path that tells nothing about the image and cannot be guessed.

    Media is served without a sign-in, also the images of drafts.
    """

    return f"images/{secrets.token_urlsafe(16)}{Path(name).suffix}"


class ImageFile(PictureFieldFile):
    def get_picture_files_list(self) -> set[Picture]:
        # A variant would show the first frame only.
        return set() if cast(Image, self.instance).is_animated else super().get_picture_files_list()


class ImageFileField(PictureField):
    attr_class = ImageFile


class Folder(models.Model):
    """A folder for images in the studio. It changes no address, and readers never see it."""

    site = models.ForeignKey(Site, on_delete=models.CASCADE, related_name="folders")
    name = models.CharField(_("name"), max_length=60)

    class Meta:
        ordering = ["name"]
        verbose_name = _("folder")
        verbose_name_plural = _("folders")
        constraints = [
            models.UniqueConstraint(
                "site",
                Lower("name"),
                name="one_folder_per_name",
                violation_error_message=_("Another folder has this name."),
            ),
        ]

    def __str__(self) -> str:
        return self.name


class Image(Trashable):
    """An uploaded image. images.py admits, stores and shows them."""

    CREDIT_LENGTH = 200
    CREDIT_URL_LENGTH = 1000

    site = models.ForeignKey(Site, on_delete=models.CASCADE, related_name="images")
    uploaded_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="images",
        verbose_name=_("uploaded by"),
    )
    folder = models.ForeignKey(
        Folder,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="images",
        verbose_name=_("folder"),
    )
    # Variants of 300, 600, 900, 1200, 1800 and 2400 pixels, up to the width of the image.
    file = ImageFileField(
        upload_to=image_path,
        width_field="width",
        height_field="height",
        container_width=1200,
        grid_columns=4,
        file_types=["AVIF"],
        pixel_densities=[1, 2],
        db_index=True,
    )
    width = models.PositiveIntegerField(editable=False)
    height = models.PositiveIntegerField(editable=False)
    # At first the name of the uploaded file, to find the image again. Readers never see it.
    name = models.CharField(_("name"), max_length=100, blank=True)
    # What the image shows, for people who cannot see it. A caption belongs to the post.
    alt = models.CharField(_("description"), max_length=COVER_TEXT_LENGTH, blank=True)
    # Whom readers see as the source, wherever the image is.
    credit = models.CharField(_("credit"), max_length=CREDIT_LENGTH, blank=True)
    credit_url = models.URLField(_("link of the credit"), max_length=CREDIT_URL_LENGTH, blank=True)
    # Tells feed readers that a post changed, although nobody edited it.
    texts_changed_at = models.DateTimeField(null=True, editable=False)
    is_animated = models.BooleanField(default=False, editable=False)
    # Of the stored file, to find the same image again. "-" stands for a lost file.
    fingerprint = models.CharField(max_length=64, blank=True, editable=False)
    has_variants = models.BooleanField(default=False, editable=False)
    # From another site, for a block such as a link card. The media page leaves it out.
    is_fetched = models.BooleanField(default=False, editable=False)
    # Since when nothing shows a fetched image. tasks.prune_fetched_images() deletes it later.
    unused_since = models.DateTimeField(null=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    objects = TrashQuerySet.as_manager()

    class Meta:
        ordering = ["-created_at", "-pk"]
        indexes = [models.Index(fields=["site", "fingerprint"], name="image_by_fingerprint")]
        verbose_name = _("image")
        verbose_name_plural = _("images")

    def __str__(self) -> str:
        return self.name or f"{self.pk}"


class ImageUseQuerySet(models.QuerySet):
    def of(self, entry: Entry):
        return self.filter(**{"post" if isinstance(entry, Post) else "page": entry.pk})

    def add(self, entry: Entry, place: str, positions: Mapping[int, int | None]) -> None:
        """Note the images of a place by their number. Those of other sites are left out."""

        found = Image.objects.filter(site=entry.site_id, pk__in=positions)
        owner = {"post_id" if isinstance(entry, Post) else "page_id": entry.pk}
        rows = [
            self.model(image_id=number, place=place, position=positions[number], **owner)
            for number in found.values_list("pk", flat=True)
        ]
        self.bulk_create(rows, ignore_conflicts=True)

    def store(self, entry: Entry, place: str, positions: Mapping[int, int | None]) -> None:
        """Do the same, and delete the rows of all other images in this place."""

        known = dict(self.of(entry).filter(place=place).values_list("image", "position"))
        lost = [number for number in known if known[number] != positions.get(number, -1)]
        if lost:
            self.of(entry).filter(place=place, image__in=lost).delete()
        kept = known.keys() - set(lost)
        if new := {number: positions[number] for number in positions if number not in kept}:
            self.add(entry, place, new)


class ImageUse(models.Model):
    """An image that a post or page shows, so that nobody deletes it.

    Entry.save() keeps the rows of the present texts, and versions.py adds those of versions.
    """

    class Place(models.TextChoices):
        WORKING = "working"
        # What readers see, with the cover and the preview image.
        PUBLIC = "public"
        # A published version, which stays as long as its entry.
        VERSION = "version"

    image = models.ForeignKey(Image, on_delete=models.CASCADE, related_name="uses")
    # The constraints below begin with these two, so they need no index of their own.
    post = models.ForeignKey(
        Post, on_delete=models.CASCADE, null=True, related_name="image_uses", db_index=False
    )
    page = models.ForeignKey(
        Page, on_delete=models.CASCADE, null=True, related_name="image_uses", db_index=False
    )
    place = models.CharField(max_length=10, choices=Place.choices)
    # Among the images that somebody placed in the public text. Empty for all others.
    position = models.PositiveIntegerField(null=True)

    objects = ImageUseQuerySet.as_manager()

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(post=None) ^ models.Q(page=None), name="image_use_has_one_entry"
            ),
            models.UniqueConstraint(fields=["post", "place", "image"], name="image_of_post_once"),
            models.UniqueConstraint(fields=["page", "place", "image"], name="image_of_page_once"),
        ]

    def __str__(self) -> str:
        return f"{self.image_id} {self.place}"
