# SPDX-License-Identifier: AGPL-3.0-or-later
import hashlib
import json
import re
import unicodedata
from datetime import datetime
from typing import Any, cast
from urllib.parse import urlsplit

from django import forms
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import UploadedFile
from django.core.validators import FileExtensionValidator
from django.db.models import QuerySet
from django.template.loader import render_to_string
from django.utils import timezone, translation
from django.utils.functional import Promise
from django.utils.translation import gettext_lazy as _
from django.utils.translation import pgettext_lazy
from ithibati import conf
from ithibati.validators import AddressValidator

from chapisho import site_icon, cards, content, images, passwords, social, theme
from chapisho.blog import list_url
from chapisho.descriptions import DescriptionField
from chapisho.invitations import open_invitations
from chapisho.models import (
    SLUG_LENGTH,
    Installation,
    Domain,
    Entry,
    Folder,
    Image,
    Link,
    MastodonAccount,
    MastodonStatus,
    Membership,
    Page,
    Post,
    ProfileLink,
    Series,
    Site,
    Tag,
    User,
    called,
    clean_name,
)


# For a password that readers get, so nobody's own one belongs into the field.
# HTML knows `autocomplete` alone. Each password manager has an attribute of its own.
PASSWORD_ATTRS = {
    "autocomplete": "new-password",
    "data-1p-ignore": True,
    "data-bwignore": True,
    # Dashlane
    "data-form-type": "other",
    # LastPass
    "data-lpignore": "true",
}


class PageField(forms.ModelChoiceField):
    def label_from_instance(self, obj: Page) -> str:
        return obj.label


class SiteForm(forms.ModelForm):
    class Meta:
        model = Site
        fields = ("name", "description", "language", "time_zone")
        field_classes = {"description": DescriptionField}  # noqa: RUF012
        help_texts = {  # noqa: RUF012
            "description": _("It stands above the latest posts, and search engines can show it.")
        }


class StartPageForm(forms.ModelForm):
    class Meta:
        model = Site
        fields = ("start_page",)
        field_classes = {"start_page": PageField}  # noqa: RUF012

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        site = self.instance

        # The present one stays a choice, also while it is a draft or in the trash.
        pages = Page.everything.filter(site=site)
        shown = pages.filter(pk__in=Page.objects.filter(site=site).public())
        field = cast(PageField, self.fields["start_page"])
        field.queryset = (
            (shown | pages.filter(pk=site.start_page_id)).with_drafts().order_by("draft__title")
        )
        field.empty_label = _("Latest posts")

    def clean_start_page(self) -> Page | None:
        page = self.cleaned_data["start_page"]
        others = Page.objects.filter(site=self.instance, slug="blog")
        if page and others.exists():
            message = _("Please give your page at /blog/ another address first.")
            raise ValidationError(message)
        return page


class WritingForm(forms.ModelForm):
    class Meta:
        model = Site
        fields = ("requires_alt_texts",)


class AccessForm(forms.ModelForm):
    """The password in front of the blog. The form never holds the stored hash."""

    password = forms.CharField(
        label=_("Password"),
        max_length=100,
        required=False,
        widget=forms.PasswordInput(render_value=True, attrs=PASSWORD_ATTRS),
        help_text=_(
            "Without one, everybody can read the blog. Nobody can look the password up later,"
            " so note it down."
        ),
    )
    removes_password = forms.BooleanField(label=_("Remove the password"), required=False)

    class Meta:
        model = Site
        fields = ()

    def clean(self) -> dict[str, Any]:
        details = super().clean() or self.cleaned_data
        if not self.errors:
            self.instance.password = passwords.changed(self.instance.password, details)
        return details


class ThemeForm(forms.Form):
    """The settings that a theme declares, in its own words."""

    def __init__(self, found: theme.Theme, stored: object, data: Any = None):
        super().__init__(data, initial=found.values(stored), prefix="theme")
        self.theme = found
        for setting in found.settings:
            if setting.type == "image":
                # A form of its own stores each image at once.
                continue
            if setting.type == "switch":
                field = forms.BooleanField(required=False)
            elif setting.type == "color":
                widget = forms.ColorInput({"list": "theme-colors"})
                # The field searches for the pattern, and CSS after a color would pass.
                whole = rf"\A{theme.COLOR.pattern}\Z"
                field = forms.RegexField(whole, widget=widget)
            else:
                names = [(each, found.text(setting.choice_key(each))) for each in setting.choices]
                field = forms.ChoiceField(choices=names, widget=forms.RadioSelect)
            field.label, field.help_text = found.text(setting.label_key), found.hint(setting)
            self.fields[setting.key] = field

        defaults = found.values(None)
        self.has_defaults = all(self.initial[key] == defaults[key] for key in self.fields)


