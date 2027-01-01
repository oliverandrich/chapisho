# SPDX-License-Identifier: AGPL-3.0-or-later
"""Everything that a theme gets.

These are plain values, never a model, since a theme may come from anybody.
"""

from collections import defaultdict
from collections.abc import Generator, Iterable, Sequence
from contextlib import contextmanager
from dataclasses import asdict, replace
from typing import Any, cast

from django.db.models import Q, QuerySet
from django.utils import timezone, translation
from markupsafe import Markup

from chapisho import (
    content,
    images,
    passwords,
    site_icon,
    site_themes,
    social,
    theme,
)
from chapisho.addresses import entry_path, feed_url, list_url
from chapisho.middleware import SiteRequest
from chapisho.models import (
    SEARCH_FIELDS,
    Avatar,
    Draft,
    Entry,
    Image,
    Link,
    MastodonStatus,
    Mention,
    Post,
    PostDetails,
    PostDraft,
    ProfileLink,
    Series,
    Site,
    Tag,
    User,
)

DESCRIPTION_LENGTH = 200
# For a post without a title.
NAME_LENGTH = 80
# The newest ones below an entry.
MENTIONS_LENGTH = 200


def icon_link_data(link: Link | ProfileLink) -> dict[str, Any]:
    """What a theme gets of a link to a profile, of the site or of a person."""

    return {
        "title": str(link),
        "url": link.url,
        "icon": link.icon,
        "is_profile": social.service(link.service).is_profile,
    }


def picture_data(picture: content.Picture) -> dict[str, Any]:
    """What a theme gets of an image. The date is for the feeds."""

    data = asdict(picture)
    del data["texts_changed_at"]
    return data


def site_data(site: Site, *, is_locked: bool = False, path: str = "") -> dict[str, Any]:
    """What a theme gets about the site: its name, its icon and its links.

    Those to `path` in the menu and the footer are marked as the present page.
    A reader who does not know the password of the site gets its name alone.
    """

    links: dict[str, list[dict[str, Any]]] = {place.value: [] for place in Link.Place}
    data = {
        "name": site.name,
        "copyright": site.name,
        "description": "",
        "language": site.language,
        "icon": None,
        # A blog with a password has no feeds.
        "feed_url": "" if site.password else feed_url("atom"),
        **links,
    }
    if is_locked:
        return data

    found = Link.objects.filter(site=site).select_related("page__site")
    unused = ("content", *SEARCH_FIELDS)
    for link in found.defer(*(f"page__{name}" for name in unused)):
        if link.service:
            links[link.place].append(icon_link_data(link))
        elif link.page is None:
            shown = {"title": link.title, "url": link.url, "is_current": link.url == path}
            links[link.place].append(shown)
        elif link.page.is_reachable:
            title = link.title or link.page.title or link.page.address
            url = entry_path(link.page)
            links[link.place].append({"title": title, "url": url, "is_current": url == path})

    icon = site.icon_image(site_icon.MEDIUM) if site.icon else None
    own = {
        "copyright": site.copyright or site.name,
        "description": Markup(site.description_html),
        "icon": icon,
    }
    return data | links | own


def theme_images(site: Site, found: theme.Theme, stored: object) -> dict[str, Any]:
    """What a theme gets for each of its settings for an image, or nothing without one."""

    chosen = found.images(stored)
    if not chosen:
        return {}

    shown = Image.objects.filter(site=site, pk__in=chosen.values()).in_bulk()
    return {
        key: picture_data(images.picture(shown[pk])) if pk in shown else None
        for key, pk in chosen.items()
    }


@contextmanager
def localized(site: Site) -> Generator[None]:
    """Write dates as the readers of the site expect them, whatever their browser asks for."""

    with translation.override(site.language), timezone.override(site.time_zone):
        yield


def tag_data(tag: Tag) -> dict[str, str]:
    return {
        "name": tag.name,
        "url": list_url("tag", 1, tag.slug),
        "description": Markup(tag.description_html),
    }


