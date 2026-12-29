# SPDX-License-Identifier: AGPL-3.0-or-later
"""Copy the static files below PAGES_ROOT, where Caddy serves them. The entrypoint runs it."""

from django.conf import settings

from chapisho import page_files
from chapisho.management.base import command


@command()
def main():
    if settings.PAGES_ROOT:
        page_files.copy_static()
