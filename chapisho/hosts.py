# SPDX-License-Identifier: AGPL-3.0-or-later
"""Host names of the sites, in the form browsers send them."""

import idna
from django.core.validators import DomainNameValidator, RegexValidator
from django.db import models
from django.utils.translation import gettext_lazy as _


def normalize_host(value: str) -> str:
    """Lower case, in Punycode, without the root dot. The validator refuses an invalid name."""

    host = value.strip().lower()
    try:
        # The root dot goes last, since the encoding turns other full stops into dots.
        return idna.encode(host, uts46=True).decode("ascii").removesuffix(".")
    except idna.IDNAError:
        # Two dots stay, so the validator refuses them.
        return host if host.endswith("..") else host.removesuffix(".")


class HostField(models.CharField):
    """A normalized host name without scheme and port. Lookups normalize their value too."""

    default_validators = [
        DomainNameValidator(accept_idna=False),
        # Browsers read a name with a numeric last label as an IP address.
        RegexValidator(
            r"\.(0x[0-9a-f]*|[0-9]+)$",
            _("Enter a domain name, not an IP address."),
            inverse_match=True,
        ),
    ]

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("max_length", 253)
        super().__init__(*args, **kwargs)

    def to_python(self, value):
        value = super().to_python(value)
        return normalize_host(value) if value else value


def covering_hosts(host: str) -> list[str]:
    """`host` itself and each one above it, such as `example.org` for `blog.example.org`.

    Its address with "www." counts as well, since both usually lead to one site.
    """

    labels = host.split(".")
    return [f"www.{host}", *(".".join(labels[start:]) for start in range(len(labels)))]
