# SPDX-License-Identifier: AGPL-3.0-or-later
"""AI bots, which each site ignores, blocks or supports. Only the user agent identifies them."""

from functools import cache

from django.http import HttpRequest, HttpResponse
from django.utils.cache import patch_vary_headers
from django.utils.deprecation import MiddlewareMixin
from django_bots.ai import ai_bot_category, ai_bot_names, match_ai_bots

from chapisho.models import Site

ROBOTS_PATH = "/robots.txt"
# The fourth category, agents, acts for a person.
REFUSED_CATEGORIES = {"training", "search", "assistant"}
# They build link previews and serve Siri and Spotlight. Ordinary search engines
# such as Sogou have the word spider in their user agent. People read in the app of Grok.
WELCOME = {"facebookexternalhit", "applebot", "spider", "grokappandroid"}
# Some robots look for a part of their name in robots.txt, and LinkedInBot holds this one.
AMBIGUOUS = {"nbot"}


@cache
def refused_names(*, admits_assistants: bool = False) -> list[str]:
    """The bots that a site refuses under Block."""

    categories = REFUSED_CATEGORIES - ({"assistant"} if admits_assistants else set())
    return [
        name
        for name in ai_bot_names()
        if name.lower() not in WELCOME and ai_bot_category(name) in categories
    ]


def is_ai_bot(user_agent: str, *, admits_assistants: bool = False) -> bool:
    """Whether Block and Support apply. Agents show a page to a person, so they count as readers."""

    names = match_ai_bots(user_agent)
    # An agent may name the assistant behind it too.
    if any(ai_bot_category(name) == "agent" for name in names):
        return False
    return any(name in refused_names(admits_assistants=admits_assistants) for name in names)


class AIBotMiddleware(MiddlewareMixin):
    """Follows the choice of the site. The studio has no site, so it is not affected."""

    def process_request(self, request: HttpRequest) -> HttpResponse | None:
        site = getattr(request, "current_site", None)
        if site is None or site.ai_bots != Site.AIBots.BLOCK or request.path_info == ROBOTS_PATH:
            return None

        if is_ai_bot(request.headers.get("User-Agent", ""), admits_assistants=site.ai_assistants):
            return HttpResponse(
                "This blog does not serve AI bots.\n", status=403, content_type="text/plain"
            )
        return None

    def process_response(self, request: HttpRequest, response: HttpResponse) -> HttpResponse:
        site = getattr(request, "current_site", None)
        if site is not None and site.ai_bots != Site.AIBots.IGNORE:
            # A shared cache would give a bot the page of a reader, or the other way round.
            patch_vary_headers(response, ["User-Agent"])
        return response
