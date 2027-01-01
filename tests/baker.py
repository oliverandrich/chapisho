# SPDX-License-Identifier: AGPL-3.0-or-later
"""The class that model_bakery uses in the tests, named by BAKER_CUSTOM_CLASS."""

import secrets

from model_bakery import baker

from chapisho.models import User


class Baker(baker.Baker):
    """Gives a new account the identifier USERNAME_FIELD names.

    Both identifier fields are nullable, and model_bakery leaves nullable fields empty.
    """

    def make(self, *args, **attrs):
        return super().make(*args, **self._identified(attrs))

    def prepare(self, *args, **attrs):
        return super().prepare(*args, **self._identified(attrs))

    def _identified(self, attrs: dict) -> dict:
        if not issubclass(self.model, User):
            return attrs

        field = self.model.USERNAME_FIELD
        if field in attrs:
            return attrs

        name = secrets.token_hex(8)
        return {field: f"{name}@example.org" if field == "email" else name, **attrs}
