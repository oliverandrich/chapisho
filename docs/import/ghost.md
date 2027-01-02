---
description: What the import from Ghost takes along, and what becomes of its blocks and addresses.
---

# Import from Ghost

You can bring the posts, pages, tags and images of a Ghost blog into a blog on Chapisho.
[Move a blog](index.md#move-a-blog) explains the steps.

## The export

In Ghost, open **Settings > Advanced > Import/Export** and download the export.
The JSON file and the ZIP file with all data both work.

Ghost stored its texts in another format before version 5.
The import leaves such posts out, and the report names them.
Open and save each one in Ghost, then export and import again.

## What becomes of your posts

| In Ghost | In Chapisho |
| --- | --- |
| Published posts and pages | Published, with their dates |
| Drafts and planned posts | Drafts |
| Posts for members | Drafts, so that nobody reads them by mistake |
| Tags | Tags with the same address. Internal ones, whose name begins with `#`, are left out |
| Feature image | Cover image. Readers see it if the blog [shows covers](../guide/images.md#cover-images) |
| Excerpt | Excerpt, up to 300 characters |
| Title and description for X, Facebook and search engines | Title and description when shared, from the fields for Facebook or else for search engines |
| Author | The member of the blog with the same email address, or else the person who imports |
| Members, newsletters, comments, theme, menus | Not imported |

## What becomes of the blocks

| In Ghost | In Chapisho |
| --- | --- |
| Text, heading, list, quote, divider | The same |
| Image, gallery, bookmark, code, HTML | The same [block](../guide/blocks.md) |
| Markdown | Text and tables, or a block for HTML if it contains an image |
| HTML with a table alone | A [table](../guide/blocks.md#table). One with images or lists in its cells stays HTML |
| Callout | Infobox |
| Toggle | A heading with the text below it |
| YouTube, Vimeo, posts from Mastodon and others | The same [embed](../guide/embeds.md) |
| Embeds of other sites | A frame if Ghost stored one, or else a bookmark |
| Button | A link |
| Header, product, call to action | Their image, text and link |
| Video, audio, file | A link to the file on the old blog |
| Signup and email blocks | Left out |

Chapisho stores images, but no other files.
Move your videos and downloads to another place before you switch off the old blog, and change the links.
The report names each of them.

Captions keep their words and lose their links.

## Old addresses

A post on Ghost has an address like `/a-day-at-the-sea/`.
On Chapisho, it ends with a short code: `/a-day-at-the-sea-k3f9/`.
The old address leads to the new one, and so do links between your posts.

Pages and tags keep their addresses.
Some addresses belong to Chapisho itself, such as `/search/` and `/archive/`.
A page with one of them gets a number at its end, such as `/archive-2/`.

The feed of Ghost at `/rss/` leads to the [Atom feed](../reference/addresses.md#feeds).
