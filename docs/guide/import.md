---
description: How to move a Ghost blog to Chapisho, with its posts, images and old addresses.
---

# Import from Ghost

You can bring the posts, pages, tags and images of a Ghost blog into a blog on Chapisho.
Links to the old addresses go on working.

Admins find the import under **Settings > Blog > Import**.

## Move a blog

The export of Ghost contains no images.
Chapisho loads them from the old blog, which therefore has to be online during the import.
Import first, and move the domain afterwards.

1. **Create the new blog** with a temporary domain, such as `new.example.org`.
2. **Export the old one.** In Ghost, open **Settings > Advanced > Import/Export** and download the export.
   The JSON file and the ZIP file with all data both work.
3. **Start the import.** Enter the address of the old blog, choose the file and press **Start the import**.
   You can leave the page while the import runs.
4. **Read the report.** It names each post that needs a look, and what is missing there.
5. **Look through the new blog** at its temporary domain.
6. **Move the domain.** Let the DNS of the old domain lead to your server, add it under **Settings > Blog > Domains** and make it the primary one.

Keep the old blog until you have checked the new one.
Once the domain has moved, Chapisho can no longer load anything from it.

## What becomes of your posts

| In Ghost | In Chapisho |
| --- | --- |
| Published posts and pages | Published, with their dates |
| Drafts and planned posts | Drafts |
| Posts for members | Drafts, so that nobody reads them by mistake |
| Tags | Tags with the same address. Internal ones, whose name begins with `#`, are left out |
| Feature image | Cover image. Readers see it if the blog [shows covers](images.md#cover-images) |
| Excerpt | Excerpt, up to 300 characters |
| Title and description for X, Facebook and search engines | Title and description when shared, from the fields for Facebook or else for search engines |
| Author | The member of the blog with the same email address, or else the person who imports |
| Members, newsletters, comments, theme, menus | Not imported |

No post is announced again.
The import sends no [webmentions](reactions.md) and shares nothing on Mastodon.
Feed readers may show the latest posts once more, since they have new addresses.

## What becomes of the blocks

| In Ghost | In Chapisho |
| --- | --- |
| Text, heading, list, quote, divider | The same |
| Image, gallery, bookmark, code, HTML | The same [block](blocks.md) |
| Markdown | Text and tables, or a block for HTML if it contains an image |
| HTML with a table alone | A [table](blocks.md#table). One with images or lists in its cells stays HTML |
| Callout | Infobox |
| Toggle | A heading with the text below it |
| YouTube, Vimeo, posts from Mastodon and others | The same [embed](embeds.md) |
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

## Import again

You can start the import as often as you like, such as after you wrote another post on the old blog.
It brings only what is missing.
Posts that are here already stay as they are, also those in the trash.

An image that could not be loaded does not come with a second import, since its post is there already.
Delete the post for good and import again, or upload the image yourself.

## Posts with an old format

Ghost stored its texts in another format before version 5.
The import leaves such posts out, and the report names them.
Open and save each one in Ghost, then export and import again.
