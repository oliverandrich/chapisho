---
description: Every template of a theme, when it is used, the data it gets and an example.
---

# Templates

## Pages

Each kind of page has a template in the folder `templates`.

| Template | Page | Address |
| --- | --- | --- |
| [`timeline`](#timeline) | The latest posts, and the posts of a tag or an author | `/`, `/blog/`, `/tag/…/`, `/author/…/` |
| [`entry`](#entry) | A post or a page | `/…/` |
| [`archive`](#archive) | All posts by year | `/archive/` |
| [`photos`](#photos) | All photos by year | `/photos/` |
| [`series`](#series) | The parts of a series | `/series/…/` |
| [`search`](#search) | The search and its results | `/search/` |
| [`password`](#password) | The form in front of a post or a whole blog | The address that somebody opened |
| [`404`](#404) | An address that does not exist | |

All of them and `layout` are required, except `search`.
Without it, the search uses the template of the default theme inside your layout.
Its classes have no styles in your theme.

When somebody opens a page, two templates take part:

1. Chapisho renders the template of the page with its data.
2. It renders `layout` with the same data.
   The result of the first step is there as `content_for_layout`.

Each section below lists the data of one template and shows the essentials of it.
Every template also gets `site`, `settings` and the other values that [Data](data.md#on-every-page) lists for every page.

## layout

The frame around every page: the head, the header, the menu and the footer.

| Value | What it is |
| --- | --- |
| `content_for_layout` | The result of the page's template |
| `content_for_head` | What Chapisho adds to the head |
| `notice` | A sentence at the top of a preview |
| `template` | The name of the page's template, such as `entry` |
| `site`, `settings` | The [blog](data.md#site) and your [settings](settings.md) |

The layout also gets the data of the page.
On a post this is `entry`, and on the page of a tag `tag`.

```htmldjango title="templates/layout.liquid"
<!DOCTYPE html>
<html lang="{{ site.language }}">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>
            {%- if entry.title != blank and entry.is_start_page == false -%}
                {{ entry.title }} –
            {% endif %}{{ site.name -}}
        </title>
        <link rel="stylesheet" href="{{ 'theme.css' | asset_url }}">
        {{ content_for_head }}
    </head>
    <body class="{{ template }}">
        <a href="#content">{{ 'skip' | t }}</a>
        {% if notice %}<p>{{ notice }}</p>{% endif %}
        <header>
            <a href="/">{{ site.name }}</a>
            <nav aria-label="{{ 'menu' | t }}">
                {% for item in site.menu %}
                    <a href="{{ item.url }}"{% if item.is_current %} aria-current="page"{% endif %}>
                        {{- item.title -}}
                    </a>
                {% endfor %}
            </nav>
        </header>
        <main id="content">
            {{ content_for_layout }}
        </main>
        <footer>
            {% for item in site.footer %}
                <a href="{{ item.url }}">{{ item.title }}</a>
            {% endfor %}
            {% if site.feed_url != blank %}
                <a href="{{ site.feed_url }}">{{ 'feed' | t }}</a>
            {% endif %}
            <p>© {{ site.copyright }}</p>
        </footer>
    </body>
</html>
```

`content_for_head` holds the feeds, the icon, texts for shared links and the scripts for videos and images.
Without it, these parts do not work.
Put it after your stylesheets.
A [colour](settings.md#colours-in-css) that somebody chose then replaces a value from your CSS for the same variable.

Show `notice`, so nobody takes a preview for the blog.

The link to `#content` lets people with a keyboard skip the menu.

## timeline

The list of posts. It serves three pages:

- The latest posts at `/`, or at `/blog/` if a page is the start page
- The posts of a tag, with `tag`
- The posts of an author, with `author`

| Value | What it is |
| --- | --- |
| `posts` | A list of [entries](data.md#entry), the newest first |
| `newer_url`, `older_url` | The pages before and after this one, or nothing |
| `archive_url` | The address of the archive, on the pages with the latest posts |
| `is_blog` | True for the latest posts at `/blog/` |
| `tag` | On the page of a tag: a [tag](data.md#tag) |
| `author` | On the page of an author: a [person](data.md#person) |

A page shows ten posts, unless [`theme.json`](index.md#the-file-themejson) says something else.
The first page has no `newer_url`, so this is the test for an introduction that should appear only once:

```htmldjango title="templates/timeline.liquid"
{% if tag %}
    <h1>{{ tag.name }}</h1>
    {% if newer_url == blank %}{{ tag.description }}{% endif %}
{% elsif author %}
    <h1>{{ author.name }}</h1>
    {% if newer_url == blank %}<p>{{ author.bio }}</p>{% endif %}
{% elsif newer_url == blank %}
    {{ site.description }}
{% endif %}

{% for post in posts %}
    <article class="h-entry">
        {% if post.kind == 'link' %}
            {% assign title = post.title | default: post.reference.title %}
            <h2><a class="u-repost-of" href="{{ post.reference.url }}">{{ title }}</a></h2>
        {% elsif post.title != blank %}
            <h2 class="p-name"><a href="{{ post.url }}">{{ post.title }}</a></h2>
        {% endif %}
        {% if post.kind == 'article' and post.title != blank %}
            <p class="p-summary">{{ post.excerpt }}</p>
        {% else %}
            <div class="e-content">{{ post.content }}</div>
        {% endif %}
        <a class="u-url" href="{{ post.url }}">
            <time datetime="{{ post.date | date: 'iso' }}" class="dt-published">
                {{- post.date | date -}}
            </time>
        </a>
    </article>
{% else %}
    <p>{{ 'nothing_yet' | t }}</p>
{% endfor %}

{% render 'pages', newer_url: newer_url, older_url: older_url, archive_url: archive_url %}
```

A note has no title, and a photo perhaps none.
Link the date in any case, so every post has a link to its page.

## entry

A single post or page.

| Value | What it is |
| --- | --- |
| `entry` | The [entry](data.md#entry) |
| `mentions` | The [likes and replies](data.md#mentions). Missing in a preview. |

```htmldjango title="templates/entry.liquid"
<article class="h-entry {{ entry.kind }}">
    {% if entry.kind == 'link' %}
        {% assign title = entry.title | default: entry.reference.title %}
        <h1><a class="u-repost-of" href="{{ entry.reference.url }}">{{ title }}</a></h1>
    {% elsif entry.title != blank and entry.is_start_page == false %}
        <h1 class="p-name">{{ entry.title }}</h1>
    {% endif %}
    {% if entry.lead != blank %}<p class="p-summary">{{ entry.lead }}</p>{% endif %}
    {% if entry.cover %}
        <figure>
            <img src="{{ entry.cover.src }}" width="{{ entry.cover.width }}"
                 height="{{ entry.cover.height }}" alt="{{ entry.cover.alt }}">
            {% render 'caption', image: entry.cover %}
        </figure>
    {% endif %}
    {% if entry.reference and entry.kind != 'link' %}
        <p>{% render 'reference', page: entry.reference %}</p>
    {% endif %}

    <div class="e-content">{{ entry.content }}</div>

    {% if entry.kind != 'page' %}
        <p>
            <time class="dt-published" datetime="{{ entry.date | date: 'iso' }}">
                {{- entry.date | date -}}
            </time>
        </p>
        {% for tag in entry.tags %}
            <a class="p-category" href="{{ tag.url }}" rel="tag">{{ tag.name }}</a>
        {% endfor %}
    {% endif %}
    {% if entry.author %}{% render 'person', about: entry.author %}{% endif %}
</article>
{% render 'mentions', found: mentions %}
```

These are the cases that are easy to miss:

- A **start page** has a title, but only as a name for the studio. Leave it out.
- A **link** has a title that leads to the other site.
- A **note** that answers another page has a `reference`. The reader needs it to understand the note.
- A **page** has a `date` too, which most blogs do not show.

There is no value for the next or the previous post.
Chapisho keeps finished pages, and a new post would change those of its neighbours.

The box with the parts of a series is part of `content`, if the blog shows one.

## archive

The titles of all posts, a hundred on each page.

| Value | What it is |
| --- | --- |
| `years` | The years, the latest first. Each has `year` and `posts`. |
| `newer_url`, `older_url` | The pages before and after this one, or nothing |

A post has only these values here:

| Value | What it is |
| --- | --- |
| `kind` | `article`, `note`, `photo` or `link` |
| `title` | The title, or else the first words. Empty only if there are none. |
| `url` | The address |
| `date` | The publication |

```htmldjango title="templates/archive.liquid"
{% assign untitled = 'untitled' | t %}
<h1>{{ 'archive' | t }}</h1>
{% for year in years %}
    <h2>{{ year.year }}</h2>
    <ul>
        {% for post in year.posts %}
            <li>
                <time datetime="{{ post.date | date: 'iso' }}">
                    {{- post.date | date: 'day' -}}
                </time>
                <a href="{{ post.url }}">{{ post.title | default: untitled }}</a>
            </li>
        {% endfor %}
    </ul>
{% else %}
    <p>{{ 'nothing_yet' | t }}</p>
{% endfor %}
{% render 'pages', newer_url: newer_url, older_url: older_url %}
```

A year with many posts can continue on the next page, which then starts with the same year.

## photos

All images in the texts of the public posts, sixty on each page.
Covers are not among them.
An image that several posts show appears once, with the newest of them.

| Value | What it is |
| --- | --- |
| `years` | The years, the latest first. Each has `year` and `photos`. |
| `newer_url`, `older_url` | The pages before and after this one, or nothing |

A photo has these values:

| Value | What it is |
| --- | --- |
| `image` | The [image](data.md#image) |
| `title` | The title of its post, or else the first words. May be empty. |
| `url` | The address of the post |
| `date` | The publication of the post |

```htmldjango title="templates/photos.liquid"
<h1>{{ 'photos' | t }}</h1>
{% for year in years %}
    <h2>{{ year.year }}</h2>
    <div class="photos">
        {% for photo in year.photos %}
            <a href="{{ photo.url }}">
                <picture>
                    {% if photo.image.srcset != blank %}
                        <source type="image/avif"
                                srcset="{{ photo.image.srcset }}" sizes="33vw">
                    {% endif %}
                    <img src="{{ photo.image.src }}"
                         width="{{ photo.image.width }}"
                         height="{{ photo.image.height }}"
                         alt="{{ photo.image.alt | default: photo.title }}"
                         loading="lazy">
                </picture>
            </a>
        {% endfor %}
    </div>
{% else %}
    <p>{{ 'nothing_yet' | t }}</p>
{% endfor %}
{% render 'pages', newer_url: newer_url, older_url: older_url %}
```

`loading="lazy"` lets the browser load an image only when the reader comes near it.

## series

The parts of a series on a single page, in their order.

| Value | What it is |
| --- | --- |
| `series` | The series, with `name`, `url` and `description` as HTML |
| `parts` | The posts |

A part has these values:

| Value | What it is |
| --- | --- |
| `kind`, `title`, `url`, `date` | The same as in the [archive](#archive) |
| `lead` | The excerpt that somebody wrote, or an empty text |

```htmldjango title="templates/series.liquid"
{% assign untitled = 'untitled' | t %}
<h1>{{ series.name }}</h1>
{{ series.description }}
<ol>
    {% for part in parts %}
        <li>
            <a href="{{ part.url }}">{{ part.title | default: untitled }}</a>
            {% if part.lead != blank %}<p>{{ part.lead }}</p>{% endif %}
        </li>
    {% endfor %}
</ol>
```

## search

The form of the search, and below it the results, twenty on each page.

| Value | What it is |
| --- | --- |
| `query` | What somebody searched for. Empty if the page shows the form alone. |
| `problem` | Empty, or `too_many_searches` |
| `number` | How many results there are in all |
| `hits` | The results on this page, the best ones first |
| `previous_url`, `next_url` | The other pages of the results, or nothing |

A result has these values:

| Value | What it is |
| --- | --- |
| `kind`, `title`, `url`, `date` | The same as in the [archive](#archive). The kind can also be `page`, which has no date. |
| `passage` | The place in the text, as HTML with the found words in `<mark>`. May be empty. |

The form sends the field `q` to `/search/`:

```htmldjango title="templates/search.liquid"
<h1>{{ 'search' | t }}</h1>
<form action="/search/" role="search">
    <input name="q" type="search" value="{{ query }}" maxlength="200"
           aria-label="{{ 'search' | t }}">
    <button>{{ 'search_now' | t }}</button>
</form>

{% if problem != blank %}
    <p role="alert">{{ problem | t }}</p>
{% elsif query != blank %}
    {% if number > 0 %}
        <p>{{ 'results' | t: count: number }}</p>
    {% else %}
        <p>{{ 'no_results' | t }}</p>
    {% endif %}
    {% assign untitled = 'untitled' | t %}
    {% for hit in hits %}
        <h2><a href="{{ hit.url }}">{{ hit.title | default: untitled }}</a></h2>
        {% if hit.passage != blank %}<p>… {{ hit.passage }} …</p>{% endif %}
        {% if hit.date %}<p>{{ hit.date | date }}</p>{% endif %}
    {% endfor %}
    {% if previous_url %}
        <a href="{{ previous_url }}" rel="prev">{{ 'previous' | t }}</a>
    {% endif %}
    {% if next_url %}<a href="{{ next_url }}" rel="next">{{ 'next' | t }}</a>{% endif %}
{% endif %}
```

`problem` is a key for your [texts](texts.md), so show it with `t`.

## password

The form that stands in front of a post or a whole blog.

| Value | What it is |
| --- | --- |
| `heading` | `protected` for a post, `protected_blog` for a whole blog |
| `problem` | Empty, `wrong_password` or `too_many_attempts` |
| `action` | Where the form leads, or empty |

`heading` and `problem` are keys for your [texts](texts.md), so show them with `t`.
The form sends the field `password`:

```htmldjango title="templates/password.liquid"
<h1>{{ heading | t }}</h1>
{% if problem != blank %}<p role="alert">{{ problem | t }}</p>{% endif %}
<form method="post"{% if action != blank %} action="{{ action }}"{% endif %}>
    <label for="password">{{ 'password' | t }}</label>
    <input id="password" name="password" type="password"
           autocomplete="current-password" required>
    <button>{{ 'open' | t }}</button>
</form>
```

The template tells nothing about the post, not even its title.
In front of a whole blog, [`site`](data.md#site) has only the name and the language, so the menu is empty.

## 404

An address that does not exist, or a post that is no longer there.
It gets only the values of every page:

```htmldjango title="templates/404.liquid"
<h1>{{ 'not_found' | t }}</h1>
<p><a href="/">{{ 'to_the_start' | t }}</a></p>
<p><a href="/search/">{{ 'search' | t }}</a></p>
```

## Parts of the themes

You can add any number of other templates and insert them with [`render`](liquid.md#parts).
If you start with a copy of one of the themes, you find these:

| Template | What it shows | What it gets |
| --- | --- | --- |
| `author` | The name for [other sites](styles.md#classes-for-other-sites), which readers do not see | `name`, `photo` and `url` |
| `caption` | The caption and the credit of a cover | `image`, an [image](data.md#image) |
| `icon_links` | The icons of social media | `links`, such as `site.social` |
| `kind_icon` | The icon for an article, a note, a photo or a link | `kind` and `class` |
| `link` | The title of a link, which leads to the other site | `post`, and `level` for the heading |
| `mentions` | Likes and replies | `found`, the [mentions](data.md#mentions) |
| `pages` | The links to older and newer posts | `newer_url`, `older_url` and `archive_url` |
| `person` | The box about the author below a post | `about`, a [person](data.md#person) |
| `profile` | The head of a start page or an author in Photos | `photo`, `name`, `text` and `links` |
| `reference` | The line with the page that a post answers, likes or shares | `page`, a [reference](data.md#reference) |
| `tile` | A post in the grid of Photos | `post` |

Plain has no `kind_icon`, and only Photos has `profile` and `tile`.
