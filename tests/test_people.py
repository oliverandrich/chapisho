# SPDX-License-Identifier: AGPL-3.0-or-later
"""How the studio shows people: by name and photo, or by username without them."""

from django.urls import reverse
from model_bakery import baker

from chapisho.models import Membership, User
from tests.test_history import HistoryCase
from tests.utils import image_file, stored_image


class PeopleTest(HistoryCase):
    def person(self, username: str, role: str = "author", **details) -> User:
        user = baker.make(User, username=username, **details)
        baker.make(Membership, user=user, site=self.site, role=role)
        return user

    def page(self, name: str, *args) -> str:
        return self.client.get(reverse(name, args=[self.site.slug, *args])).content.decode()

    def test_the_name_of_a_person(self):
        self.assertEqual(User(username="countess").display_name, "countess")
        self.assertEqual(
            User(username="countess", name="Ada Lovelace").display_name, "Ada Lovelace"
        )

    def test_the_account_menu(self):
        user = self.person("countess")
        self.client.force_login(user)
        self.assertInHTML(
            '<span class="min-w-0 flex-1 truncate">countess</span>', self.page("posts")
        )

        User.objects.filter(pk=user.pk).update(name="Zoe & Co", photo="people/x.jpg")
        shown = self.page("posts")
        self.assertInHTML('<span class="min-w-0 flex-1 truncate">Zoe &amp; Co</span>', shown)
        self.assertIn("/people/x.jpg", shown)
        self.assertNotIn(">countess<", shown)

    def test_the_lists_and_the_versions(self):
        author = self.person("countess", name="Ada Lovelace", photo="people/x.jpg")
        self.client.force_login(self.person("eve", role="editor"))
        post, _published, _draft = self.two_versions(author)
        shown = self.page("posts")
        self.assertIn("Ada Lovelace", shown)
        self.assertIn("/people/x.jpg", shown)
        self.assertNotIn(">countess<", shown)

        self.assertIn("Ada Lovelace", self.page("versions_post", post.pk))

    def test_the_team_shows_the_username_too(self):
        self.person("countess", name="Zoe")
        self.person("bob")
        self.client.force_login(self.person("root", role="admin", name="Alan"))
        shown = self.page("team")

        self.assertEqual(shown.count(">countess<"), 1)
        self.assertIn("Change the role of Zoe (countess)", shown)
        # The same word twice would tell nothing.
        self.assertEqual(shown.count(">bob<"), 1)
        order = [shown.index(f"{name}</") for name in ("Alan", "bob", "Zoe")]
        self.assertEqual(order, sorted(order))

    def test_people_with_the_same_name(self):
        for username in ("b2", "a1", "c3"):
            self.person(username, name="Anna Schmidt")
        self.client.force_login(self.person("root", role="admin"))
        shown = self.page("team")
        order = [shown.index(f">{username}<") for username in ("a1", "b2", "c3")]
        self.assertEqual(order, sorted(order))

        member = Membership.objects.get(user__username="b2")
        url = reverse("remove_member", args=[self.site.slug, member.pk])
        self.assertContains(self.client.post(url, follow=True), "Anna Schmidt (b2) no longer")

    def test_the_media_page_names_who_uploaded_an_image(self):
        user = self.person("countess", role="editor", name="Ada Lovelace")
        image = stored_image(self.site, user, image_file((40, 30)))
        self.client.force_login(user)
        for shown in (self.page("media"), self.page("edit_image", image.pk)):
            self.assertIn("Ada Lovelace", shown.split("</aside>")[1])
            self.assertNotIn("countess", shown)
