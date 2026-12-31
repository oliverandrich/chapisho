# SPDX-License-Identifier: AGPL-3.0-or-later
"""Posts of other people in a post. The server reads them once and shows a card of its own."""

import json
import time
from email.message import Message
from unittest import mock

from django.test import SimpleTestCase
from django.utils import timezone, translation

from chapisho import content, outbound, social_posts
from chapisho.content import ContentError, Picture, render
from chapisho.microformats import parse
from chapisho.models import Image
from chapisho.outbound import Answer
from tests.test_embeds import JPEG, Provider, VideoCase, details
from tests.test_media import showing
from tests.utils import image_file

MASTODON = "https://social.example/@ada/117842612811907491"
MASTODON_API = "https://social.example/api/v1/statuses/117842612811907491"
BLUESKY = "https://bsky.app/profile/ada.example/post/3n5bsz26p2h22"
BLUESKY_OEMBED = "https://embed.bsky.app/oembed?"
BLUESKY_API = "https://public.api.bsky.app/xrpc/app.bsky.feed.getPosts?"
DID = "did:plc:4dtbz2ivhp5app3sbntcccxc"
X = "https://x.com/ada/status/1902118174591521056"
X_OEMBED = "https://publish.x.com/oembed?"
FILES = "https://files.example/"


LOST = [{"type": "image", "url": "https://files.example/api/a.jpg", "description": None}]


def status(**changes: object) -> dict:
    return {
        "url": MASTODON,
        "visibility": "public",
        "spoiler_text": "",
        "created_at": "2026-12-24T18:06:11.468Z",
        "content": "<p>Sea<br>and sun</p>",
        "account": {"username": "ada", "display_name": "Ada", "emojis": []},
    } | changes


def of_bluesky(text: str, facets: object = None, **changes: object) -> dict[str, bytes]:
    html = (
        f'<blockquote data-bluesky-uri="at://{DID}/app.bsky.feed.post/3n5bsz26p2h22"></blockquote>'
    )
    record = {"text": text, "facets": facets, "createdAt": "2026-12-22T19:47:19Z"}
    author = {"handle": "ada.example", "displayName": "Ada"}
    return {
        BLUESKY_OEMBED: details(html=html),
        BLUESKY_API: details(posts=[{"author": author, "record": record} | changes]),
    }


def of_x(paragraph: str) -> dict[str, bytes]:
    html = (
        f'<blockquote class="twitter-tweet"><p lang="en" dir="ltr">{paragraph}</p>'
        f'&mdash; Ada (@ada) <a href="{X}?ref_src=twsrc%5Etfw">March 18, 2025</a></blockquote>'
        "\n<script></script>"
    )
    return {X_OEMBED: details(html=html, author_name="Ada", author_url="https://x.com/ada")}


