---
description: Every value that the templates of a theme get.
---

# Data

A template gets plain values: texts, numbers, dates and lists.
A value that is not there is empty, so test it with `blank`:

```liquid
{% if entry.title != blank %}<h1>{{ entry.title }}</h1>{% endif %}
```

## On every page

| Value | What it is |
| --- | --- |
| `site` | The blog, see below |
| `settings` | The values of the theme's [settings](settings.md) |
| `template` | The name of the page's template |
| `content_for_head`, `content_for_layout`, `notice` | See [the layout](templates.md#the-layout) |

### site

| Value | What it is |
| --- | --- |
| `name` | The name of the blog |
| `copyright` | The line for the end of each page, without the ©. The name of the blog if nobody wrote one. |
| `description` | The description, as HTML |
| `language` | Such as `en` |
| `icon` | An image with `src`, `width` and `height`, or nothing |
| `feed_url` | The address of the feed. Empty for a blog with a password. |
| `menu`, `footer` | Links with `title`, `url` and `is_current` |
| `social` | Links with `title`, `url`, `icon` and `is_profile` |

`is_current` tells that a link leads to the present page.
The `icon` of a social link is an SVG that takes the colour of the text.
Add `rel="me"` to a link with `is_profile`, so other services can verify it.

Until a reader has entered the password of a blog, `site` holds only the name and the language.
`copyright` is the name then.

## timeline

| Value | What it is |
| --- | --- |
| `posts` | A list of [entries](#entry) |
| `newer_url`, `older_url` | The pages before and after this one, or nothing |
| `archive_url` | The address of the archive, on the pages with the latest posts |
| `is_blog` | True for the latest posts at `/blog/`, when a page is the start page |
| `tag` | On the page of a tag: `name`, `url` and `description` |
| `author` | On the page of an author: a [person](#person) |

## entry

The template gets `entry` and `mentions`.
The posts in a timeline have the same values as `entry`.

| Value | What it is |
| --- | --- |
| `kind` | `article`, `note`, `photo`, `link` or `page` |
| `title` | Empty for a note, and perhaps for a photo |
| `url` | The address |
| `content` | The whole text, as HTML |
| `lead` | The excerpt that somebody wrote, or nothing |
| `excerpt` | The same, or else the first words of the text |
| `description` | The text for search engines |
| `date`, `updated` | The publication and the last change |
| `minutes` | The time it takes to read |
| `images` | The [images](#image) of the text |
| `cover` | The [image](#image) above the text, or nothing |
| `tags` | Each with `name`, `url` and `description` |
| `author` | A [person](#person), or nothing if the blog shows no authors |
| `reference` | The page that the post answers, likes or shares, or nothing |
| `is_start_page` | True for the page at `/`. Leave its title out, since it is a name for the studio. |
| `is_unlisted` | True for a post that only the link reaches |

A `reference` has `url`, `title`, `host` and `kind`, which is `reply`, `like` or `repost`.
A post of the kind `link` always has one, and its title leads there.

`address` and `share_title` are there for Chapisho itself.

### image

| Value | What it is |
| --- | --- |
| `src` | The address |
| `srcset` | Smaller copies as AVIF. Empty until the server has made them. |
| `width`, `height` | In pixels |
| `alt` | The description |
| `credit`, `credit_url` | The name of the source, and perhaps its address. Put your text `credit` in front. |
| `caption` | The words below a cover. Other images have theirs in `content`. |

```liquid
<picture>
    {% if entry.cover.srcset != blank %}
        <source type="image/avif" srcset="{{ entry.cover.srcset }}" sizes="(min-width: 640px) 640px, 100vw">
    {% endif %}
    <img src="{{ entry.cover.src }}" width="{{ entry.cover.width }}" height="{{ entry.cover.height }}" alt="{{ entry.cover.alt }}">
</picture>
```

### person

| Value | What it is |
| --- | --- |
| `name` | The name |
| `url` | The page with their posts, or empty |
| `bio` | A sentence about them |
| `photo` | The address of a square photo, or empty |
| `links` | The same as `site.social` |
| `handle` | The account on Mastodon, such as `@ada@example.social` |

### mentions

| Value | What it is |
| --- | --- |
| `replies` | The replies, in the order of the conversation |
| `likes`, `reposts` | People from other blogs, with `name` and `url` |
| `networks` | Where the post is shared: `name`, `url` and the numbers `likes` and `reposts` |

Each reply has these values:

| Value | What it is |
| --- | --- |
| `name`, `url`, `avatar` | The person, the address of the reply, and a picture, if there is one |
| `title`, `text`, `date` | The reply itself, without HTML |
| `warning` | A content warning. Hide the text behind it, such as in `<details>`. |
| `attachments` | The number of images and files, which stay on the other server |
| `depth` | 0 for a reply to the post, 1 for a reply to that one, and so on |
| `to` | The name of the person it answers |
| `on` | Where it comes from, such as `Mastodon` |
| `is_own` | True for an answer of the blog |

## archive

`years`, each with `year` and `posts`.
A post has `kind`, `title`, `url` and `date`.
`newer_url` and `older_url` lead to the other pages.

## photos

`years`, each with `year` and `photos`.
A photo has `image`, `title`, `url` and `date`.
`newer_url` and `older_url` lead to the other pages.

## series

`series` has `name`, `url` and `description`.
`parts` lists the posts in their order, each with `kind`, `title`, `url`, `date` and `lead`.

## search

| Value | What it is |
| --- | --- |
| `query` | What somebody searched for |
| `number` | How many results there are |
| `hits` | Each with `kind`, `title`, `url`, `date` and `passage`. A page has no date. |
| `problem` | Empty, or `too_many_searches` |
| `previous_url`, `next_url` | The other pages of the results |

`passage` is HTML with the found words in `<mark>`.
The form sends the field `q` to `/search/`:

```liquid
<form action="/search/" role="search">
    <input name="q" type="search" value="{{ query }}" aria-label="{{ 'search' | t }}">
    <button>{{ 'search' | t }}</button>
</form>
```

## password

| Value | What it is |
| --- | --- |
| `heading` | `protected` for a post, `protected_blog` for a whole blog |
| `problem` | Empty, `wrong_password` or `too_many_attempts` |
| `action` | Where the form leads, or empty |

`heading` and `problem` are keys for `locales`, so show them with `t`.
The form sends the field `password`:

```liquid
<h1>{{ heading | t }}</h1>
{% if problem != blank %}<p role="alert">{{ problem | t }}</p>{% endif %}
<form method="post"{% if action != blank %} action="{{ action }}"{% endif %}>
    <label for="password">{{ 'password' | t }}</label>
    <input id="password" name="password" type="password" autocomplete="current-password" required>
    <button>{{ 'open' | t }}</button>
</form>
```

## 404

Only the values of every page.
