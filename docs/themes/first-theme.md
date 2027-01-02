---
description: A small theme from an empty folder to the upload, file by file.
---

# Your first theme

This guide builds a theme from an empty folder.
It has a menu, a list of posts, an archive, a page with photos and a dark mode.
At the end you know what each file is for.

![A blog in the finished theme, with a menu and two posts](../assets/shots/first-theme-light.webp#only-light)
![A blog in the finished theme, with a menu and two posts](../assets/shots/first-theme-dark.webp#only-dark)

If you would rather change something that exists, start with [a copy of a theme](index.md#change-an-existing-theme).

## The folder

Create a folder `my-theme` with three folders in it:

```text
my-theme/
├── assets/
├── locales/
└── templates/
```

The first file is `theme.json` with the name of the theme:

```json title="theme.json"
{
    "name": "my-theme"
}
```

## The layout

The layout is the frame around every page: the head, the header and the footer.
The page itself appears in place of `content_for_layout`.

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
    <body>
        {% if notice %}<p class="notice">{{ notice }}</p>{% endif %}
        <header>
            <a class="name" href="/">{{ site.name }}</a>
            <nav>
                {% for item in site.menu %}
                    <a href="{{ item.url }}"{% if item.is_current %} aria-current="page"{% endif %}>
                        {{- item.title -}}
                    </a>
                {% endfor %}
                {% if template != 'password' %}<a href="/search/">{{ 'search' | t }}</a>{% endif %}
            </nav>
        </header>
        <main>
            {{ content_for_layout }}
        </main>
        <footer>
            {% for item in site.footer %}
                <a href="{{ item.url }}">{{ item.title }}</a>
            {% endfor %}
            <p>© {{ site.copyright }}</p>
        </footer>
    </body>
</html>
```

`content_for_head` holds what Chapisho adds, such as the feeds and the script for videos.
`notice` tells that a page is a preview.
A hyphen in the brackets, such as in `{{- item.title -}}`, [removes the white space](liquid.md#blank-lines-and-comments) at that side.

## The list of posts

`timeline` shows the latest posts, and also the posts of a tag or an author.
An article appears with its title and first words, and everything else in full.
The line with the arrow leads to the page that a post recommends or answers.

```htmldjango title="templates/timeline.liquid"
{% if tag %}<h1>{{ tag.name }}</h1>{% endif %}
{% if author %}<h1>{{ author.name }}</h1>{% endif %}

{% for post in posts %}
    <article class="h-entry">
        {% if post.title != blank %}
            <h2 class="p-name"><a href="{{ post.url }}">{{ post.title }}</a></h2>
        {% endif %}
        {% if post.reference %}
            <p>→ <a href="{{ post.reference.url }}">{{ post.reference.title }}</a></p>
        {% endif %}
        {% if post.kind == 'article' and post.title != blank %}
            <p class="p-summary">{{ post.excerpt }}</p>
        {% else %}
            <div class="e-content">{{ post.content }}</div>
        {% endif %}
        <p class="date">
            <a class="u-url" href="{{ post.url }}">
                <time class="dt-published" datetime="{{ post.date | date: 'iso' }}">
                    {{- post.date | date -}}
                </time>
            </a>
        </p>
    </article>
{% else %}
    <p>{{ 'nothing_yet' | t }}</p>
{% endfor %}

{% render 'pages', newer_url: newer_url, older_url: older_url %}
```

The last line inserts a file of its own, since the archive and the photos need the same links:

```htmldjango title="templates/pages.liquid"
{% if newer_url or older_url %}
    <nav class="pages">
        {% if newer_url %}
            <a href="{{ newer_url }}" rel="prev">{{ 'newer' | t }}</a>
        {% endif %}
        {% if older_url %}
            <a href="{{ older_url }}" rel="next">{{ 'older' | t }}</a>
        {% endif %}
    </nav>
{% endif %}
```

The classes `h-entry`, `p-name` and the like are for [other sites](styles.md#classes-for-other-sites), which read them after a webmention.

## A post

`entry` shows a single post or page.
A page shows no date, and the title of a start page stays out.

```htmldjango title="templates/entry.liquid"
<article class="h-entry">
    {% if entry.title != blank and entry.is_start_page == false %}
        <h1 class="p-name">{{ entry.title }}</h1>
    {% endif %}
    {% if entry.cover %}
        <img src="{{ entry.cover.src }}" width="{{ entry.cover.width }}"
             height="{{ entry.cover.height }}" alt="{{ entry.cover.alt }}">
    {% endif %}
    {% if entry.reference %}
        <p>→ <a href="{{ entry.reference.url }}">{{ entry.reference.title }}</a></p>
    {% endif %}
    <div class="e-content">{{ entry.content }}</div>
    {% if entry.kind != 'page' %}
        <p class="date">
            <time class="dt-published" datetime="{{ entry.date | date: 'iso' }}">
                {{- entry.date | date -}}
            </time>
            {% for tag in entry.tags %}
                <a href="{{ tag.url }}" rel="tag">{{ tag.name }}</a>
            {% endfor %}
        </p>
    {% endif %}
</article>
```

## The other pages

Four short templates follow.
The archive lists all posts by year:

```htmldjango title="templates/archive.liquid"
{% assign untitled = 'untitled' | t %}
<h1>{{ 'archive' | t }}</h1>
{% for year in years %}
    <h2>{{ year.year }}</h2>
    <ul>
        {% for post in year.posts %}
            <li>
                {{ post.date | date: 'day' }}
                <a href="{{ post.url }}">{{ post.title | default: untitled }}</a>
            </li>
        {% endfor %}
    </ul>
{% endfor %}
{% render 'pages', newer_url: newer_url, older_url: older_url %}
```

The page with the photos is built in the same way:

```htmldjango title="templates/photos.liquid"
{% assign untitled = 'untitled' | t %}
<h1>{{ 'photos' | t }}</h1>
{% for year in years %}
    <h2>{{ year.year }}</h2>
    <div class="grid">
        {% for photo in year.photos %}
            <a href="{{ photo.url }}">
                {% assign words = photo.image.alt | default: photo.title | default: untitled %}
                <img src="{{ photo.image.src }}" alt="{{ words }}"
                     width="{{ photo.image.width }}" height="{{ photo.image.height }}" loading="lazy">
            </a>
        {% endfor %}
    </div>
{% endfor %}
{% render 'pages', newer_url: newer_url, older_url: older_url %}
```

A series lists its parts in their order:

```htmldjango title="templates/series.liquid"
{% assign untitled = 'untitled' | t %}
<h1>{{ series.name }}</h1>
{{ series.description }}
<ol>
    {% for part in parts %}
        <li><a href="{{ part.url }}">{{ part.title | default: untitled }}</a></li>
    {% endfor %}
</ol>
```

An address that does not exist gets this page:

```htmldjango title="templates/404.liquid"
<h1>{{ 'not_found' | t }}</h1>
<p><a href="/">{{ 'to_the_start' | t }}</a></p>
```

The form for a password is the last template:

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

A template for the search is optional.
Without one, the blog uses that of the default theme inside your layout.
Its classes have no styles in your theme.

## The texts

The templates name their texts by a key, such as `{{ 'archive' | t }}`.
The texts themselves are in one file for each language:

```json title="locales/en.json"
{
    "theme_name": "My theme",
    "theme_description": "A small theme with a dark mode.",
    "archive": "Archive",
    "newer": "Newer",
    "not_found": "Page not found",
    "nothing_yet": "Nothing here yet.",
    "older": "Older",
    "open": "Open",
    "password": "Password",
    "photos": "Photos",
    "protected": "This post needs a password",
    "protected_blog": "This blog needs a password",
    "search": "Search",
    "to_the_start": "Go to the start page",
    "too_many_attempts": "Too many attempts. Please try again in an hour.",
    "untitled": "Untitled",
    "wrong_password": "This password is not right."
}
```

For a blog in German, add a `de.json` with the same keys.
[Texts](texts.md) explains more.

## The styles

```css title="assets/theme.css"
:root {
  color-scheme: light dark;
  --accent: light-dark(#0f766e, #5eead4);
}
body {
  max-width: 40rem;
  margin: 0 auto;
  padding: 1.5rem;
  font: 1.125rem/1.6 system-ui, sans-serif;
}
a { color: var(--accent); }
img { display: block; max-width: 100%; height: auto; }

header { display: flex; flex-wrap: wrap; gap: 0.5rem 1.5rem; margin-bottom: 3rem; }
header .name { font-weight: bold; }
header nav { display: flex; flex-wrap: wrap; gap: 1rem; }
[aria-current] { text-decoration: none; }

article { margin-bottom: 3rem; }
footer { margin-top: 3rem; }
input, button { padding: 0.4rem 0.75rem; font: inherit; }
.date { font-size: 0.9rem; }
.pages { display: flex; justify-content: space-between; }
.grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 0.5rem; }
.grid img { width: 100%; aspect-ratio: 1; object-fit: cover; }

/* The blocks of a post. */
figure { margin: 1.5rem 0; }
pre { overflow-x: auto; padding: 0.75rem; border: 1px solid; }
.infobox, .series { margin: 1.5rem 0; padding: 0 1rem; border: 1px solid; }
.table { overflow-x: auto; }
.table :is(th, td) { padding: 0.4rem 0.75rem; border-bottom: 1px solid; }
.video iframe { width: 100%; height: auto; aspect-ratio: 16 / 9; border: 0; }
```

`color-scheme` and `light-dark()` follow the system of the reader.
[Styles](styles.md) shows the HTML of every block that a post can hold.

## The upload

1. Pack the folder as a ZIP file.
   In the Finder of a Mac, this is **Compress** in the context menu, and on Windows **Compress to** or **Send to**.
   In a terminal, it is this command:

    ```sh
    zip -r my-theme.zip my-theme
    ```

2. Open **Settings > Design > Look** in the studio and drop the file on **Upload a theme**.
3. Press **Preview** beside the theme to see your latest posts in it.
   The links there lead to the blog in its present theme.
4. Press **Use**.

If a template has a mistake, the upload usually names the file and the line:

```text
templates/timeline.liquid, line 19: unknown filter 'dat'
```

Correct it, pack the folder again and repeat the upload.
Once the blog uses the theme, a new version waits until you press **Take over**.

## What you can add

The theme works, but it is small.
It leaves out the description of the blog, the excerpt above a post, the links to social media and the feed.
[Templates](templates.md) and [Data](data.md) show these values.

These sections have a piece for more:

- [Smaller copies of images](examples.md#images-in-the-right-size), which load faster
- [Likes and replies](examples.md#likes-and-replies) from Mastodon and other blogs
- [The author](examples.md#the-author-below-a-post) below a post
- [Better titles](examples.md#the-title-in-the-tab) for the tab of the browser
- [A setting](settings.md) for the accent colour
