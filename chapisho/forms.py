# SPDX-License-Identifier: AGPL-3.0-or-later
from django import forms
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _
from ithibati import conf
from ithibati.validators import AddressValidator

from chapisho.invitations import open_invitations
from chapisho.models import Domain, Membership, Site, User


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
