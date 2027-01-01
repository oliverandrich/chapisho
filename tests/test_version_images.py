# SPDX-License-Identifier: AGPL-3.0-or-later
"""Images that a published version shows stay, since the version does."""

from tests.entries import update_draft
from chapisho.models import Image
from chapisho.versions import versions
from tests.test_media import single
from tests.test_versions import VersionCase
from tests.test_writing import Role, written


class VersionImagesTest(VersionCase):
    def image(self, name: str = "x") -> Image:
        return Image.objects.create(
            site=self.site,
            name=name,
            file=f"images/{name}.jpg",
            width=1200,
            height=630,
            alt="Sea",
        )

    def delete(self, image: Image):
        return self.client.post(
            "/studio/sites/ada/media/trash/", {"selected": [image.pk]}, follow=True
        )

    def replaced(self, image: Image, **fields):
        """A post whose text showed the image once it was published, and shows it no more."""

        post = self.draft(self.people[Role.EDITOR], **fields)
        update_draft(post, content=single(image))
        self.act(post, "publish", slug="hello")
        post.refresh_from_db()
        self.save(post, content=written("Without"))
        self.act(post, "publish", slug="hello")
        return post

    def test_an_image_of_a_published_version_stays(self):
        self.sign_in(Role.EDITOR)
        image = self.image()
        post = self.replaced(image)
        self.assertContains(self.delete(image), "in use and stays")
        self.assertTrue(Image.objects.all().kept().exists())

        # The media page says so, and leads to the entry.
        self.assertContains(self.client.get("/studio/sites/ada/media/?use=used"), "images/x")
        response = self.client.get("/studio/sites/ada/media/?use=unused")
        self.assertNotContains(response, "images/x")
        response = self.client.get(f"/studio/sites/ada/media/{image.pk}/")
        self.assertContains(response, self.url("edit", post))
        self.assertContains(response, "in a version")

    def test_its_preview_image_and_its_cover_stay_too(self):
        self.sign_in(Role.EDITOR)
        card, cover = self.image("card"), self.image("cover")
        post = self.draft(self.people[Role.EDITOR], draft__cover={"image": cover.pk})
        self.act(post, "publish", slug="hello", card_image=card.pk)
        post.refresh_from_db()
        self.save(post, cover={})
        update_draft(post, cover={})
        self.act(post, "publish", slug="hello")
        for image in (card, cover):
            with self.subTest(image.name):
                self.delete(image)
                self.assertTrue(Image.objects.filter(pk=image.pk).exists())

    def test_one_of_a_version_from_writing_may_go(self):
        self.sign_in(Role.EDITOR)
        image = self.image()
        post = self.old(self.people[Role.EDITOR])
        update_draft(post, content=single(image))
        self.save(post, content=written("Without"))
        self.assertEqual(versions(post).count(), 1)
        self.delete(image)
        self.assertFalse(Image.objects.all().kept().exists())

    def test_it_may_go_after_the_entry(self):
        self.sign_in(Role.EDITOR)
        image = self.image()
        self.replaced(image).delete()
        self.delete(image)
        self.assertFalse(Image.objects.all().kept().exists())
