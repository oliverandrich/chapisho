# SPDX-License-Identifier: AGPL-3.0-or-later
import hashlib
import json
from datetime import datetime
from typing import Any, cast

from django import forms
from django.core.exceptions import ValidationError
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from ithibati import conf
from ithibati.validators import AddressValidator

from chapisho.invitations import open_invitations
from chapisho.models import Domain, Entry, Membership, Post, Site, Tag, User


class SiteForm(forms.ModelForm):
    class Meta:
        model = Site
        fields = ("name", "language", "time_zone")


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


class InvitationForm(forms.Form):
    """Invites a person to a site, by the address of addressed accounts or else by a note.

    An account elsewhere stays unmentioned, since a site admin sees only their own sites.
    """

    identifier = forms.EmailField(
        label=_("Email address"), max_length=254, validators=[AddressValidator()]
    )
    note = forms.CharField(label=_("Whom is the link for?"), max_length=500)
    role = forms.ChoiceField(
        label=_("Role"), choices=Membership.Role.choices, initial=Membership.Role.CONTRIBUTOR
    )

    def __init__(self, *args, site: Site, **kwargs):
        super().__init__(*args, **kwargs)
        self.site = site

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


def details_version(entry: Entry) -> str:
    """A key of the stored details. It changes when somebody else changes one of them."""

    tags = sorted(tag.pk for tag in entry.tags.all()) if isinstance(entry, Post) else []
    details = json.dumps([entry.status, entry.slug, str(entry.published_at), tags])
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


class DetailsForm(forms.Form):
    """The address, the tags and the date of an entry. The editor saves its text."""

    slug = forms.SlugField(
        label=_("Address"),
        max_length=100,
        required=False,
        help_text=_("Leave it empty to make one from the title."),
    )
    tags = forms.CharField(
        label=_("Tags"), required=False, help_text=_("Separate them with commas.")
    )
    published_at = PublicationDateField(
        label=_("Publication date"),
        required=False,
        help_text=_("Leave it empty to publish at once. A later date plans the publication."),
    )

    def __init__(self, *args, entry: Entry, may_publish: bool, **kwargs):
        initial = {"slug": entry.slug, "published_at": entry.published_at}
        if isinstance(entry, Post):
            initial["tags"] = ", ".join(tag.name for tag in entry.tags.all())
        super().__init__(*args, initial=initial, **kwargs)

        self.entry = entry
        if isinstance(entry, Post):
            self.fields["slug"].help_text = _(
                "Leave it empty to make one from the title. The address ends with %(code)s."
            ) % {"code": f"-{entry.code}"}
        else:
            del self.fields["tags"]
        if may_publish:
            cast(PublicationDateField, self.fields["published_at"]).stored = entry.published_at
        else:
            del self.fields["published_at"]

    def clean_tags(self) -> list[str]:
        names = [name.strip() for name in self.cleaned_data["tags"].split(",")]
        limit = Tag.NAME_LENGTH
        for name in names:
            if len(name) > limit:
                raise ValidationError(
                    _("A tag can have up to %(limit)d characters.") % {"limit": limit}
                )
        return names