class LoadTest(VideoCase):
    def test_a_post_on_mastodon(self):
        content = (
            '<p>Sea<br>and <a href="https://social.example/tags/sun" class="hashtag">#<span>sun'
            '</span></a></p><p><a href="https://sea.example/a/long/way"><span class="invisible">'
            'https://</span><span class="ellipsis">sea.example/a</span><span class="invisible">'
            "/long/way</span></a></p><script>alert(1)</script>"
        )
        account = {
            "username": "ada",
            "display_name": "Ada :boat: Sea",
            "emojis": [{"shortcode": "boat"}],
        }
        answer = details(**status(content=content, account=account, spoiler_text="Water"))
        response = self.load(f"{MASTODON}?utm=1", {MASTODON_API: answer})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(),
            {
                "type": "social-post",
                "url": MASTODON,
                "provider": "mastodon",
                "name": "Ada Sea",
                "handle": "@ada",
                "published": "2026-12-24T18:06:11.468Z",
                "warning": "Water",
                "parts": [
                    {"text": "Sea\nand ", "url": ""},
                    {"text": "#sun", "url": "https://social.example/tags/sun"},
                    {"text": "\n\n", "url": ""},
                    {"text": "sea.example/a…", "url": "https://sea.example/a/long/way"},
                ],
                "avatar": 0,
                "images": [],
                "hidden": "",
                "link": "",
                "linkTitle": "",
                "linkImage": 0,
                "pictures": {},
                "isIncomplete": False,
            },
        )
        self.assertEqual(self.provider.asked, [MASTODON_API])

    def test_the_images_of_a_post_on_mastodon(self):
        media = [
            {"type": "image", "url": f"{FILES}sea.jpg", "description": "The sea"},
            {"type": "gifv", "url": f"{FILES}a.mp4", "preview_url": f"{FILES}still.jpg"},
            {"type": "audio", "url": f"{FILES}a.mp3", "preview_url": None},
            {"type": "image", "url": f"{FILES}lost.jpg", "description": "Lost"},
        ]
        account = {
            "username": "ada",
            "display_name": "Ada",
            "emojis": [],
            "avatar_static": f"{FILES}ada.jpg",
        }
        card = {"url": "https://sea.example/", "title": "Sea", "image": f"{FILES}card.jpg"}
        changes = {"media_attachments": media, "account": account, "card": card}
        answers = {
            MASTODON_API: details(**status(content="", sensitive=True, **changes)),
            f"{FILES}sea.jpg": image_file(red=10).read(),
            f"{FILES}still.jpg": image_file(red=60).read(),
            f"{FILES}ada.jpg": image_file(red=110).read(),
            f"{FILES}card.jpg": image_file(red=160).read(),
        }
        response = self.load(MASTODON, answers)
        self.assertEqual(response.status_code, 201)

        found = response.json()
        self.assertEqual([each["kind"] for each in found["images"]], ["image", "video"])
        self.assertEqual(Image.objects.get(alt="The sea").pk, found["images"][0]["image"])
        self.assertEqual(found["hidden"], "images")
        self.assertEqual((found["link"], found["linkTitle"]), ("https://sea.example/", "Sea"))
        # The images leave no room for it.
        self.assertEqual(found["linkImage"], 0)

        numbers = {found["avatar"], *(i["image"] for i in found["images"])}
        self.assertEqual(set(map(int, found["pictures"])), numbers)
        self.assertEqual(content.image_ids(showing(found)), numbers)
        self.assertEqual(len(numbers), 3)

    def test_the_images_of_a_post_on_bluesky(self):
        images = {"images": [{"fullsize": f"{FILES}sea.jpg", "alt": "The sea"}]}
        video = {"playlist": f"{FILES}a.m3u8", "thumbnail": f"{FILES}sea.jpg", "alt": "The sea"}
        for name, embed, kind in (
            ("images", images, "image"),
            ("beside a quoted post", {"media": images, "record": {}}, "image"),
            ("a video", video, "video"),
        ):
            with self.subTest(name):
                answers = of_bluesky("", embed=embed, labels=[{"val": "nudity"}])
                found = self.load(BLUESKY, answers | {f"{FILES}sea.jpg": JPEG}).json()
                self.assertEqual(
                    found["images"], [{"image": Image.objects.get(alt="The sea").pk, "kind": kind}]
                )
                self.assertEqual(found["hidden"], "images")

    def test_the_page_that_a_post_on_bluesky_recommends(self):
        external = {"uri": "https://sea.example/", "title": "Sea", "thumb": f"{FILES}sea.jpg"}
        answers = of_bluesky("Look", embed={"external": external})
        found = self.load(BLUESKY, answers | {f"{FILES}sea.jpg": JPEG}).json()
        self.assertEqual((found["link"], found["linkTitle"]), ("https://sea.example/", "Sea"))
        self.assertEqual(found["linkImage"], Image.objects.get().pk)

    def test_a_post_seen_on_another_server_comes_from_its_own(self):
        answers = {
            "https://other.example/api/v1/statuses/5": details(**status()),
            MASTODON_API: details(**status(content="<p>From home</p>")),
        }
        response = self.load("https://other.example/@ada@social.example/5", answers)
        found = response.json()
        self.assertEqual(found["url"], MASTODON)
        self.assertEqual(found["parts"], [{"text": "From home", "url": ""}])

    def test_a_post_on_bluesky(self):
        # The positions count bytes.
        text = "Größe at sea.example/a… with @bo\n\n#sun"
        encoded = text.encode()

        def facet(part: str, **feature: str) -> dict:
            start = encoded.index(part.encode())
            index = {"byteStart": start, "byteEnd": start + len(part.encode())}
            return {"index": index, "features": [feature]}

        facets = [
            facet("#sun", **{"$type": "app.bsky.richtext.facet#tag"}, tag="sun"),
            facet(
                "sea.example/a…",
                **{"$type": "app.bsky.richtext.facet#link"},
                uri="https://sea.example/a/long/way",
            ),
            facet("@bo", **{"$type": "app.bsky.richtext.facet#mention"}, did="did:plc:bo"),
            {"index": {"byteStart": 3, "byteEnd": 900}, "features": []},
        ]
        found = self.load(BLUESKY, of_bluesky(text, facets)).json()
        self.assertEqual(
            (found["type"], found["provider"], found["name"], found["handle"]),
            ("social-post", "bluesky", "Ada", "@ada.example"),
        )
        # A handle can change.
        self.assertEqual(found["url"], f"https://bsky.app/profile/{DID}/post/3n5bsz26p2h22")
        self.assertEqual(
            found["parts"],
            [
                {"text": "Größe at ", "url": ""},
                {"text": "sea.example/a…", "url": "https://sea.example/a/long/way"},
                {"text": " with ", "url": ""},
                {"text": "@bo", "url": "https://bsky.app/profile/did:plc:bo"},
                {"text": "\n\n", "url": ""},
                {"text": "#sun", "url": "https://bsky.app/hashtag/sun"},
            ],
        )

    def test_a_post_on_x(self):
        link = '<a href="https://t.co/a">https://t.co/a</a>'
        tag = '<a href="https://x.com/hashtag/Sun?src=hash&amp;ref_src=twsrc%5Etfw">#Sun</a>'
        answers = of_x(f"Sea &amp; {link}<br><br>{tag}")
        for url in (X, f"{X}?s=20", "https://twitter.com/ada/status/1902118174591521056/photo/1"):
            with self.subTest(url):
                found = self.load(url, answers).json()
                self.assertEqual(
                    (found["type"], found["provider"], found["url"], found["published"]),
                    ("social-post", "x", X, "2025-03-18"),
                )
                self.assertEqual((found["name"], found["handle"]), ("Ada", "@ada"))
                self.assertEqual(
                    found["parts"],
                    [
                        {"text": "Sea & ", "url": ""},
                        {"text": "https://t.co/a", "url": "https://t.co/a"},
                        {"text": "\n\n", "url": ""},
                        {"text": "#Sun", "url": "https://x.com/hashtag/Sun"},
                    ],
                )

    def test_an_answer_of_x_without_words(self):
        html = f'<blockquote><a href="{X}">March 18, 2025</a></blockquote>'
        provider = Provider({X_OEMBED: details(html=html, author_url="https://x.com/ada")})
        with mock.patch.object(outbound, "request", provider.request):
            self.assertIsNone(social_posts.fetch(X))

    def test_an_answer_tells_that_an_image_is_missing(self):
        media = [{"type": "image", "url": f"{FILES}sea.jpg", "description": ""}]
        answers = {MASTODON_API: details(**status(media_attachments=media))}
        self.assertTrue(self.load(MASTODON, answers).json()["isIncomplete"])

        found = self.load(MASTODON, answers | {f"{FILES}sea.jpg": JPEG}).json()
        self.assertFalse(found["isIncomplete"])

    def test_a_post_that_cannot_be_shown_becomes_a_card(self):
        def page(url: str, **_options: object) -> Answer:
            headers = Message()
            if url in answers:
                return Answer(url, 200, headers, answers[url])
            if "/api/" in url or "oembed" in url or "xrpc" in url:
                return Answer(url, 403, headers, b"")
            headers["Content-Type"] = "text/html"
            return Answer(url, 200, headers, b"<title>A page</title>")

        for name, url, answer in (
            ("another site with such an address", MASTODON, None),
            ("not public", MASTODON, status(visibility="private")),
            ("without words", MASTODON, status(content="")),
            ("without its only image", MASTODON, status(content="", media_attachments=LOST)),
            ("no status", MASTODON, []),
            ("wrong kinds", MASTODON, status(content=1, account=[])),
            ("another address", MASTODON, status(url="javascript:alert(1)")),
            ("too long", MASTODON, status(content="x" * 20_000)),
            ("only for people who signed in", BLUESKY, None),
            ("deleted", X, None),
        ):
            answers = {} if answer is None else {MASTODON_API: json.dumps(answer).encode()}
            with self.subTest(name), mock.patch.object(outbound, "request", page):
                found = self.client.post(self.address, {"url": url}).json()
                self.assertEqual((found["type"], found["title"]), ("bookmark", "A page"))

    def test_characters_that_no_database_stores_are_left_out(self):
        answer = json.dumps(status(content="<p>a\0b\ud800c</p>", spoiler_text="x\0")).encode()
        found = self.load(MASTODON, {MASTODON_API: answer}).json()
        self.assertEqual((found["parts"][0]["text"], found["warning"]), ("abc", "x"))