def series_data(series: Series) -> dict[str, str]:
    return {
        "name": series.name,
        "url": list_url("series", 1, series.slug),
        "description": Markup(series.description_html),
    }


def series_of(text: Entry | Draft) -> content.SeriesBox | None:
    """The series of a post or of its draft, without its parts."""

    series = text.shown_series if isinstance(text, Post | PostDraft) else None
    if series is None:
        return None
    return content.SeriesBox(series.name, list_url("series", 1, series.slug), series.shows_box)


def series_box(entry: Entry, *, is_public: bool = True) -> content.SeriesBox | None:
    """The same with the public parts. The draft sees itself among them in any case."""

    post = cast(Post, entry)
    series = series_of(entry if is_public else entry.draft)
    if series is None:
        return None

    # A new series has no number and no parts.
    found = Post.objects.filter(series=post.series_id if is_public else post.draft.series_id)
    shown = Q(pk__in=found.public().values("pk"))
    if not is_public:
        shown |= Q(pk=entry.pk)
    posts = [] if post.draft.new_series and not is_public else list(found.filter(shown).in_series())
    if not is_public and post not in posts:
        # Publishing puts it there.
        posts.append(post)
    first = first_images(entry.site, posts)
    parts = [
        content.Part(
            entry.label
            if post == entry and not is_public
            else name_of_post(post, first.get(post.pk)),
            entry_path(post),
            is_current=post == entry,
        )
        for post in posts
    ]
    # The page of the series does not exist either then.
    return replace(series, parts=parts) if parts else None


def credit_label(site: Site) -> str:
    """The word of the theme before the name in a credit, or "" if it has none."""

    try:
        found = site_themes.load(site, site.theme)
    except Exception:
        # render() in blog.py shows the default theme then, and logs the error.
        found = theme.load(theme.DEFAULT)
    with localized(site):
        label = found.text("credit")
    return "" if label == "credit" else label


def entry_data(
    entry: Entry,
    pictures: dict[int, content.Picture],
    *,
    is_public: bool = True,
    series: content.SeriesBox | None = None,
    credit_label: str | None = None,
) -> dict[str, Any]:
    """What a theme gets about a post or page: the version of its readers or the draft.

    Only the page of a post passes its `series`, since lists leave the box out.
    `credit_label` comes from credit_label(), once for all entries of a page.
    """

    text = entry if is_public else entry.draft
    state, excerpt = text.content, text.excerpt
    with localized(entry.site):
        html = content.render(
            state, pictures, on_page=True, series=series, credit_label=credit_label
        )
    of_post = text if isinstance(text, Post | PostDraft) else None
    is_unlisted = of_post is not None and of_post.is_unlisted
    # The page of a tag does not show an unlisted post, and may not exist without it.
    tags = of_post.shown_tags if of_post and not is_unlisted else []
    return {
        "is_unlisted": is_unlisted,
        "is_start_page": entry.is_start_page,
        "kind": entry.kind if isinstance(entry, Post) else "page",
        "title": text.title,
        "url": entry_path(entry, text.address),
        # Unlike the URL, it stays the same for a start page.
        "address": text.address,
        "reference": reference_data(of_post),
        "author": author_data(entry),
        "date": text.published_at or timezone.now(),
        "updated": entry.updated_at or text.published_at,
        "images": [picture_data(picture) for picture in content.shown_images(state, pictures)],
        "cover": cover_data(entry, text.cover, pictures),
        "content": Markup(html),
        # The first words of the text would stand there twice.
        "lead": excerpt,
        "excerpt": excerpt or content.teaser(html, Entry.EXCERPT_LENGTH),
        # Search engines cut a longer one, but that of the author stays whole.
        "description": text.share_description
        or excerpt
        or content.teaser(html, DESCRIPTION_LENGTH),
        "share_title": text.share_title,
        "minutes": content.reading_minutes(content.plain_text(html)),
        "tags": [tag_data(tag) for tag in tags],
    }


