# SPDX-License-Identifier: AGPL-3.0-or-later
"""Who may read which server-sent event topic. django-pg-sse runs the streams.

PG_SSE["CAN_SUBSCRIBE"] in settings.py points here.
"""

from django.http import HttpRequest
from django_pg_sse import close_streams
from django_pg_sse.permissions import can_subscribe as default_can_subscribe


def can_subscribe(request: HttpRequest, topic: str) -> bool:
    """Decides whether the requesting user may receive the events of `topic`.

    The default opens `public:` topics to everyone, here to every account, and `user:<pk>` to
    that user. An open stream takes a connection, so strangers get none.
    Every other kind stays closed. Add a case for each kind of topic the project adds.
    It runs when a stream opens; call close_streams() after taking access away.
    """

    # kind, _, key = topic.partition(":")
    # if kind == "room":
    #     return Membership.objects.filter(room=key, user=request.user.pk).exists()
    return request.user.is_authenticated and default_can_subscribe(request, topic)


def signed_out_everywhere(sender, user, **kwargs) -> None:
    """Closes the account's open streams once ithibati ended all its sessions.

    django-pg-sse closes streams on user_logged_out, which covers the current session alone.
    """

    close_streams(user=user)