PARTS = [
    {"text": "Sea\nand ", "url": ""},
    {"text": "#sun", "url": "https://social.example/tags/sun"},
    {"text": "\n\nMoon", "url": ""},
]
SOCIAL_POST = {
    "type": "social-post",
    "url": MASTODON,
    "provider": "mastodon",
    "name": "Ada <1>",
    "handle": "@ada",
    "published": "2026-12-24T18:06:11.468Z",
    "warning": "",
    "parts": PARTS,
}
PICTURES = {
    number: Picture(f"/{number}.jpg", 400, 300, alt=f"Alt {number}") for number in (1, 2, 3)
}
WORDS = (
    '<blockquote><p>Sea<br>and <a href="https://social.example/tags/sun">#sun</a></p><p>Moon</p>'
    "</blockquote>"
)


class HostileTest(SimpleTestCase):
    """Answers that are built to take long. An honest one takes milliseconds."""

    def test_a_text_of_many_lines(self):
        page = parse(b"a<br>" * 200_000, Message())
        start = time.process_time()
        [part] = social_posts.parts_of(page)
        self.assertLess(time.process_time() - start, 0.8)
        self.assertEqual(len(part["text"]), 399_999)

    def test_a_name_with_many_emojis(self):
        emojis = [{"shortcode": f"x{number}"} for number in range(30_000)]
        account = {"display_name": "Ada :x1:" + ":a" * 300_000, "emojis": emojis}
        start = time.process_time()
        name = social_posts.name_of(account)
        self.assertLess(time.process_time() - start, 0.5)
        self.assertTrue(name.startswith("Ada :a:a"))

    def test_an_answer_with_deep_json(self):
        for url in (MASTODON, BLUESKY, X):
            with (
                self.subTest(url),
                mock.patch.object(social_posts, "download", return_value=b"[" * 200_000),
            ):
                self.assertIsNone(social_posts.fetch(url))


