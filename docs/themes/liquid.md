---
description: How Liquid works in the templates of a theme, with every tag and filter.
---

# Liquid

[Liquid](https://shopify.github.io/liquid/) is the language of the templates.
A template is an HTML file with places for values and a few commands.
This page explains what you need for a theme, and where Chapisho differs from other systems with Liquid.

## The two kinds of brackets

```htmldjango
<h1>{{ site.name }}</h1>
{% if site.menu.size > 0 %}
    <p>There is a menu.</p>
{% endif %}
```

`{{ … }}` shows a value.
`{% … %}` holds a command, which is called a tag.
Everything else goes to the reader as it stands.

A dot leads into a value: `site.name` is the `name` of the `site`.
[Data](data.md) lists all values, and [Templates](templates.md) tells which page gets which of them.

## Conditions

```htmldjango
{% if post.kind == 'photo' %}
    A photo
{% elsif post.kind == 'link' or post.kind == 'note' %}
    Something short
{% else %}
    An article
{% endif %}
```

The comparisons are `==`, `!=`, `<`, `>`, `<=`, `>=` and `contains`.
Combine them with `and` and `or`.
Liquid has no brackets for groups, and it reads from right to left.
For anything complicated, put one `if` into another.

`unless` is the opposite of `if`.
`case` compares one value with several others:

```htmldjango
{% case post.kind %}
    {% when 'note', 'photo' %}{{ post.content }}
    {% when 'link' %}<a href="{{ post.reference.url }}">{{ post.reference.title }}</a>
    {% else %}{{ post.excerpt }}
{% endcase %}
```

### Is there a value?

Test a text or a list with `blank`:

```htmldjango
{% if entry.title != blank %}<h1>{{ entry.title }}</h1>{% endif %}
```

`{% if entry.title %}` alone is a common mistake.
An empty text, an empty list and the number 0 all count as true in Liquid.
Only `false` and a value that does not exist count as false.

| Value | `{% if value %}` | `{% if value != blank %}` |
| --- | --- | --- |
| A text with words | true | true |
| An empty text | **true** | false |
| A list without items | **true** | false |
| 0 | **true** | **true** |
| Nothing, such as a missing cover | false | false |

Compare numbers with 0, such as `{% if network.likes > 0 %}`.

A misspelled name is no error, but a value that does not exist.
If something does not appear, look at the spelling first.

## Loops

`for` repeats its content for each item of a list:

```htmldjango
<ul>
    {% for post in posts %}
        <li><a href="{{ post.url }}">{{ post.title }}</a></li>
    {% else %}
        <li>{{ 'nothing_yet' | t }}</li>
    {% endfor %}
</ul>
```

The part after `else` appears for an empty list.
You choose the name `post` yourself, and it exists only inside the loop.

Inside a loop, `forloop` tells where you are:

| Value | What it is |
| --- | --- |
| `forloop.index` | The number of the item, from 1 |
| `forloop.first`, `forloop.last` | Whether it is the first or the last one |
| `forloop.length` | How many items there are |

```htmldjango
{% for tag in entry.tags %}{{ tag.name }}{% unless forloop.last %}, {% endunless %}{% endfor %}
```

A loop can take a part of a list, or start at its end:

```htmldjango
{% for post in posts limit: 3 %}{{ post.title }}{% endfor %}
{% for post in posts offset: 3 %}{{ post.title }}{% endfor %}
{% for post in posts reversed %}{{ post.title }}{% endfor %}
```

`continue` goes to the next item, and `break` ends the loop.

`posts.size` is the number of items, `posts.first` the first and `posts.last` the last one.

## Values of your own

`assign` gives a name to a value:

```htmldjango
{% assign image = entry.cover | default: entry.images.first %}
{% if image %}<img src="{{ image.src }}" alt="{{ image.alt }}">{% endif %}
```

`capture` does the same with a piece of the template:

```htmldjango
{% capture details %}
    {% if entry.author %}{{ entry.author.name }}{% endif %}
    {% for tag in entry.tags %}{{ tag.name }} {% endfor %}
{% endcapture %}
{% if details != blank %}<p>{{ details }}</p>{% endif %}
```

This is useful for an element that should only appear with content.

Such a value exists in its own template alone.
The layout does not get what the template of the page assigned.

## Filters

A filter changes a value.
It stands after a `|`, and its options after a colon:

```htmldjango
{{ entry.title | upcase }}
{{ entry.excerpt | truncate: 80 }}
{{ entry.excerpt | truncatewords: 20 | upcase }}
```

Several filters work from left to right.
Inside a condition, a filter is not possible.
Use `assign` first:

```htmldjango
{% assign label = entry.title | default: entry.excerpt | truncate: 60 %}
{% if label != blank %}<title>{{ label }}</title>{% endif %}
```

## Parts

`render` inserts another template.
Use it for what several pages have in common, such as the links to older and newer posts.

```htmldjango
{% render 'pages', newer_url: newer_url, older_url: older_url %}
```

This inserts `templates/pages.liquid`:

```htmldjango title="templates/pages.liquid"
<nav>
    {% if newer_url %}
        <a href="{{ newer_url }}" rel="prev">{{ 'newer' | t }}</a>
    {% endif %}
    {% if older_url %}
        <a href="{{ older_url }}" rel="next">{{ 'older' | t }}</a>
    {% endif %}
</nav>
```

A part gets only what you pass to it.
It does not even have `site` and `settings`, unless you write `site: site`.

Do not give a value the name of the file, or Liquid drops it.
So write `{% render 'person', about: entry.author %}`, not `person: entry.author`.

## HTML and escaping

Values are escaped when a template shows them.
A title such as `Salt & <b>Wind</b>` appears exactly like that, and cannot break your page.

Texts that Chapisho made as HTML keep their tags:

- `content` of an entry
- `description` of `site`, `tag` and `series`
- `passage` of a search result
- `icon` of a link in `site.social` or in the `links` of a person

There is no filter that turns other texts into HTML.

Do not shorten HTML with `truncate`, since it could cut a tag in half.
`strip_html` takes out the tags first, as in `{{ tag.description | strip_html | truncate: 80 }}`.
For the first words of a post, use `excerpt`, which is plain text already.

## Blank lines and comments

Tags leave blank lines in the page, which a browser ignores.
Where a space matters, a hyphen in the brackets removes the white space at that side:

```htmldjango
<p>
    {%- for tag in entry.tags -%}
        <a href="{{ tag.url }}">{{ tag.name }}</a>
    {%- endfor -%}
</p>
```

Two forms of comments stay out of the page:

```htmldjango
{% # For a single line %}
{% comment %}
    For several lines
{% endcomment %}
```

## Tags

| Tag | For |
| --- | --- |
| `if`, `unless`, `case` | [Conditions](#conditions) |
| `for`, `break`, `continue` | [Loops](#loops) |
| `cycle` | Values in turn inside a loop, such as `{% cycle 'left', 'right' %}` |
| `assign`, `capture` | [Values of your own](#values-of-your-own) |
| `render` | [Parts](#parts) |
| `echo` | The same as `{{ … }}`, for use inside `liquid` |
| `liquid` | Several tags without brackets, one on each line |
| `raw` | Text with brackets that Liquid leaves alone |
| `comment`, `#` | [Comments](#blank-lines-and-comments) |

`include`, `tablerow`, `increment` and `decrement` are not available.

## Filters of Chapisho

| Filter | Example | Result |
| --- | --- | --- |
| `asset_url` | `{{ 'theme.css' | asset_url }}` | The address of a file in `assets` |
| `t` | `{{ 'archive' | t }}` | A [text of the theme](texts.md) in the language of the blog |
| `date` | `{{ entry.date | date }}` | `May 17, 2026` |
| `strip_html` | `{{ '<b>Salt</b> and wind' | strip_html }}` | `Salt and wind` |

`date` writes a date in the language and time zone of the blog.
It has four forms, and other formats such as `'%Y'` have no effect.
On a blog in English, they look like this:

| Filter | Example | Result |
| --- | --- | --- |
| `date` | `{{ entry.date | date: 'long' }}` | `May 17, 2026` |
| `date` | `{{ entry.date | date: 'short' }}` | `05/17/2026` |
| `date` | `{{ entry.date | date: 'day' }}` | `May 17` |
| `date` | `{{ entry.date | date: 'iso' }}` | `2026-05-17T11:30:00+02:00` |

The last one is for the attribute `datetime` of `<time>`.

## Filters of Liquid

The examples with `posts` use two of them, the article "Low tide" and the photo "Harbour".

**Text**

| Filter | Example | Result |
| --- | --- | --- |
| `append` | `{{ 'low' | append: ' tide' }}` | `low tide` |
| `prepend` | `{{ 'tide' | prepend: 'low ' }}` | `low tide` |
| `capitalize` | `{{ 'low tide' | capitalize }}` | `Low tide` |
| `upcase` | `{{ 'tide' | upcase }}` | `TIDE` |
| `downcase` | `{{ 'TIDE' | downcase }}` | `tide` |
| `replace` | `{{ 'low tide' | replace: 'low', 'high' }}` | `high tide` |
| `remove` | `{{ 'low tide' | remove: 'low ' }}` | `tide` |
| `slice` | `{{ 'harbour' | slice: 0, 3 }}` | `har` |
| `split` | `{{ 'sea,wind' | split: ',' | last }}` | `wind` |
| `strip` | `{{ ' tide ' | strip }}` | `tide` |
| `truncate` | `{{ 'The sea is calm' | truncate: 10 }}` | `The sea...` |
| `truncatewords` | `{{ 'The sea is calm' | truncatewords: 2 }}` | `The sea...` |
| `newline_to_br` | `{{ reply.text | newline_to_br }}` | The text with a `<br />` at each line break |
| `escape` | `{{ '<b>' | escape }}` | `<b>` |
| `url_encode` | `{{ 'sea & wind' | url_encode }}` | `sea+%26+wind` |

**Numbers**

| Filter | Example | Result |
| --- | --- | --- |
| `plus` | `{{ 7 | plus: 2 }}` | `9` |
| `minus` | `{{ 7 | minus: 2 }}` | `5` |
| `times` | `{{ 7 | times: 2 }}` | `14` |
| `divided_by` | `{{ 7 | divided_by: 2 }}` | `3` |
| `modulo` | `{{ 7 | modulo: 2 }}` | `1` |
| `round` | `{{ 3.6 | round }}` | `4` |
| `ceil` | `{{ 3.2 | ceil }}` | `4` |
| `floor` | `{{ 3.8 | floor }}` | `3` |
| `at_least` | `{{ 2 | at_least: 5 }}` | `5` |
| `at_most` | `{{ 9 | at_most: 5 }}` | `5` |

`divided_by` drops the rest of whole numbers.
Write `2.0` to keep it.

**Lists**

| Filter | Example | Result |
| --- | --- | --- |
| `size` | `{{ posts | size }}` | `2` |
| `map` | `{{ posts | map: 'title' | join: ', ' }}` | `Low tide, Harbour` |
| `where` | `{{ posts | where: 'kind', 'photo' | map: 'title' }}` | `Harbour` |
| `sort` | `{{ posts | sort: 'title' | map: 'title' | join: ', ' }}` | `Harbour, Low tide` |
| `reverse` | `{{ posts | reverse | map: 'title' | join: ', ' }}` | `Harbour, Low tide` |
| `first` | `{{ posts | map: 'title' | first }}` | `Low tide` |
| `last` | `{{ posts | map: 'title' | last }}` | `Harbour` |
| `join` | `{{ posts | map: 'kind' | join: ' and ' }}` | `article and photo` |

**Any value**

| Filter | Example | Result |
| --- | --- | --- |
| `default` | `{{ '' | default: 'Untitled' }}` | `Untitled` |

## Limits

A theme may come from anybody, so a page has a budget for loops, filters, comparisons and assigned lists.
Normal templates stay far below it.
Loops inside loops over all posts can reach it.

A single template may have 100,000 characters.