class ThemeImageForm(forms.Form):
    """One image that a theme asks for, such as a logo."""

    def __init__(self, found: theme.Theme, setting: theme.Setting, *data: Any):
        super().__init__(*data, prefix="theme")
        self.key = setting.key
        self.fields[setting.key] = forms.FileField(
            label=found.text(setting.label_key),
            help_text=found.hint(setting),
            widget=DropAreaInput("rounded-xl"),
        )

    @property
    def field(self) -> forms.BoundField:
        return self[self.key]


class CoversForm(forms.ModelForm):
    class Meta:
        model = Site
        fields = ("shows_covers",)


class AuthorsForm(forms.ModelForm):
    class Meta:
        model = Site
        fields = ("shows_authors",)


class VerificationForm(forms.ModelForm):
    class Meta:
        model = Site
        fields = ("verifies_authors",)


class InstallationForm(forms.ModelForm):
    class Meta:
        model = Installation
        fields = ("allows_theme_plugins",)


class FramesForm(forms.ModelForm):
    class Meta:
        model = Site
        fields = ("frames_wait",)


class ServerField(forms.CharField):
    def to_python(self, value: Any) -> str:
        text = super().to_python(value) or ""
        if "://" not in text:
            text = f"https://{text.removeprefix('@').partition('/')[0].rpartition('@')[2]}"
        try:
            return str(urlsplit(text).hostname or "")
        except ValueError:
            return ""


class MastodonForm(forms.ModelForm):
    """The server of an account. People also write the address of a page or of the account."""

    class Meta:
        model = MastodonAccount
        fields = ("server",)
        field_classes = {"server": ServerField}  # noqa: RUF012
        labels = {"server": _("Your server")}  # noqa: RUF012
        help_texts = {"server": _("Such as mastodon.social, or your whole address there.")}  # noqa: RUF012


class MastodonDefaultForm(forms.ModelForm):
    class Meta:
        model = MastodonAccount
        fields = ("shares_by_default",)
        help_texts = {  # noqa: RUF012
            "shares_by_default": _("The details of each post still offer the choice.")
        }


class AIBotsForm(forms.ModelForm):
    EXPLANATIONS = {  # noqa: RUF012
        Site.AIBots.IGNORE: _("AI bots get the same pages as everybody else."),
        Site.AIBots.BLOCK: _(
            "Bots that train AI models, feed AI search engines or fetch pages for assistants "
            "get nothing. A bot that hides what it is still gets through."
        ),
        Site.AIBots.SUPPORT: _("AI bots get your texts as Markdown, which they read more easily."),
    }

    class Meta:
        model = Site
        fields = ("ai_bots", "ai_assistants")
        widgets = {"ai_bots": forms.RadioSelect}  # noqa: RUF012

    def explained(self) -> list[tuple[Any, Any]]:
        """Each radio button with a sentence about what it does."""

        return [(radio, self.EXPLANATIONS[radio.data["value"]]) for radio in self["ai_bots"]]


class LineField(forms.CharField):
    """Text without line breaks, whatever its field in the browser accepts."""

    def to_python(self, value: Any) -> str:
        return content.one_line(super().to_python(value) or "")


class DropAreaInput(forms.FileInput):
    """A file input that lies unseen over a picture, inside an element with data-drop-area."""

    def __init__(self, shape: str = "rounded-full", accept: str = "image/*"):
        classes = f"peer absolute inset-0 z-1 size-full cursor-pointer opacity-0 {shape}"
        super().__init__(attrs={"accept": accept, "autocomplete": "off", "class": classes})


