---
description: The values that the templates of a theme get, with examples.
---

# Data

A template gets plain values: texts, numbers, dates, lists, and objects that hold several of them.
[Templates](templates.md) tells which page gets which of them.
This page describes the objects that appear in several places.

An object in a list has the name that you give it.
So an entry is called `entry` on its own page, and usually `post` inside a loop over `posts`.

If there is nothing to show, a text is empty and an object is missing.
`{% if entry.title != blank %}` covers both.

## On every page

| Value | What it is |
| --- | --- |
| `site` | The [blog](#site) |
| `settings` | The values of the theme's [settings](settings.md) |
| `template` | The name of the page's template, such as `timeline` |
| `content_for_head` | What Chapisho adds to the head, for the [layout](templates.md#layout) |
| `content_for_layout` | The result of the page's template, only in the layout |
| `notice` | A sentence at the top of a preview, or nothing |

## site

The blog with its links.

| Value | What it is | Example |
| --- | --- | --- |
| `name` | The name of the blog | `Salt & Wind` |
| `description` | The description, as HTML | `<p>Notes from the coast.</p>` |
| `copyright` | The line for the end of each page, without the ©. The name of the blog if nobody wrote one. | `2026 Ada` |
| `language` | The language of the blog | `en` |
| `icon` | An image with `src`, `width` and `height`, or nothing | |
| `feed_url` | The address of the feed. Empty for a blog with a password. | `/feed.xml` |
| `menu`, `footer` | The links of the two menus | |
| `social` | The links to social media | |

A link in `menu` and `footer` has these values:

| Value | What it is | Example |
| --- | --- | --- |
| `title` | The text | `About` |
| `url` | The address | `/about/` |
| `is_current` | True if the link leads to the present page | `true` |

A link in `social` has these:

| Value | What it is | Example |
| --- | --- | --- |
| `title` | The name of the service, or the host of a website | `Mastodon` |
| `url` | The address | `https://example.social/@ada` |
| `icon` | An SVG that takes the colour of the text | `<svg …>` |
| `is_profile` | True for a profile, such as on Mastodon | `true` |

Add `rel="me"` to a link with `is_profile`, so other services can verify it:

```htmldjango
{% for item in site.social %}
    <a href="{{ item.url }}"{% if item.is_profile %} rel="me"{% endif %}
       aria-label="{{ item.title }}">{{ item.icon }}</a>
{% endfor %}
```

The icon has no text, so `aria-label` names the link for people with a screen reader.

Until a reader has entered the password of a blog, `site` holds only the name and the language.
`copyright` is the name then, and an image from a setting is missing.

## entry

A post or a page.
It is the value `entry` on its own page, and each item of `posts` in a [timeline](templates.md#timeline).

| Value | What it is | Example |
| --- | --- | --- |
| `kind` | `article`, `note`, `photo`, `link` or `page` | `article` |
| `title` | Empty for a note, and perhaps for other kinds | `Low tide` |
| `url` | The address | `/low-tide-k3x9/` |
| `content` | The whole text, as [HTML](styles.md#the-html-of-a-post) | `<p>The sea …</p>` |
| `lead` | The excerpt that somebody wrote, or an empty text | |
| `excerpt` | The same, or else the first words of the text | `The sea …` |
| `description` | The text for search engines | `The sea …` |
| `date` | The publication. The present time in the preview of a draft without a date. | |
| `updated` | The last change that readers saw. Missing in such a preview. | |
| `minutes` | The time it takes to read | `4` |
| `images` | The [images](#image) of the text, with the preview images of videos. The cover is not among them. | |
| `cover` | The [image](#image) above the text of an article or a page, or nothing | |
| `tags` | The [tags](#tag). Empty for a page and an unlisted post. | |
| `author` | A [person](#person), or nothing | |
| `reference` | The [page](#reference) that the post answers, likes or shares, or nothing | |
| `is_start_page` | True for the page at `/`. Leave its title out, since it is a name for the studio. | `false` |
| `is_unlisted` | True for a post that only the link reaches | `false` |

`address` and `share_title` are there for Chapisho itself.

The kinds differ in what they usually have:

| Kind | Title | In a list |
| --- | --- | --- |
| Article | Usually | The title and `excerpt` |
| Note | No | The whole `content` |
| Photo | Perhaps | The whole `content`, or the first of `images` |
| Link | Usually. It leads to `reference.url`. | The title and `content` |
| Page | Usually | Never in a list of posts |

`lead` and `excerpt` are for different places.
Above the whole text, use `lead`, or the first words would stand there twice.
In a list, use `excerpt`, which nearly always has words.

A date is no text yet.
Show it with the filter [`date`](liquid.md#filters-of-chapisho):

```htmldjango
<time datetime="{{ entry.date | date: 'iso' }}">{{ entry.date | date }}</time>
```

## tag

Each tag of an entry, and `tag` on the page of a tag.

| Value | What it is | Example |
| --- | --- | --- |
| `name` | The name | `Sea` |
| `url` | The page with its posts | `/tag/sea/` |
| `description` | The description, as HTML, or an empty text | |

```htmldjango
{% for tag in entry.tags %}
    <a href="{{ tag.url }}" rel="tag">{{ tag.name }}</a>
{% endfor %}
```

## reference

The page that a post answers, likes or shares.

| Value | What it is | Example |
| --- | --- | --- |
| `kind` | `reply`, `like` or `repost` | `reply` |
| `url` | The address | `https://example.org/tides/` |
| `title` | The title of that page, or else its host | `How tides work` |
| `host` | The name of the site | `example.org` |

A post of the kind `link` always has one.

```htmldjango
{% if entry.reference %}
    {% case entry.reference.kind %}
        {% when 'like' %}{{ 'liked' | t }}
        {% when 'repost' %}{{ 'shared' | t }}
        {% else %}{{ 'in_reply_to' | t }}
    {% endcase %}
    <a href="{{ entry.reference.url }}">{{ entry.reference.title }}</a>
{% endif %}
```

The classes `u-in-reply-to`, `u-like-of` and `u-repost-of` on this link tell [other sites](styles.md#classes-for-other-sites) the same.

## image

An image of a text, a cover, or an image from a [setting](settings.md).

| Value | What it is | Example |
| --- | --- | --- |
| `src` | The address of the image | |
| `srcset` | Smaller copies as AVIF with their widths. Empty until the server has made them. | |
| `width`, `height` | The size in pixels | `1600` |
| `alt` | The description for people who do not see the image | `A boat on the sand` |
| `credit` | The name of the source, or an empty text | `Ada` |
| `credit_url` | The address of the source, or an empty text | |
| `caption` | The words below a cover. Other images have theirs in `content`. | `At noon` |

Always write `width` and `height`.
The browser then keeps the place free, and the text does not move while the image loads.

[Images in the right size](examples.md#images-in-the-right-size) shows how to use `srcset`.

## person

The author of a post, and `author` on the page of an author.

| Value | What it is | Example |
| --- | --- | --- |
| `name` | The name | `Ada` |
| `url` | The page with their posts, or an empty text | `/author/ada/` |
| `bio` | A sentence about them, or an empty text | `Writes about the sea.` |
| `photo` | The address of a square photo, or an empty text | |
| `links` | Links to their profiles, with the same values as [`site.social`](#site) | |
| `handle` | The account on Mastodon, or an empty text | `@ada@example.social` |

`entry.author` is missing on a page, for an author without a name, and while the blog shows no authors.
The switch for it is in [the settings of the look](../guide/look.md#covers-authors-and-frames).

## mentions

What other people wrote about a post or a page, on its own page alone.

| Value | What it is |
| --- | --- |
| `replies` | The replies, in the order of the conversation |
| `likes`, `reposts` | People from other blogs, each with `name` and `url` |
| `networks` | Where the post is shared, such as Mastodon |

An item of `networks` has these values:

| Value | What it is | Example |
| --- | --- | --- |
| `name` | The name of the network | `Mastodon` |
| `url` | The post there. Readers can reply at this address. | |
| `likes`, `reposts` | How many people like or share it there | `12` |

So `mentions.likes` is a list of people, and `network.likes` a number.

Each reply has these values:

| Value | What it is | Example |
| --- | --- | --- |
| `name` | The person | `Grace` |
| `url` | The address of the reply | |
| `avatar` | The address of their picture, or an empty text | |
| `title` | The title of the reply. Usually empty. | |
| `text` | The reply itself, without HTML. Empty if it has only attachments. | `Lovely light!` |
| `date` | When it was written | |
| `warning` | A content warning, or an empty text. Hide the text behind it, such as in `<details>`. | `Spiders` |
| `attachments` | The number of images and files, which stay on the other server | `0` |
| `depth` | 0 for a reply to the post, 1 for a reply to that one, and so on | `1` |
| `to` | The name of the person it answers, or an empty text | `Ada` |
| `on` | The network or the site it comes from, or an empty text | `Mastodon` |
| `is_own` | True for an answer of the blog | `false` |

[Likes and replies](examples.md#likes-and-replies) shows a whole template.

Use `rel="nofollow ugc"` for links to these people.
It tells search engines that the links are not yours.
