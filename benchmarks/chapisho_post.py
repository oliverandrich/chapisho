# SPDX-License-Identifier: AGPL-3.0-or-later
# speed.py sends this to the Django shell, and fills in WORDS.
from chapisho.models import Domain, Membership, Post, Site, User

site = Site.objects.create(name="Benchmark", slug="benchmark")
Domain.objects.create(site=site, host="chapisho.test", is_primary=True)
author = User.objects.create(username="ada", name="Ada Example")
Membership.objects.create(user=author, site=site, role=Membership.Role.ADMIN)

shared = {"version": 1, "format": "", "indent": 0, "direction": None}
words = {"type": "text", "text": "WORDS", "detail": 0, "format": 0, "mode": "normal", "style": ""}
paragraph = {"type": "paragraph", "children": [{**words, "version": 1}], **shared}

post = Post.objects.create(site=site, author=author)
post.draft.title = "Hello World"
post.draft.content = {"root": {"type": "root", "children": [paragraph], **shared}}
post.draft.save()
post.publish()
print(f"/{post.address}/")
