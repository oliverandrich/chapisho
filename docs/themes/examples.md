---
description: Pieces for your theme, such as a grid of pictures, replies and a field for the search.
---

# Examples

Copy a piece into the file that stands above the code, and change it as you like.
If a piece uses another template, the text names it.

Some of them need texts that you add to your [locales](texts.md).
They are in a block of their own then.

## The title in the tab

The layout gets the data of every page, so it can name each of them.
The name of the blog alone is the title of the start page.

```htmldjango title="templates/title.liquid"
{%- capture title -%}
    {%- case template -%}
        {%- when 'archive', 'photos', 'search' -%}{{ template | t }}
        {%- when '404' -%}{{ 'not_found' | t }}
        {%- when 'password' -%}{{ heading | t }}
        {%- when 'series' -%}{{ series.name }}
        {%- when 'timeline' -%}{% if is_blog %}{{ 'blog' | t }}{% endif %}{{ tag.name }}{{ author.name }}
        {%- when 'entry' -%}
            {%- if entry.is_start_page == false -%}
                {%- assign words = entry.excerpt | truncate: 60 -%}
                {{- entry.title | default: words -}}
            {%- endif -%}
    {%- endcase -%}
{%- endcapture -%}
<title>{% if title != blank %}{{ title }} – {% endif %}{{ site.name }}</title>
```

Insert it in the head of `layout.liquid`, and pass everything that it uses:

```htmldjango
{% render 'title', template: template, site: site, entry: entry, tag: tag,
    author: author, series: series, heading: heading, is_blog: is_blog %}
```

A note has no title, so its first words stand there.

```json
{
    "archive": "Archive",
    "blog": "Blog",
    "not_found": "Page not found",
    "photos": "Photos",
    "search": "Search"
}
```

## Images in the right size

Chapisho makes smaller copies of every image in the format AVIF.
`srcset` lists them, and `sizes` tells the browser how wide the image will be.
The browser then loads the smallest copy that is sharp.

```htmldjango title="templates/picture.liquid"
<picture>
    {% if image.srcset != blank %}
        <source type="image/avif" srcset="{{ image.srcset }}" sizes="{{ sizes }}">
    {% endif %}
    <img src="{{ image.src }}" width="{{ image.width }}"
         height="{{ image.height }}" alt="{{ image.alt }}">
</picture>
```

For a cover that is 640 pixels wide on a large screen, and as wide as the window on a phone:

```htmldjango
{% if entry.cover %}
    {% render 'picture', image: entry.cover, sizes: '(min-width: 640px) 640px, 100vw' %}
{% endif %}
```

`srcset` is empty for a short time after an upload, and the browser takes `src` then.

## A start page with pictures

A grid shows the cover of each post, or else its first image.
A post without an image shows its words, so none is missing.