def cover_data(
    entry: Entry, cover: dict, pictures: dict[int, content.Picture]
) -> dict[str, Any] | None:
    """The image above the text, if the site uses covers."""

    picture = pictures.get(cover.get("image", 0))
    if picture is None or not entry.may_have_cover:
        return None
    return picture_data(picture) | {"caption": cover.get("caption", "")}


def reference_data(post: PostDetails | None) -> dict[str, str] | None:
    """The page that a post answers, likes or shares. Its title comes from there."""

    if post is None or not post.reference:
        return None
    return {
        "kind": post.reference_kind,
        "url": post.reference,
        "title": post.reference_name,
        "host": post.reference_host,
    }


def author_of(entry: Entry) -> User | None:
    """The person the blog names. The username is the login, so it is no substitute for a name."""

    if not isinstance(entry, Post) or not entry.site.shows_authors:
        return None
    return entry.author if entry.author and entry.author.name else None


def author_data(entry: Entry) -> dict[str, Any] | None:
    author = author_of(entry)
    if author is None:
        return None

    # Without a public post, the person has no page. An unlisted one or a draft may be the only one.
    is_public = isinstance(entry, Post) and entry.is_reachable and not entry.is_unlisted
    url = list_url("author", 1, author.slug) if author.slug and is_public else ""
    return person_data(entry.site, author, url)


def person_data(site: Site, author: User, url: str) -> dict[str, Any]:
    """What a theme gets about a person. `url` leads to their page on the blog."""

    # The view runs in the language that the browser asks for.
    found = author.links.all()  # ty: ignore[missing-attribute]
    with translation.override(site.language):
        links = [icon_link_data(link) for link in found]
    return {
        "name": author.name,
        "url": url,
        "bio": author.bio,
        "photo": author.photo.url if author.photo else "",
        "links": links,
        "handle": next((link.handle for link in found if link.handle), ""),
    }


def page_data(request: SiteRequest, entry: Entry) -> dict[str, Any]:
    """The same for the page of its own."""

    site = request.current_site
    pictures = images.pictures(site, entry.shown_content)
    # An unlisted post stays open on a locked blog, but the titles of the others do not.
    series = None if passwords.is_locked(request, site) else series_box(entry)
    return entry_data(entry, pictures, series=series, credit_label=credit_label(site))


def public_data(request: SiteRequest, entries: Sequence[Entry]) -> list[dict[str, Any]]:
    contents = (entry.shown_content for entry in entries)
    pictures = images.pictures(request.current_site, *contents)
    label = credit_label(request.current_site)
    return [entry_data(entry, pictures, credit_label=label) for entry in entries]


def mention_data(entry: Entry) -> dict[str, Any]:
    """The approved reactions to a post or page. The words in them come from strangers."""

    field = "post" if isinstance(entry, Post) else "page"
    shown = Mention.objects.filter(**{field: entry}, status=Mention.Status.SHOWN)
    names = {"likes": Mention.Kind.LIKE, "reposts": Mention.Kind.REPOST}
    # Each has a limit of its own, so that many of one kind leave room for the replies.
    replies = shown.exclude(kind__in=names.values())[:MENTIONS_LENGTH]
    # Of those on a network, readers see the number alone.
    named = shown.filter(origin=Mention.Origin.WEBMENTION)
    people = {name: named.filter(kind=kind)[:MENTIONS_LENGTH] for name, kind in names.items()}
    return {
        "replies": reply_data(entry, list(replies)),
        "networks": network_data(entry, shown),
        **{
            name: [{"name": each.author_name or each.host, "url": each.url} for each in found]
            for name, found in people.items()
        },
    }


def network_data(entry: Entry, shown: QuerySet[Mention]) -> list[dict[str, Any]]:
    """The networks that a post is on, and how many people like and share it there."""

    if not isinstance(entry, Post):
        return []
    found = MastodonStatus.objects.filter(post=entry).exclude(status_id="").exclude(url="")
    status = found.exclude(problem=MastodonStatus.Problem.GONE).first()
    if status is None:
        return []

    # Those of a former status are not on the page behind the link.
    people = shown.filter(source__startswith=f"{status.source}/")
    return [
        {
            "name": Mention.Origin.MASTODON.label,
            "url": status.url,
            "likes": people.filter(kind=Mention.Kind.LIKE).count(),
            "reposts": people.filter(kind=Mention.Kind.REPOST).count(),
        }
    ]


