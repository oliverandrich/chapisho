---
description: What the import from WordPress takes along, and what becomes of its blocks, shortcodes and addresses.
---

# Import from WordPress

You can bring the posts, pages, categories, tags and images of a WordPress blog into a blog on Chapisho.
[Move a blog](index.md#move-a-blog) explains the steps.

## The export

In WordPress, open **Tools > Export**, choose **All content** and download the export file.
The choice matters, since an export of the posts alone does not name the images of a gallery.

Chapisho reads the XML file, and also a ZIP file with several of them.

## What becomes of your posts

| In WordPress | In Chapisho |
| --- | --- |
| Published posts and pages | Published, with their dates |
| Drafts, pending and scheduled posts | Drafts |
| Private posts, and posts with a password | Drafts, so that nobody reads them by mistake |
| Posts in the trash | Left out |
| Tags and categories | Tags with the same address. The category "Uncategorized" is left out |
| Featured image | Cover image. Readers see it if the blog [shows covers](../guide/images.md#cover-images) |
| Excerpt | Excerpt, up to 300 characters |
| Title and description from Yoast or Rank Math | Title and description when shared |
| Author | The member of the blog with the same email address, or else the person who imports |
| Comments, menus, widgets, theme | Not imported |
| Entries of plugins, such as products or events | Not imported. The report counts them |

## What becomes of the text

Both kinds of texts work: those of the block editor, and older ones from the classic editor.

| In WordPress | In Chapisho |
| --- | --- |
| Paragraph, heading, list, quote, separator | The same |
| Image, gallery, code, custom HTML | The same [block](../guide/blocks.md) |
| Table | A [table](../guide/blocks.md#table). One with images or lists in its cells becomes HTML |
| Columns, group, cover, media and text | Their images and texts, one below the other |
| Buttons | Links |
| Details, accordion | A heading with the text below it |
| Verse | A paragraph with its line breaks |
| Footnotes | A numbered list at the same place |
| Synced patterns | Their content, as a part of each post |
| YouTube, Vimeo, posts from Mastodon and others | The same [embed](../guide/embeds.md) |
| Embeds of other sites | A bookmark |
| Video, audio, file | A link to the file on the old blog |
| Blocks that WordPress fills for each visit, such as the latest posts | Left out |

The import takes the largest copy of each image that WordPress has.
Captions keep their words and lose their links.
An image that led to another page no longer does.

Chapisho stores images, but no other files.
Move your videos and downloads to another place before you switch off the old blog, and change the links.
The report names each of them.

## Shortcodes and plugins

The import knows the shortcodes `[caption]`, `[gallery]`, `[embed]`, `[video]`, `[audio]`, `[code]` and `[youtube]`.
It removes those of plugins, keeps the words between them, and names them in the report.

Page builders such as Elementor or Divi store their own format.
Look through such pages after the import, or write them again.

## Old addresses

These addresses lead to the new ones, and so do links between your posts:

| Old address | Leads to |
| --- | --- |
| `/2024/05/a-day-at-the-sea/`, or any other form that your blog used | The post |
| `/?p=123` | The post |
| `/about/team/` | The page, which is now at `/team/` |
| `/category/boats/` | The tag |
| `/feed/` | The [Atom feed](../reference/addresses.md#feeds) |

Addresses of images and other files at `/wp-content/uploads/` do not go on working.

Some addresses belong to Chapisho itself, such as `/search/` and `/archive/`.
A page with one of them gets a number at its end, such as `/archive-2/`.