class RenderTest(SimpleTestCase):
    maxDiff = None

    def test_the_card_on_a_page(self):
        html = render(showing(SOCIAL_POST), {}, on_page=True)
        self.assertHTMLEqual(
            html,
            f'<figure class="social-post"><p><a href="{MASTODON}"><strong>Ada &lt;1&gt;</strong>'
            f"</a> <span>@ada</span></p>{WORDS}<figcaption>"
            f'<a href="{MASTODON}" data-provider="mastodon" data-host="social.example"'
            ' data-author="@ada" data-post="117842612811907491">'
            '<time datetime="2026-12-24T18:06:11.468Z">Dec. 24, 2026</time>'
            " · View on social.example</a></figcaption></figure>",
        )

    def test_the_images_of_the_card(self):
        items = [{"image": 2, "kind": "image"}, {"image": 3, "kind": "video"}, {"image": 9}]
        node = SOCIAL_POST | {"avatar": 1, "images": items, "link": "https://sea.example/"}
        node["linkTitle"] = "Sea"
        size = 'width="400" height="300" loading="lazy" decoding="async"'
        images = (
            f'<div class="images"><img src="/2.jpg" alt="Alt 2" {size}>'
            f'<a class="play" href="{MASTODON}"><img src="/3.jpg" alt="Alt 3" {size}>'
            "<span>Video</span></a></div>"
        )
        html = render(showing(node), PICTURES, on_page=True)
        self.assertInHTML(images, html)
        # The name beside it says who that is.
        self.assertInHTML(f'<img src="/1.jpg" alt="" {size}>', html)
        self.assertNotIn("sea.example", html)

        hidden = node | {"hidden": "images"}
        folded = f"<details><summary>Sensitive images</summary>{images}</details>"
        self.assertInHTML(folded, render(showing(hidden), PICTURES, on_page=True))

    def test_the_images_in_a_feed(self):
        node = SOCIAL_POST | {"avatar": 1, "images": [{"image": 2, "kind": "image"}]}
        html = render(showing(node), PICTURES)
        self.assertInHTML(
            '<p><img src="/2.jpg" alt="Alt 2" width="400" height="300" loading="lazy"'
            ' decoding="async"></p>',
            html,
        )
        self.assertNotIn("/1.jpg", html)
        for name in ("hidden", "warning"):
            with self.subTest(name):
                self.assertNotIn("<img", render(showing(node | {name: "images"}), PICTURES))

    def test_the_page_that_the_post_recommends(self):
        node = SOCIAL_POST | {"link": "https://www.sea.example/a", "linkTitle": "S<1>"}
        self.assertInHTML(
            '<a class="preview" href="https://www.sea.example/a"><img src="/2.jpg" alt=""'
            ' width="400" height="300" loading="lazy" decoding="async">'
            "<span><strong>S&lt;1&gt;</strong> <span>sea.example</span></span></a>",
            render(showing(node | {"linkImage": 2}), PICTURES, on_page=True),
        )
        link = '<p><a href="https://www.sea.example/a">S&lt;1&gt;</a></p>'
        self.assertInHTML(link, render(showing(node), {}))

        unsafe = node | {"link": "javascript:alert(1)"}
        self.assertNotIn("preview", render(showing(unsafe), {}, on_page=True))

    def test_a_quote_in_a_feed(self):
        self.assertHTMLEqual(
            render(showing(SOCIAL_POST), {}),
            f'<figure class="quote">{WORDS}<figcaption>'
            f'<a href="{MASTODON}">Ada &lt;1&gt; (@ada)</a>'
            ' · <time datetime="2026-12-24T18:06:11.468Z">Dec. 24, 2026</time> · social.example'
            "</figcaption></figure>",
        )

    def test_the_date_speaks_the_language_of_the_page(self):
        with translation.override("de"):
            self.assertIn("24. Dezember 2026", render(showing(SOCIAL_POST), {}))

    def test_a_warning_hides_the_words(self):
        warned = SOCIAL_POST | {"warning": "Water"}
        html = render(showing(warned), {}, on_page=True)
        self.assertInHTML(f"<details><summary>Water</summary>{WORDS}</details>", html)

        # A feed reader may show the inside of <details>.
        html = render(showing(warned), {})
        self.assertInHTML("<blockquote><p>Water</p></blockquote>", html)
        self.assertNotIn("Moon", html)

    def test_what_the_original_needs(self):
        for provider, url, expected in (
            ("x", X, 'data-provider="x" data-post="1902118174591521056"'),
            (
                "bluesky",
                f"https://bsky.app/profile/{DID}/post/3n5bsz26p2h22",
                f'data-provider="bluesky" data-author="{DID}" data-post="3n5bsz26p2h22"',
            ),
        ):
            with self.subTest(provider):
                html = render(
                    showing(SOCIAL_POST | {"provider": provider, "url": url}), {}, on_page=True
                )
                self.assertIn(expected, html)

    def test_only_the_address_of_a_post_has_an_original(self):
        for url in (
            'https://evil.example;script-src/@ada/1"',
            "https://social.example/about",
            "http://social.example/@ada/1",
        ):
            with self.subTest(url):
                html = render(showing(SOCIAL_POST | {"url": url}), {}, on_page=True)
                self.assertNotIn("data-", html)

    def test_other_content_is_refused(self):
        for name, changes in (
            ("an unknown provider", {"provider": "other"}),
            ("parts that are no list", {"parts": {}}),
            ("a part that is no object", {"parts": ["x"]}),
            ("a text that is no string", {"parts": [{"text": 1}]}),
        ):
            with self.subTest(name), self.assertRaises(ContentError):
                render(showing(SOCIAL_POST | changes), {})

    def test_unsafe_addresses(self):
        self.assertEqual(render(showing(SOCIAL_POST | {"url": "javascript:alert(1)"}), {}), "")

        parts = [{"text": "Sea", "url": "javascript:alert(1)"}]
        self.assertIn("<p>Sea</p>", render(showing(SOCIAL_POST | {"parts": parts}), {}))

    def test_a_broken_date_is_left_out(self):
        broken = ("", "yesterday", "2026-13-40", "2026-13-40T10:00:00Z", "9999-12-31T23:59:59Z")
        for published in broken:
            with self.subTest(published), timezone.override("Europe/Berlin"):
                html = render(showing(SOCIAL_POST | {"published": published}), {}, on_page=True)
                self.assertNotIn("<time", html)

    def test_the_search_finds_the_words(self):
        self.assertEqual(content.words(showing(SOCIAL_POST)), "Ada <1> @ada Sea and #sun Moon")

    def test_a_webmention_goes_to_the_post_alone(self):
        self.assertEqual(list(content.links(showing(SOCIAL_POST))), [MASTODON])

    def test_a_teaser_has_the_words_of_the_author(self):
        fog = {"type": "paragraph", "children": [{"type": "text", "text": "Fog."}]}
        html = render(showing(SOCIAL_POST, fog), {}, on_page=True)
        self.assertEqual(content.teaser(html, 100), "Fog.")