class UploadThemeForm(forms.Form):
    theme_file = forms.FileField(
        widget=DropAreaInput("rounded-xl", ".zip,application/zip"),
        validators=[FileExtensionValidator(["zip"])],
        help_text=_(
            "Choose a ZIP file or drop it here."
            " The download of a theme is a good start for your own."
        ),
    )


def too_small(width: int, height: int) -> ValidationError:
    limit = {"width": width, "height": height}
    return ValidationError(_("The image needs at least %(width)d x %(height)d pixels.") % limit)


def clean_image(upload: UploadedFile, width: int, height: int) -> images.CleanImage:
    """The image without its metadata, for cards.py.

    Raises ValidationError if it is smaller than this or cannot be drawn.
    """

    cleaned = images.clean_upload(upload)
    if cleaned.size[0] < width or cleaned.size[1] < height:
        raise too_small(width, height)

    try:
        # The frames of a GIF are not decoded before.
        cards.cropped(cleaned.file.read(), (width, height))
    except images.DAMAGED as error:
        raise images.unusable() from error
    cleaned.file.seek(0)
    return cleaned


class PhotoForm(forms.Form):
    SIDE = 400
    MIN_SIDE = 200

    photo = forms.FileField(
        widget=DropAreaInput,
    )

    def clean_photo(self) -> ContentFile:
        """The middle of the image, as a small JPEG."""

        cleaned = clean_image(self.cleaned_data["photo"], self.MIN_SIDE, self.MIN_SIDE)
        square = cards.cropped(cleaned.file.read(), (self.SIDE, self.SIDE))
        return ContentFile(cards.jpeg(square))


class IconForm(forms.Form):
    MIN_SIDE = 96

    icon = forms.FileField(
        widget=DropAreaInput("rounded-2xl"),
        help_text=_(
            "A logo or a photo of you, best as a square of at least 512 x 512 pixels. Browsers"
            " show it in the tab, and feed readers beside your posts. Some themes show it on the"
            " blog too."
        ),
    )

    def clean_icon(self) -> ContentFile:
        cleaned = clean_image(self.cleaned_data["icon"], self.MIN_SIDE, self.MIN_SIDE)
        return ContentFile(site_icon.square(cleaned.file.read()))


class ProfileForm(forms.ModelForm):
    name = LineField(
        label=_("Name"),
        max_length=User.NAME_LENGTH,
        required=False,
        help_text=_("Without one, no blog names you. Your username never appears there."),
    )
    bio = LineField(
        label=_("A sentence about you"),
        max_length=User.BIO_LENGTH,
        required=False,
        widget=forms.Textarea(attrs={"rows": 2}),
        help_text=_("Such as “Hikes and takes photos in Scotland.”"),
    )

    slug = forms.SlugField(
        label=_("Address of your author page"),
        max_length=SLUG_LENGTH,
        required=False,
        widget=forms.TextInput(attrs={"autocomplete": "off"}),
        help_text=_(
            "All your posts stand there, such as at /author/ada/. Clear the field to make a new"
            " address from your name."
        ),
    )

    class Meta:
        model = User
        fields = ("name", "slug", "bio")

    def clean_slug(self) -> str | None:
        # The address of a page is lower case, as those of tags and posts are.
        slug = self.cleaned_data["slug"].lower()
        if self.instance.is_taken(slug):
            raise ValidationError(_("The page of another person has this address."))
        return slug or None

    def clean(self) -> dict[str, Any]:
        data = super().clean() or self.cleaned_data
        if data.get("name") and "slug" in data and not data["slug"]:
            data["slug"] = User(pk=self.instance.pk, name=data["name"]).free_slug()
        return data


class CardForm(forms.ModelForm):
    """How the images look that other sites show with a link."""

    background = forms.FileField(
        label=_("Image"),
        required=False,
        widget=DropAreaInput("rounded-xl"),
        help_text=_("Best with 1200 x 630 pixels or more. It gets darker behind the title."),
    )

    class Meta:
        model = Site
        fields = ("card_style", "card_palette", "card_label", "card_photo")
        widgets = {"card_style": forms.RadioSelect, "card_palette": forms.RadioSelect}  # noqa: RUF012

    def clean_background(self) -> images.CleanImage | None:
        upload = self.cleaned_data["background"]
        # With another style, the page hides the field and what is wrong with the file.
        if upload is None or self.cleaned_data.get("card_style") != Site.CardStyle.BACKGROUND:
            return None

        return clean_image(upload, cards.MIN_WIDTH, cards.MIN_HEIGHT)

    def clean(self) -> dict[str, Any]:
        data = super().clean() or self.cleaned_data
        is_missing = not data.get("background") and not self.instance.card_background_id
        if data.get("card_style") == Site.CardStyle.BACKGROUND and is_missing:
            # An unusable file has its own message.
            if "background" not in self.errors:
                error = ValidationError(_("Choose an image."), code="required")
                self.add_error("background", error)
        return data