The grid uses `picture.liquid` from above, and `pages.liquid` from [your first theme](first-theme.md#the-list-of-posts).

```htmldjango title="templates/timeline.liquid"
{% if tag %}<h1>{{ tag.name }}</h1>{% endif %}
{% if author %}<h1>{{ author.name }}</h1>{% endif %}

<div class="grid">
    {% for post in posts %}
        {% assign image = post.cover | default: post.images.first %}
        {% assign words = post.title | default: post.excerpt | default: post.reference.title %}
        <a class="h-entry" href="{{ post.url }}">
            {% if image %}
                {% render 'picture', image: image, sizes: '33vw' %}
            {% else %}
                <span>{{ words }}</span>
            {% endif %}
        </a>
    {% else %}
        <p>{{ 'nothing_yet' | t }}</p>
    {% endfor %}
</div>
{% render 'pages', newer_url: newer_url, older_url: older_url, archive_url: archive_url %}
```

```css
.grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 0.5rem; }
.grid img { width: 100%; height: auto; aspect-ratio: 1; object-fit: cover; }
```

Set `posts_per_page` in [`theme.json`](index.md#the-file-themejson) to 12 or 15, so the rows are full on every page but the last.

## The newest post large

`forloop.first` is true for the first post of each page.
Together with `newer_url`, it finds the newest one of all:

```htmldjango
{% for post in posts %}
    <article class="{% if forloop.first and newer_url == blank %}large{% endif %}">
        {% if post.title != blank %}<h2>{{ post.title }}</h2>{% endif %}
        {{ post.content }}
        <a href="{{ post.url }}">{{ post.date | date }}</a>
    </article>
{% endfor %}
```

## The author below a post

```htmldjango title="templates/person.liquid"
<aside class="p-author h-card">
    {% if about.photo != blank %}
        <img class="u-photo" src="{{ about.photo }}" width="80" height="80" alt="">
    {% endif %}
    <p class="p-name">
        {% if about.url != blank %}
            <a class="u-url" href="{{ about.url }}">{{ about.name }}</a>
        {% else %}
            {{ about.name }}
        {% endif %}
    </p>
    {% if about.bio != blank %}<p class="p-note">{{ about.bio }}</p>{% endif %}
    {% for item in about.links %}
        <a href="{{ item.url }}"{% if item.is_profile %} rel="me"{% endif %}
           aria-label="{{ item.title }}">{{ item.icon }}</a>
    {% endfor %}
</aside>
```

Insert it at the end of `entry.liquid`:

```htmldjango
{% if entry.author %}{% render 'person', about: entry.author %}{% endif %}
```

## Likes and replies

```htmldjango title="templates/mentions.liquid"
{% for network in found.networks %}
    <p>
        {% if network.likes > 0 %}{{ 'likes' | t: count: network.likes }}{% endif %}
        {% if network.reposts > 0 %}
            {{ 'reposts' | t: count: network.reposts }}
        {% endif %}
        <a href="{{ network.url }}">{{ 'reply_on' | t: name: network.name }}</a>
    </p>
{% endfor %}

{% if found.likes.size > 0 %}
    <p>
        {{ 'liked_by' | t }}
        {% for person in found.likes %}
            <a href="{{ person.url }}" rel="nofollow ugc">{{ person.name }}</a>
            {%- unless forloop.last %}, {% endunless %}
        {% endfor %}
    </p>
{% endif %}

{% for reply in found.replies %}
    <article class="depth-{{ reply.depth | at_most: 3 }}">
        <p>
            <a href="{{ reply.url }}" rel="nofollow ugc">{{ reply.name }}</a>
            <time datetime="{{ reply.date | date: 'iso' }}">{{ reply.date | date }}</time>
        </p>
        {% if reply.warning != blank %}
            <details><summary>{{ reply.warning }}</summary>
        {% endif %}
        {% if reply.text != blank %}<p>{{ reply.text | newline_to_br }}</p>{% endif %}
        {% if reply.attachments > 0 %}
            <p>{{ 'attachments' | t: count: reply.attachments, name: reply.on }}</p>
        {% endif %}
        {% if reply.warning != blank %}</details>{% endif %}
    </article>
{% endfor %}
```

Insert it in `entry.liquid`:

```htmldjango
{% render 'mentions', found: mentions %}
```

The replies are in the order of the conversation already.
`depth` tells how far to indent them, and `at_most` stops that after three steps:

```css
.depth-1 { margin-left: 1.5rem; }
.depth-2 { margin-left: 3rem; }
.depth-3 { margin-left: 4.5rem; }
```

The texts for it:

```json
{
    "attachments": {
        "one": "{count} attachment on {name}",
        "other": "{count} attachments on {name}"
    },
    "liked_by": "Liked by",
    "likes": { "one": "{count} like", "other": "{count} likes" },
    "reposts": { "one": "{count} share", "other": "{count} shares" },
    "reply_on": "Reply on {name}"
}
```

## The time it takes to read, and the last change

```htmldjango
{% if entry.kind == 'article' %}
    <p>{{ 'minutes' | t: count: entry.minutes }}</p>
{% endif %}
{% assign published = entry.date | date: 'short' %}
{% assign updated = entry.updated | date: 'short' %}
{% if updated != blank and updated != published %}
    <p>{{ 'updated_on' | t: date: updated }}</p>
{% endif %}
```

The comparison of the days leaves out a correction on the day of the publication.
In the preview of a draft, `updated` can be empty.

```json
{
    "minutes": { "one": "{count} minute", "other": "{count} minutes" },
    "updated_on": "Updated on {date}"
}
```

## A field for the search on every page

```htmldjango
{% if template != 'password' and template != 'search' %}
    <form action="/search/" role="search">
        <input name="q" type="search" maxlength="200" aria-label="{{ 'search' | t }}">
        <button>{{ 'search' | t }}</button>
    </form>
{% endif %}
```

It belongs into the layout.
The condition leaves it out in front of a blog with a password.
The page of the search has a field of its own.

## A logo in place of the name

Declare the setting in `theme.json`:

```json title="theme.json"
{
    "name": "my-theme",
    "settings": [
        {"key": "logo", "type": "image"}
    ]
}
```

The layout shows the image that somebody chose, or else the name of the blog:

```htmldjango
<a href="/">
    {% if settings.logo %}
        <img src="{{ settings.logo.src }}" width="{{ settings.logo.width }}"
             height="{{ settings.logo.height }}" alt="{{ site.name }}">
    {% else %}
        {{ site.name }}
    {% endif %}
</a>
```

The studio needs a name for the setting:

```json
{
    "setting_logo": "Logo"
}
```

[Settings](settings.md) explains the other types.
