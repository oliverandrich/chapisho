# SPDX-License-Identifier: AGPL-3.0-or-later
from django import forms
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _

from chapisho.models import Domain, Site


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
