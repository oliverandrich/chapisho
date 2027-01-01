---
description: Every address of a blog, its feeds and its Markdown.
---

# Addresses and feeds

## Pages

| Address | What is there |
| --- | --- |
| `/` | The latest posts, or the start page |
| `/blog/` | The latest posts, if a page is the start page |
| `/<title>-<code>/` | A post. The code finds it, so former titles lead to the present address. |
| `/<title>/` | A page |
| `/archive/` | All posts by date |
| `/photos/` | All photos |
| `/search/` | The search, 60 times per hour for one reader |
| `/tag/<name>/` | The posts with a tag |
| `/series/<name>/` | The parts of a series |
| `/author/<name>/` | The posts of a person, if the blog shows authors |

## Feeds

Every feed has the whole text, as Atom and as [JSON Feed](https://www.jsonfeed.org/).

| Feed | Atom | JSON Feed |
| --- | --- | --- |
| All posts | `/feed.xml` | `/feed.json` |
| Articles | `/feed/articles.xml` | `/feed/articles.json` |
| Notes | `/feed/notes.xml` | `/feed/notes.json` |
| Photos | `/feed/photos.xml` | `/feed/photos.json` |
| Links | `/feed/links.xml` | `/feed/links.json` |
| A tag | `/tag/<name>/feed.xml` | `/tag/<name>/feed.json` |
| An author | `/author/<name>/feed.xml` | `/author/<name>/feed.json` |

A blog with a password has no feeds.

## For machines

| Address | What is there |
| --- | --- |
| `/sitemap.xml` | All public pages, for search engines |
| `/robots.txt` | What bots may read |
| `/llms.txt` | A list of posts for AI bots, on blogs that [support them](ai-bots.md) |
| `/<address>.md` | A post or page as Markdown, on these blogs |
| `/webmention/` | Where other sites send webmentions |
