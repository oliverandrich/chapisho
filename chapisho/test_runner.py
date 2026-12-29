# SPDX-License-Identifier: AGPL-3.0-or-later
import atexit
import secrets
import tempfile

from django.conf import settings
from django.test import runner
from django.test.utils import override_settings
from django_rich.test import RichRunner
from model_bakery import baker

from chapisho.models import User


def suite_settings() -> override_settings:
    """Settings the whole suite runs under.

    The manifest storage fails every static lookup until `collectstatic` has run.
    A queueing task backend would leave enqueued tasks unrun.
    Uploads of the tests stay out of MEDIA_ROOT.
    The test client and the live server speak HTTP, so the HTTPS redirect would answer 301.
    """

    staticfiles = {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"}
    immediate = {"BACKEND": "django.tasks.backends.immediate.ImmediateBackend"}
    media = tempfile.TemporaryDirectory(prefix="media-")
    atexit.register(media.cleanup)
    return override_settings(
        MEDIA_ROOT=media.name,
        STORAGES={**settings.STORAGES, "staticfiles": staticfiles},
        TASKS={**settings.TASKS, "default": immediate},
        SECURE_SSL_REDIRECT=False,
        # Tests write to the database directly, which drops no page.
        PAGE_CACHE_SECONDS=0,
        BAKER_CUSTOM_CLASS="chapisho.test_runner.Baker",
        # The test client's host is the studio.
        SITE_URL="https://testserver",
        ITHIBATI={**settings.ITHIBATI, "ORIGIN": "https://testserver"},
    )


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


def _use_suite_settings(*args):
    suite_settings().enable()


class ParallelTestSuite(runner.ParallelTestSuite):
    # Spawned workers import the settings afresh, so each one repeats the override.
    process_setup = _use_suite_settings


class TestRunner(RichRunner):
    parallel_test_suite = ParallelTestSuite

    def setup_test_environment(self, **kwargs):
        super().setup_test_environment(**kwargs)
        _use_suite_settings()
