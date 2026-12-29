# SPDX-License-Identifier: AGPL-3.0-or-later
"""Encrypts what the database must not hold in plain text, but the app needs again.

A password needs a hash instead. The key comes from `SECRET_KEY`, so a copy of the database
alone opens nothing.
"""

from base64 import urlsafe_b64encode

from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from django.conf import settings
from django.utils.crypto import salted_hmac


def cipher() -> MultiFernet:
    """Encrypts with the present key, and also reads what a former one encrypted."""

    keys = (
        salted_hmac("chapisho.encryption", "", secret=secret, algorithm="sha256").digest()
        for secret in (settings.SECRET_KEY, *settings.SECRET_KEY_FALLBACKS)
    )
    return MultiFernet([Fernet(urlsafe_b64encode(key)) for key in keys])


def encrypt(text: str) -> str:
    return cipher().encrypt(text.encode()).decode()


def decrypt(text: str) -> str | None:
    """The plain text, or None after `SECRET_KEY` has changed."""

    try:
        return cipher().decrypt(text.encode()).decode()
    except InvalidToken:
        return None