def reply_data(entry: Entry, replies: list[Mention]) -> list[dict[str, Any]]:
    """The replies in the order of the conversation, each with its `depth` below the post.

    Liquid has no recursion for a tree that is safe with the replies of strangers.
    """

    known = {reply.source: reply for reply in replies}
    # Readers may not see a reply that another one answers.
    parents = {}
    if any(reply.answers for reply in replies):
        parents = dict(entry.mentions.exclude(answers="").values_list("source", "answers"))  # ty: ignore[missing-attribute]

    def above(reply: Mention) -> str:
        """The next reply above that readers see."""

        passed = {reply.source}
        source = reply.answers
        while source and source not in known:
            if source in passed:
                return ""
            passed.add(source)
            source = parents.get(source, "")
        return source

    below = defaultdict(list)
    # The oldest first, since a conversation starts there.
    for reply in sorted(replies, key=lambda reply: reply.published_at or reply.received_at):
        below[above(reply)].append(reply)

    people = {reply.person for reply in replies if reply.person}
    avatars = Avatar.objects.filter(site=entry.site_id, person__in=people)
    pictures = {avatar.person: avatar.file.url for avatar in avatars}

    data = []
    waiting = [(reply, 0) for reply in reversed(below.pop("", []))]
    while waiting or below:
        if not waiting:
            # Replies that answer each other in a circle, which no server should send.
            waiting = [(each, 0) for each in reversed(below.pop(next(iter(below))))]
        reply, depth = waiting.pop()
        waiting += [(each, depth + 1) for each in reversed(below.pop(reply.source, []))]
        answered = known.get(reply.answers)
        data.append(
            {
                "name": name_of(reply),
                "url": reply.url,
                "title": reply.title,
                "warning": reply.warning,
                "text": reply.text,
                "date": reply.published_at or reply.received_at,
                "avatar": pictures.get(reply.person, ""),
                "attachments": reply.attachments,
                "is_own": reply.is_own,
                "depth": depth,
                "to": name_of(answered) if answered else "",
                "on": place_of(reply),
            }
        )
    return data


def name_of(mention: Mention) -> str:
    return mention.author_name or mention.person or mention.host


def place_of(mention: Mention) -> str:
    """The network of a reply, or the site that sent it unless its host is the name already."""

    if mention.origin != Mention.Origin.WEBMENTION:
        return mention.get_origin_display()
    return mention.host.removeprefix("www.") if name_of(mention) != mention.host else ""


def first_images(site: Site, posts: Iterable[Post]) -> dict[int, content.Picture]:
    """The first image of each photo, with the number of the post as key."""

    # The preview of a series holds a post that may never have been public.
    photos = [post for post in posts if post.kind == Post.Kind.PHOTO and post.content]
    pictures = images.pictures(site, *(post.content for post in photos))
    shown = {post.pk: content.shown_images(post.content, pictures) for post in photos}
    return {pk: first for pk, found in shown.items() if (first := next(found, None))}


def name_of_post(post: Post, image: content.Picture | None) -> str:
    """Notes have no title, and photos may have no words but those about their images."""

    if post.title:
        return post.title

    names = (
        content.first_caption(post.content) if post.kind == Post.Kind.PHOTO else "",
        content.plain_text(content.render(post.content, {})),
        image.alt if image else "",
    )
    name = next((name for name in names if name.strip()), "")
    return content.whole_words(name, NAME_LENGTH) or post.reference_name


def archive_data(post: Post, image: content.Picture | None) -> dict[str, Any]:
    """What a theme gets of a post in the archive. `image` may name a photo without a title."""

    return {
        "kind": post.kind,
        "title": name_of_post(post, image),
        "url": entry_path(post),
        "date": post.published_at,
    }
