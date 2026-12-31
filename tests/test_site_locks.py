# SPDX-License-Identifier: AGPL-3.0-or-later
"""The lock that changes of one site wait for."""

import re
from concurrent.futures import ThreadPoolExecutor

from django.conf import settings
from django.db import connections, transaction
from django.test import SimpleTestCase, TransactionTestCase

from tests.entries import make_entry
from chapisho.models import Post, Site


class SiteLockTest(TransactionTestCase):
    def add_post(self, site: Site) -> int:
        """Runs in a thread, which has connections of its own."""

        try:
            return make_entry(Post, site=site, draft__title="Fog").pk
        finally:
            connections.close_all()

    def test_new_posts_do_not_wait_for_a_change(self):
        site = Site.objects.create(name="ada", slug="ada")
        post = make_entry(Post, site=site, draft__title="Beach")
        with ThreadPoolExecutor(1) as pool, transaction.atomic():
            post.set_tags(["sea"])
            new = pool.submit(self.add_post, site)
            self.assertNotEqual(new.result(timeout=5), post.pk)


class SourceTest(SimpleTestCase):
    def test_each_lock_of_a_site_admits_new_rows(self):
        """Without `no_key`, each new row that refers to the site would wait."""

        for path in sorted((settings.BASE_DIR / "chapisho").rglob("*.py")):
            for options in re.findall(
                r"Site\.objects\.select_for_update\((.*?)\)", path.read_text()
            ):
                with self.subTest(path.name):
                    self.assertIn("no_key=True", options)
