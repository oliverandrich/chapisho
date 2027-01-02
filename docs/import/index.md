---
title: Import a blog
description: How to move a blog from Ghost or WordPress to Chapisho, with its images and old addresses.
---

# Import a blog

You can bring the posts, pages, tags and images of an old blog into a blog on Chapisho.
Links to the old addresses go on working.

| Your blog runs on | What the import does |
| --- | --- |
| Ghost | [Import from Ghost](ghost.md) |
| WordPress | [Import from WordPress](wordpress.md) |

Admins find the import under **Settings > Blog > Import**.

## Move a blog

The export of the old blog contains no images.
Chapisho loads them from there, so the old blog has to be online during the import.
Import first, and move the domain afterwards.

1. **Create the new blog** with a temporary domain, such as `new.example.org`.
2. **Export the old one.** [Ghost](ghost.md#the-export) and [WordPress](wordpress.md#the-export) have a page for it.
3. **Start the import.** Enter the address of the old blog, choose the file and press **Start the import**.
   You can leave the page while the import runs.
4. **Read the report.** It names each post that needs a look, and what is missing there.
5. **Look through the new blog** at its temporary domain.
6. **Move the domain.** Let the DNS of the old domain lead to your server, add it under **Settings > Blog > Domains** and make it the primary one.

Keep the old blog until you have checked the new one.
Once the domain has moved, Chapisho can no longer load anything from it.

No post is announced again.
The import sends no [webmentions](../guide/reactions.md) and shares nothing on Mastodon.
Feed readers may show the latest posts once more, since they have new addresses.

## Import again

You can start the import as often as you like, such as after you wrote another post on the old blog.
It brings only what is missing.
Posts that are here already stay as they are, also those in the trash.

An image that could not be loaded does not come with a second import, since its post is there already.
Delete the post for good and import again, or upload the image yourself.
