---
description: The templates of a theme, its layout, tags, filters and translations.
---

# Templates

## Pages

Each kind of page has a template.
Its result goes into `layout.liquid`, which holds the frame around it.

| Template | Page |
| --- | --- |
| `timeline` | The latest posts, and the posts of a tag or an author |
| `entry` | A post or a page |
| `archive` | All posts by year |
| `photos` | All photos by year |
| `series` | The parts of a series |
| `search` | The search and its results |
| `password` | The form in front of a post or a whole blog |
| `404` | An address that does not exist |

[Data](data.md) lists what each of them gets.

## The layout

```liquid
<!DOCTYPE html>
<html lang="{{ site.language }}">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>{% if entry.title != blank %}{{ entry.title }} – {% endif %}{{ site.name }}</title>
        <link rel="stylesheet" href="{{ 'theme.css' | asset_url }}">
        {{ content_for_head }}
    </head>
    <body>
        <a href="#content">{{ 'skip' | t }}</a>
        {% if notice %}<p>{{ notice }}</p>{% endif %}
        <header><a href="/">{{ site.name }}</a></header>
        <main id="content">
            {{ content_for_layout }}
        </main>
    </body>
</html>
```

`content_for_layout`
:   The result of the page's template.

`content_for_head`
:   What Chapisho adds: feeds, the icon, texts for shared links and the scripts for videos and images.
    Without it, these parts do not work.
    Put it after your stylesheets, or a colour that somebody chose has no effect.

`notice`
:   A sentence at the top of a preview.
    Show it, so nobody takes a preview for the blog.

`template`
:   The name of the page's template, such as `entry`.

The link to `#content` lets people with a keyboard skip the menu.

## Parts

`render` inserts another template.
It sees only what you pass to it.

```liquid
{% render 'person', about: entry.author %}
```

This inserts `templates/person.liquid`, which knows the author as `about`.
Do not give a value the name of the file, or Liquid drops it.

## Tags

`assign`, `break`, `capture`, `case`, `comment`, `continue`, `cycle`, `echo`, `for`, `if`, `liquid`, `raw`, `render`, `unless` and the comment `#`.

`include`, `tablerow`, `increment` and `decrement` are not available.

## Filters

Four filters belong to Chapisho:

| Filter | Example | Result |
| --- | --- | --- |
| `asset_url` | `{{ 'theme.css' | asset_url }}` | The address of a file in `assets` |
| `t` | `{{ 'archive' | t }}` | A text from `locales` |
| `date` | `{{ entry.date | date: 'short' }}` | A date in the language and time zone of the blog |
| `strip_html` | `{{ entry.content | strip_html }}` | The text without tags |

`date` knows these forms:

| Form | Shows |
| --- | --- |
| `long`, or none | The date with the name of the month |
| `short` | The date in numbers |
| `day` | Day and month, without the year |
| `iso` | The form for the attribute `datetime` |

These filters of Liquid work as well:

- **Text**: `append`, `capitalize`, `downcase`, `escape`, `newline_to_br`, `prepend`, `remove`, `replace`, `slice`, `split`, `strip`, `truncate`, `truncatewords`, `upcase`, `url_encode`
- **Numbers**: `at_least`, `at_most`, `ceil`, `divided_by`, `floor`, `minus`, `modulo`, `plus`, `round`, `times`
- **Lists**: `first`, `join`, `last`, `map`, `reverse`, `size`, `sort`, `where`
- **Any value**: `default`

Values are escaped when a template shows them.
Only texts that Chapisho made as HTML keep their tags, such as `entry.content`.

## Translations

Each file in `locales` holds texts by a key, such as `en.json`:

```json
{
    "theme_name": "My theme",
    "theme_description": "One column and large pictures.",
    "skip": "Skip to content",
    "archive": "Archive",
    "reply_on": "Reply on {name}",
    "likes": {
        "one": "{count} like",
        "other": "{count} likes"
    }
}
```

```liquid
{{ 'reply_on' | t: name: network.name }}
{{ 'likes' | t: count: network.likes }}
```

`t` takes the language of the blog.
If a text is missing there, it takes the English one, and without that it shows the key.
With `count`, it chooses the right form for the number.

Chapisho reads the text `credit` itself, such as `Photo:`.
It stands before the name in the captions of `entry.content` and in the large view of an image.
Without this text, readers see the name alone.
