# SPDX-License-Identifier: AGPL-3.0-or-later
"""Each site decides whether the frames of other sites wait for a click."""

from django.conf import settings
from django.test import override_settings
from django.urls import reverse
from model_bakery import baker

from chapisho.models import Membership, Post, User
from tests.entries import make_entry
from tests.test_blog import BlogCase
from tests.test_media import showing

MARK = "data-frames-wait"


class FramesTest(BlogCase):
    def setUp(self):
        self.user = baker.make(User)
        self.membership = baker.make(Membership, user=self.user, site=self.site, role="admin")
        self.client.force_login(self.user)

    def change(self, **fields: str):
        return self.client.post(reverse("change_frames", args=["ada"]), fields)

    def test_the_switch_in_the_studio(self):
        post = make_entry(Post, site=self.site, draft__title="Fog", slug="fog")
        post.draft.content = showing(
            {"type": "embed", "platform": "frame", "url": "https://music.example/1"}
        )
        post.draft.save()
        post.publish()
        path = f"/{post.address}/"
        # A new blog tells nobody about its readers.
        self.assertIn(MARK, self.get(path).text)

        look = reverse("look_settings", args=["ada"])
        self.assertRedirects(self.change(), look)
        self.assertNotIn(MARK, self.get(path).text)
        self.assertRedirects(self.change(frames_wait="on"), look)
        self.assertIn(MARK, self.get(path).text)

    def test_only_an_admin_changes_it(self):
        self.membership.role = "editor"
        self.membership.save()
        self.assertEqual(self.change().status_code, 403)
        self.site.refresh_from_db()
        self.assertTrue(self.site.frames_wait)

    @override_settings(SECURE_CSP=settings.CONTENT_SECURITY_POLICY, SECURE_CSP_REPORT_ONLY={})
    def test_only_the_editor_may_load_any_frame(self):
        post = make_entry(Post, site=self.site, author=self.user)
        for name, args, is_allowed in (
            ("edit_post", ["ada", post.pk], True),
            ("look_settings", ["ada"], False),
        ):
            with self.subTest(name):
                policy = self.client.get(reverse(name, args=args))["Content-Security-Policy"]
                frames = next(each for each in policy.split("; ") if each.startswith("frame-src"))
                self.assertEqual("https:" in frames.split(), is_allowed)