class AddressForm(forms.ModelForm):
    """A form with the address `url`, which people may type without its technical part."""

    def typed_url(self) -> str:
        # Copied text may bring invisible marks along, such as for its direction.
        typed = self.cleaned_data["url"]
        return "".join(each for each in typed if unicodedata.category(each) != "Cf").strip()

    def clean_url(self) -> str:
        url = self.typed_url()
        # What people type without the technical part.
        if re.fullmatch(r"[^\s@/:]+@[^\s@/:]+\.[^\s@/:]+", url):
            url = f"mailto:{url}"
        elif re.fullmatch(r"[^\s@/:]+\.[^\s@/:]+(:\d+)?(/\S*)?", url):
            url = f"https://{url}"

        try:
            urlsplit(url)
            is_usable = not url or (content.SAFE_URL.match(url) and not re.search(r"\s", url))
        except ValueError:
            is_usable = False
        if not is_usable:
            raise ValidationError(_("This is no address of a page."))
        return url


class MenuLinkForm(AddressForm):
    """A link in the menu `place`."""

    def __init__(self, *args, site: Site, place: str, **kwargs):
        link = Link(site=site, place=place)
        super().__init__(*args, instance=link, prefix=place, **kwargs)


class GroupedSelect(forms.Select):
    """Draws a line between the groups. Django gives each one a heading, or shows no border."""

    template_name = "studio/_grouped_select.html"


class TargetIterator(forms.models.ModelChoiceIterator):
    def __iter__(self):
        empty, *pages = super().__iter__()
        groups = [list(TargetField.LISTS.items()), pages, [empty]]
        return iter([("", group) for group in groups if group])


class TargetField(PageField):
    """A page of the site, or a list of its posts."""

    # By the name of the route.
    LISTS = {  # noqa: RUF012
        "blog": _("Latest posts"),
        "archive": _("Archive"),
        "photos": _("Photos"),
        "search": pgettext_lazy("page of a blog", "Search"),
    }
    iterator = TargetIterator
    widget = GroupedSelect

    def clean(self, value: Any) -> Any:
        return value if value in self.LISTS else super().clean(value)


class LinkForm(MenuLinkForm):
    """A link to a page of the site or to another address."""

    class Meta:
        model = Link
        fields = ("page", "url", "title")
        field_classes = {"page": TargetField}  # noqa: RUF012

    def __init__(self, *args, site: Site, **kwargs):
        super().__init__(*args, site=site, **kwargs)

        pages = cast(PageField, self.fields["page"])
        pages.queryset = (
            Page.objects.filter(site=site).written().with_drafts().order_by("draft__title")
        )
        pages.empty_label = _("Another address")
        self.fields["title"].help_text = _("Leave it empty to use the title of the page.")

    def clean_url(self) -> str:
        # The form hides the address then, with whatever somebody has typed before.
        return "" if self.cleaned_data.get("page") else super().clean_url()

    def clean(self) -> dict[str, Any]:
        data = super().clean() or self.cleaned_data
        if "url" in self.errors or "page" in self.errors:
            return data

        if not data.get("page") and not data.get("url"):
            raise ValidationError({"page": _("Choose a page or enter an address.")})
        if (name := data.get("page")) in TargetField.LISTS:
            # That of the blog leads to its start while the posts are there.
            data["page"], data["url"] = None, list_url(name, 1)
            with translation.override(self.instance.site.language):
                data["title"] = data.get("title") or (
                    "Blog" if name == "blog" else str(TargetField.LISTS[name])
                )
        if data.get("url") and not data.get("title") and "title" not in self.errors:
            raise ValidationError({"title": _("This field is required.")})
        return data


