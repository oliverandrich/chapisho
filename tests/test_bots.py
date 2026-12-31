# SPDX-License-Identifier: AGPL-3.0-or-later
"""Each site decides how it treats AI bots."""

from django.test import SimpleTestCase
from django.urls import reverse
from model_bakery import baker

from chapisho.bots import is_ai_bot
from chapisho.models import Membership, User
from tests.test_blog import BlogCase


class ChoiceTest(BlogCase):
    def setUp(self):
        self.admin = baker.make(User)
        self.membership = baker.make(Membership, user=self.admin, site=self.site, role="admin")
        self.client.force_login(self.admin)

    def choose(self, choice: str):
        return self.client.post(reverse("ai_settings", args=["ada"]), {"ai_bots": choice})

    def test_a_new_site_ignores_them(self):
        self.assertEqual(self.site.ai_bots, "ignore")
        response = self.client.get(reverse("ai_settings", args=["ada"]))
        self.assertContains(response, 'value="ignore"')
        self.assertContains(response, 'name="ai_bots" value="ignore" checked')

    def test_the_choices_speak_german(self):
        url = reverse("ai_settings", args=["ada"])
        response = self.client.get(url, headers={"accept-language": "de"})
        for text in ("Ignorieren", "Blockieren", "Unterstützen"):
            self.assertContains(response, f">{text}</span>")

    def test_an_admin_chooses_for_one_site(self):
        for choice in ("block", "support", "ignore"):
            with self.subTest(choice):
                self.assertRedirects(self.choose(choice), "/studio/sites/ada/settings/ai-bots/")
                self.site.refresh_from_db()
                self.assertEqual(self.site.ai_bots, choice)
        self.choose("block")
        self.other.refresh_from_db()
        self.assertEqual(self.other.ai_bots, "ignore")

    def test_an_admin_admits_assistants(self):
        self.assertFalse(self.site.ai_assistants)
        url = reverse("ai_settings", args=["ada"])
        # A browser sends nothing for an empty checkbox.
        for data, admitted in (({"ai_assistants": "on"}, True), ({}, False)):
            with self.subTest(admitted=admitted):
                self.client.post(url, {"ai_bots": "block"} | data)
                self.site.refresh_from_db()
                self.assertEqual(self.site.ai_assistants, admitted)

    def test_nothing_else_is_accepted(self):
        for choice in ("", "eat"):
            with self.subTest(choice):
                self.assertContains(self.choose(choice), "error-message")
        self.site.refresh_from_db()
        self.assertEqual(self.site.ai_bots, "ignore")

    def test_others_may_not(self):
        self.membership.role = "editor"
        self.membership.save()
        self.assertEqual(self.choose("block").status_code, 403)


def agent(name: str) -> str:
    return f"Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; {name})"


BROWSER = "Mozilla/5.0 (Macintosh) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.1 Safari/605"
GPTBOT = agent("GPTBot/1.2; +https://openai.com/gptbot")
CHATGPT_USER = agent("ChatGPT-User/1.0; +https://openai.com/bot")


class DetectionTest(SimpleTestCase):
    def test_bots_for_training_search_and_assistants(self):
        for name in (
            GPTBOT,
            agent("ClaudeBot/1.0; +claudebot@anthropic.com"),
            agent("PerplexityBot/1.0; +https://perplexity.ai/perplexitybot"),
            CHATGPT_USER,
            "CCBot/2.0 (https://commoncrawl.org/faq/)",
            "meta-externalagent/1.1 (+https://developers.facebook.com/docs/sharing/webmasters)",
        ):
            with self.subTest(name):
                self.assertTrue(is_ai_bot(name))

    def test_people_search_engines_previews_and_feed_readers_pass(self):
        for name in (
            "",
            BROWSER,
            agent("Googlebot/2.1; +http://www.google.com/bot.html"),
            agent("bingbot/2.0; +http://www.bing.com/bingbot.htm"),
            # The list has a bot that is called Spider alone.
            "Sogou web spider/4.0(+http://www.sogou.com/docs/help/webmasters.htm#07)",
            f"{BROWSER} (Applebot/0.1; +http://www.apple.com/go/applebot)",
            "facebookexternalhit/1.1 (+http://www.facebook.com/externalhit_uatext.php)",
            f"{BROWSER} facebookexternalhit/1.1 Facebot Twitterbot/1.0",
            "WhatsApp/2.23.20.0",
            "Mastodon/4.5.0 (http.rb/5.2.0; +https://mastodon.social/)",
            "NetNewsWire (RSS Reader; https://netnewswire.com/)",
            # Agents act for a person.
            agent("ChatGPT Agent/1.0"),
            "Claude-User (claude-code/2.1.0; +https://support.anthropic.com/)",
            # The browser inside an app.
            f"{BROWSER} GrokAppAndroid/1.0",
            f"{BROWSER} Code/1.95.0",
        ):
            with self.subTest(name):
                self.assertFalse(is_ai_bot(name))


