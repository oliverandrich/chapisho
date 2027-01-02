---
description: The texts of a theme in several languages, with numbers and names in them.
---

# Texts

You can write the words of your theme directly into the templates:

```htmldjango
<h1>Archive</h1>
```

That is enough for a blog in one language.
If your theme should work in several languages, put a key into the template and the words into the folder `locales`.
This page explains how.

## A file for each language

```json title="locales/en.json"
{
    "theme_name": "My theme",
    "theme_description": "One column and large pictures.",
    "archive": "Archive",
    "nothing_yet": "Nothing here yet."
}
```

```json title="locales/de.json"
{
    "theme_name": "Mein Theme",
    "theme_description": "Eine Spalte und große Bilder.",
    "archive": "Archiv",
    "nothing_yet": "Noch nichts da."
}
```

The filter `t` shows a text:

```htmldjango
<h1>{{ 'archive' | t }}</h1>
```

Name each file by the code of its language, such as `en.json`, `de.json` or `pt-br.json`.
`t` takes the language of the blog, which is set under **Settings > Blog > General**.
It looks in this order:

1. The language itself, such as `pt-br`
2. The language without the region, such as `pt`
3. English

If the text is missing everywhere, the key itself appears.
So if you use `t`, put every text into `en.json`.

## Names and numbers

A text can have places for values, in curly brackets:

```json
{
    "reply_on": "Reply on {name}"
}
```

```htmldjango
{% for network in mentions.networks %}
    <a href="{{ network.url }}">{{ 'reply_on' | t: name: network.name }}</a>
{% endfor %}
```

This shows "Reply on Mastodon".

A text with a number needs a form for one and a form for many.
`count` chooses between them:

```json
{
    "minutes": {
        "one": "{count} minute",
        "other": "{count} minutes"
    }
}
```

```htmldjango
{{ 'minutes' | t: count: entry.minutes }}
```

Some languages have more forms, such as `few` and `many` in Polish.
They are the plural categories of [Unicode](https://cldr.unicode.org/index/cldr-spec/plural-rules).
If a form is missing, `other` takes its place.

## Texts that Chapisho uses

You choose most keys yourself.
Chapisho looks for these, also in a theme for one language:

| Key | Where it appears |
| --- | --- |
| `theme_name`, `theme_description` | The list of themes in the studio |
| `setting_…` | The names of your [settings](settings.md) in the studio |
| `credit` | Before the name of a photographer, such as `Photo:` |
| `protected`, `protected_blog` | The values of `heading` on the page [password](templates.md#password) |
| `wrong_password`, `too_many_attempts` | The values of `problem` there |
| `too_many_searches` | The value of `problem` on the page [search](templates.md#search) |

Without `theme_name`, the studio shows the name from `theme.json`, and without `theme_description` no description.
A setting without a name appears with its key, such as `setting_accent`.

`protected` and the keys below it reach your template as values.
It can show them with `t`, or write words of its own for each one.

`credit` stands in the captions of `entry.content` and in the large view of an image.
Without this text, readers see the name alone.

Some words come from Chapisho itself, such as those of the button for a video.
They are there in German and English.
A blog in another language shows them in the default language of the server, usually English.