class ServiceForm(AddressForm):
    """A link that shows the icon of a service. The address alone is enough for most of them."""

    service = forms.ChoiceField(
        label=_("Service"),
        required=False,
        choices=[
            ("", _("Automatic")),
            *((name, service.label) for name, service in social.SERVICES.items()),
        ],
        help_text=_("The address usually tells it. Choose one if the wrong icon appears."),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["url"].required = True
        self.fields["url"].help_text = _("Such as your profile at Mastodon or GitHub.")

    def typed_url(self) -> str:
        return social.profile_url(super().typed_url())

    def clean(self) -> dict[str, Any]:
        data = super().clean() or self.cleaned_data
        if self.errors:
            return data

        data["service"] = data["service"] or social.detect(data["url"])
        return data


class SocialLinkForm(ServiceForm, MenuLinkForm):
    class Meta:
        model = Link
        fields = ("url", "service")


class ProfileLinkForm(ServiceForm):
    class Meta:
        model = ProfileLink
        fields = ("url", "service")


class DomainForm(forms.ModelForm):
    class Meta:
        model = Domain
        fields = ("host",)


class DeleteSiteForm(forms.Form):
    """Asks for the site's name, so nobody deletes the wrong one."""

    name = forms.CharField(label=_("Name of the site"))

    def __init__(self, *args, site: Site, **kwargs):
        super().__init__(*args, **kwargs)
        self.site = site
        self.fields["name"].widget.attrs["autocomplete"] = "off"

    def clean_name(self) -> str:
        # HTML shows several spaces as one, so the reader cannot type them as stored.
        if self.cleaned_data["name"].split() != self.site.name.split():
            raise ValidationError(_("This is not the name of the site."))
        return self.cleaned_data["name"]


# What the rights of each role in rights.py mean for a person.
ROLE_HINTS = {
    Membership.Role.ADMIN: _("Changes everything on the site, except its domains."),
    Membership.Role.EDITOR: _("Writes and publishes every post and page."),
    Membership.Role.AUTHOR: _("Writes and publishes their own posts."),
    Membership.Role.CONTRIBUTOR: _("Writes drafts of their own and submits them for review."),
}


class InvitationForm(forms.Form):
    """Invites a person to a site, by the address of addressed accounts or else by a note.

    An account elsewhere stays unmentioned, since a site admin sees only their own sites.
    """

    identifier = forms.EmailField(
        label=_("Email address"), max_length=254, validators=[AddressValidator()]
    )
    note = forms.CharField(label=_("Whom is the link for?"), max_length=500)
    role = forms.ChoiceField(
        label=_("Role"),
        choices=Membership.Role.choices,
        initial=Membership.Role.AUTHOR,
    )

    def __init__(self, *args, site: Site, **kwargs):
        super().__init__(*args, **kwargs)
        self.site = site

        role = self.fields["role"]
        # add_form.mjs goes back to it. The first choice is the admin.
        role.widget.attrs["data-default"] = role.initial
        hints = [(each.label, ROLE_HINTS[each]) for each in Membership.Role]
        role.help_text = render_to_string("studio/_role_hints.html", {"hints": hints})

        if conf.identifier() == "email":
            del self.fields["note"]
            self.fields["identifier"].widget.attrs["autocomplete"] = "off"
        else:
            del self.fields["identifier"]

    def clean_identifier(self) -> str:
        address = User.normalize_username(self.cleaned_data["identifier"])
        if Membership.objects.filter(site=self.site, user__email=address).exists():
            raise ValidationError(_("This person already belongs to the site."))

        if open_invitations(self.site).filter(invitation__identifier=address).exists():
            raise ValidationError(_("An open invitation names this address already."))

        return address


class RoleForm(forms.ModelForm):
    class Meta:
        model = Membership
        fields = ("role",)


class NameForm(forms.ModelForm):
    """The name of something that its site has only once, whatever the case."""

    # The error for a name that another one has.
    taken: str | Promise

    def clean_name(self) -> str:
        name = clean_name(self.cleaned_data["name"])
        others = self._meta.model.objects.filter(site=self.instance.site_id)
        if called(others.exclude(pk=self.instance.pk), name).exists():
            raise ValidationError(str(self.taken))
        return name


class FolderForm(NameForm):
    taken = _("Another folder has this name.")

    class Meta:
        model = Folder
        fields = ("name",)


class TagForm(NameForm):
    taken = _("Another tag has this name.")

    class Meta:
        model = Tag
        fields = ("name", "description")
        field_classes = {"description": DescriptionField}  # noqa: RUF012
        help_texts = {  # noqa: RUF012
            "description": _("The page of the tag can show it, and so can search engines.")
        }


class SeriesForm(NameForm):
    taken = _("Another series has this name.")

    class Meta:
        model = Series
        fields = ("name", "description", "shows_box")
        field_classes = {"description": DescriptionField}  # noqa: RUF012
        help_texts = {  # noqa: RUF012
            "description": _("The page of the series can show it, and so can search engines."),
            "shows_box": _("A post that holds the box in its text shows it only there."),
        }


def details_version(entry: Entry) -> str:
    """A key of the stored details. It changes when somebody else changes one of them."""

    # With their names, since the form sends names and a tag may be renamed.
    tags = sorted((tag.pk, tag.name) for tag in entry.tags.all()) if isinstance(entry, Post) else []
    of_post = (
        (
            *(entry.reference, entry.reference_kind, entry.is_unlisted, entry.password),
            *(entry.shares_on_mastodon, entry.mastodon_text, entry.series_id),
        )
        if isinstance(entry, Post)
        else ()
    )
    details = json.dumps(
        [
            *(entry.status, entry.slug, str(entry.published_at)),
            *(tags, of_post, entry.card_image_id, entry.card_is_drawn),
            *(entry.share_title, entry.share_description),
            # A tab from before a restoration does not show the details that wait.
            entry.restored_from_id,
        ]
    )
    return hashlib.sha256(details.encode()).hexdigest()[:16]


class PublicationDateField(forms.DateTimeField):
    """A date in minutes. Sent back unchanged, it stays the stored date."""

    FORMAT = "%Y-%m-%dT%H:%M"
    widget = forms.DateTimeInput(attrs={"type": "datetime-local"}, format=FORMAT)
    stored: datetime | None = None

    def to_python(self, value: Any) -> datetime | None:
        # Parsing would drop the seconds, and refuse the repeated hour when summer time ends.
        if self.stored and value == timezone.localtime(self.stored).strftime(self.FORMAT):
            return self.stored

        date = super().to_python(value)
        # Python cannot load every date that PostgreSQL stores.
        if date and not 1900 <= date.year <= 2999:
            raise ValidationError(_("Choose a date between 1900 and 2999."))
        return date


class PageURLField(forms.URLField):
    default_validators = [content.check_page_url]  # noqa: RUF012

    def widget_attrs(self, widget: forms.Widget) -> dict[str, Any]:
        return {**super().widget_attrs(widget), "placeholder": "https://"}


class CardImageField(forms.ModelChoiceField):
    def clean(self, value: Any) -> Image | None:
        image = super().clean(value)
        if image and (image.width < cards.MIN_WIDTH or image.height < cards.MIN_HEIGHT):
            raise too_small(cards.MIN_WIDTH, cards.MIN_HEIGHT)
        return image


class ImageForm(forms.ModelForm):
    """The name and the texts of an image."""

    class Meta:
        model = Image
        fields = ("name", "alt", "credit", "credit_url")
        field_classes = {  # noqa: RUF012
            "name": LineField,
            "alt": LineField,
            "credit": LineField,
            "credit_url": PageURLField,
        }
        widgets = {"alt": forms.Textarea(attrs={"rows": 4})}  # noqa: RUF012
        help_texts = {  # noqa: RUF012
            "alt": _("For people who cannot see the image."),
            "credit": _("Author, photographer"),
        }

    def __init__(self, *args, is_locked: bool = False, **kwargs):
        # The media page has other fields around the dialog.
        super().__init__(*args, auto_id="image-%s", **kwargs)
        # Only the studio shows the name.
        for name in self.fields.keys() - {"name"}:
            self.fields[name].disabled = is_locked

    def clean(self) -> dict[str, Any]:
        cleaned = super().clean() or self.cleaned_data
        if cleaned.get("credit_url") and cleaned.get("credit") == "":
            self.add_error("credit", _("The link needs a text."))
        # Nobody but the studio sees the name.
        if set(self.changed_data) - {"name"}:
            self.instance.texts_changed_at = timezone.now()
        return cleaned


class LinkPostForm(forms.Form):
    """The page of another site that a new link shares."""

    reference = PageURLField(
        label=_("Address of the page"),
        max_length=1000,
        help_text=_("The draft starts with the title of the page. You can change it."),
    )


class NewSeriesForm(SeriesForm):
    """A series that has no posts yet. The page of the series offers the rest."""

    class Meta(SeriesForm.Meta):
        fields = ("name", "description")


# The choice that asks for a name.
NEW_SERIES = "new"


class DetailsForm(forms.Form):
    """The address, the tags and the date of an entry. The editor saves its text."""

    slug = forms.SlugField(
        label=_("Address"),
        max_length=100,
        required=False,
        # The browser would restore the suggestion, which then looks like a choice.
        # The template asks whether the placeholder shows.
        widget=forms.TextInput(attrs={"autocomplete": "off", "placeholder": " "}),
        help_text=_("Follows the title until you change it. Clear it to follow again."),
    )
    tags = forms.CharField(
        label=_("Tags"),
        required=False,
        # The browser would restore names that nobody saved.
        widget=forms.TextInput(attrs={"autocomplete": "off"}),
        help_text=_("Enter or a comma adds a tag."),
    )
    series = forms.ChoiceField(
        label=_("Series"),
        required=False,
        help_text=_(
            "Usually a box with all parts stands at the end. To put it elsewhere, type /series"
            " in the text."
        ),
    )
    new_series = LineField(
        label=_("Name of the new series"),
        max_length=Series.NAME_LENGTH,
        required=False,
        widget=forms.TextInput(attrs={"autocomplete": "off"}),
    )
    published_at = PublicationDateField(
        label=_("Publication date"),
        required=False,
        help_text=_("Empty means at once. A later date plans the publication."),
    )

    visibility = forms.ChoiceField(
        label=_("Who can read the post"),
        choices=[("public", _("Everyone")), ("unlisted", _("Only with the link"))],
        # A page from before a deploy does not send it.
        required=False,
        help_text=_(
            "Only with the link means that the blog, its feeds and search engines do not list"
            " the post. Without a password, everyone with the link can read it."
        ),
    )
    password = forms.CharField(
        label=_("Password"),
        max_length=100,
        required=False,
        # A refused form keeps the input.
        widget=forms.PasswordInput(render_value=True, attrs=PASSWORD_ATTRS),
        help_text=_(
            "Optional. A shared link then shows no preview. Nobody can look the password up"
            " later, so note it down."
        ),
    )
    removes_password = forms.BooleanField(label=_("Remove the password"), required=False)

    shares_on_mastodon = forms.BooleanField(label=_("Share on Mastodon"), required=False)
    mastodon_text = forms.CharField(
        label=_("Text of your own"),
        max_length=5000,
        required=False,
        widget=forms.Textarea(attrs={"rows": 4}),
        help_text=_("Stands there instead of the words of the post. The link follows by itself."),
    )

    card_image = CardImageField(
        queryset=Image.objects.none(),
        required=False,
        widget=forms.HiddenInput,
        error_messages={"invalid_choice": _("This image no longer exists.")},
    )
    card_is_drawn = forms.BooleanField(required=False, widget=forms.HiddenInput)
    # card.mjs shows as placeholders what stands there without them.
    share_title = LineField(
        label=_("Headline"),
        max_length=Entry.TITLE_LENGTH,
        required=False,
        widget=forms.TextInput(attrs={"autocomplete": "off"}),
    )
    share_description = LineField(
        label=_("Description"),
        max_length=Entry.EXCERPT_LENGTH,
        required=False,
        widget=forms.Textarea(attrs={"rows": 3}),
    )

    reference = PageURLField(
        label=_("Address of the page"),
        max_length=1000,
        required=False,
        help_text=_("The other site learns about your post."),
    )
    reference_kind = forms.ChoiceField(
        label=_("Kind"),
        choices=Post.Reference.choices,
        required=False,
    )

    def __init__(
        self,
        *args,
        entry: Entry,
        may_publish: bool,
        usable_images: QuerySet[Image],
        held: dict[str, Any] | None = None,
        **kwargs,
    ):
        """`held` are the details of an earlier version, which stand in the place of the stored."""

        initial = {
            "slug": entry.slug,
            "published_at": entry.published_at,
            "card_image": entry.card_image_id,
            # A hidden field would send False as a word.
            "card_is_drawn": "on" if entry.card_is_drawn else "",
            "share_title": entry.share_title,
            "share_description": entry.share_description,
        }
        if isinstance(entry, Post):
            initial["tags"] = ", ".join(tag.name for tag in entry.tags.all())
            initial["series"] = entry.series_id or ""
            initial["reference"] = entry.reference
            initial["reference_kind"] = entry.reference_kind
            initial["visibility"] = "unlisted" if entry.is_unlisted else "public"
            initial["mastodon_text"] = entry.mastodon_text
            initial["shares_on_mastodon"] = entry.shares_on_mastodon
        super().__init__(*args, initial=initial | (held or {}), **kwargs)

        self.entry = entry
        access = ("visibility", "password", "removes_password")
        # media.delete_images() waits for the lock, and then finds the image in use.
        found = usable_images.select_for_update(of=("self",), no_key=True)
        cast(forms.ModelChoiceField, self.fields["card_image"]).queryset = found
        if entry.status == Entry.Status.PUBLISHED:
            self.fields["slug"].help_text = _("Clear it to make a new one from the title.")
        if not isinstance(entry, Post):
            for name in ("tags", "series", "new_series", "reference", "reference_kind", *access):
                del self.fields[name]
        else:
            known = Series.objects.filter(site=entry.site_id).values_list("pk", "name")
            choices = [("", _("No series")), *known, (NEW_SERIES, _("New series …"))]
            cast(forms.ChoiceField, self.fields["series"]).choices = choices
        if isinstance(entry, Post) and entry.kind == Post.Kind.LINK:
            self.fields["reference"].required = True
            # A link always shares its page.
            del self.fields["reference_kind"]
        self.leave_out_mastodon(may_publish=may_publish)
        if may_publish:
            cast(PublicationDateField, self.fields["published_at"]).stored = entry.published_at
        else:
            del self.fields["published_at"]
            for name in access:
                self.fields.pop(name, None)

    def leave_out_mastodon(self, *, may_publish: bool) -> None:
        """Keep only the fields that have a meaning for the post."""

        self.status = None
        account = None
        if isinstance(self.entry, Post) and may_publish and not self.entry.site.password:
            account = MastodonAccount.objects.filter(site=self.entry.site_id).first()
        if account is None:
            del self.fields["shares_on_mastodon"], self.fields["mastodon_text"]
            return

        # What Mastodon has already. The template shows it.
        self.status = MastodonStatus.objects.filter(post=self.entry.pk).first()
        if self.status and self.status.status_id:
            del self.fields["shares_on_mastodon"]
        elif self.initial["shares_on_mastodon"] is None:
            # Nobody expects an old post there because of a small correction.
            is_new = not self.entry.is_reachable
            self.initial["shares_on_mastodon"] = account.shares_by_default and is_new

    def clean(self) -> dict[str, Any]:
        """`series` becomes the chosen one, the name of a new one or None."""

        cleaned = super().clean() or self.cleaned_data
        if "series" in cleaned:
            chosen, name = cleaned["series"], cleaned.get("new_series")
            if chosen == NEW_SERIES and name == "":
                self.add_error("new_series", _("A new series needs a name."))
            is_known = chosen and chosen != NEW_SERIES
            known = Series.objects.filter(pk=chosen).first() if is_known else None
            cleaned["series"] = name if chosen == NEW_SERIES else known
        return cleaned

    def clean_tags(self) -> list[str]:
        names = [name.strip() for name in self.cleaned_data["tags"].split(",")]
        limit = Tag.NAME_LENGTH
        for name in names:
            if len(name) > limit:
                raise ValidationError(
                    _("A tag can have up to %(limit)d characters.") % {"limit": limit}
                )
        return names