class BlockTest(BlogCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.site.ai_bots = "block"
        cls.site.save()

    def visit(self, path: str = "/", host: str = "ada.example", name: str = GPTBOT):
        return self.client.get(path, headers={"host": host, "user-agent": name})

    def test_a_bot_gets_nothing(self):
        post = self.published(draft__title="Beach")
        for path in ("/", f"/{post.address}/", "/feed.xml", "/sitemap.xml", "/nothing/"):
            with self.subTest(path):
                response = self.visit(path)
                self.assertNotContains(response, "Beach", status_code=403)
                self.assertIn("User-Agent", response["Vary"])

    def test_a_refusal_is_logged(self):
        with self.assertLogs("django_structlog", "WARNING") as logs:
            self.visit()
        self.assertIn("403", logs.output[0])

    def test_everybody_else_reads_on(self):
        self.published(draft__title="Beach")
        response = self.visit(name=BROWSER)
        self.assertContains(response, "Beach")
        # A shared cache must not give the page to a bot.
        self.assertIn("User-Agent", response["Vary"])
        self.assertContains(self.client.get("/", headers={"host": "ada.example"}), "Beach")

    def test_other_sites_and_the_studio_are_not_affected(self):
        response = self.visit(host="bob.example")
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("User-Agent", response.get("Vary", ""))
        with self.settings(SITE_URL="http://studio.example"):
            self.assertNotEqual(self.visit("/robots.txt", "studio.example").status_code, 403)

    def test_assistants_read_on_if_the_site_admits_them(self):
        self.published(draft__title="Beach")
        self.assertEqual(self.visit(name=CHATGPT_USER).status_code, 403)
        self.assertContains(self.visit("/robots.txt"), "User-agent: ChatGPT-User\n")

        self.site.ai_assistants = True
        self.site.save()
        self.assertContains(self.visit(name=CHATGPT_USER), "Beach")
        for name in (
            GPTBOT,
            agent("OAI-SearchBot/1.0; +https://openai.com/searchbot"),
            # A bot for training that names an assistant as well.
            agent("GPTBot/1.2; ChatGPT-User/1.0"),
        ):
            with self.subTest(name):
                self.assertEqual(self.visit(name=name).status_code, 403)

        robots = self.visit("/robots.txt")
        self.assertNotContains(robots, "ChatGPT-User")
        self.assertContains(robots, "User-agent: GPTBot\n")
        self.assertContains(robots, "User-agent: OAI-SearchBot\n")

    def test_robots_txt_names_them(self):
        response = self.visit("/robots.txt")
        self.assertEqual(response.status_code, 200)
        first, rest, *_others = response.content.decode().split("\n\n")
        self.assertTrue(first.endswith("\nDisallow: /"))
        names = [line.removeprefix("User-agent: ") for line in first.split("\n")[:-1]]
        for name in ("GPTBot", "ClaudeBot", "Google-Extended", "Applebot-Extended"):
            self.assertIn(name, names)
        for name in ("*", "Applebot", "facebookexternalhit", "Spider", "ChatGPT Agent"):
            self.assertNotIn(name, names)
        self.assertEqual(rest, "User-agent: *\nDisallow:")
        # Some robots look for a part of their name.
        for robot in (
            "LinkedInBot",
            "Twitterbot",
            "Googlebot",
            "bingbot",
            "Slackbot",
            "Discordbot",
        ):
            with self.subTest(robot):
                self.assertEqual([n for n in names if n.lower() in robot.lower()], [])
        self.assertNotContains(self.visit("/robots.txt", "bob.example"), "GPTBot")
