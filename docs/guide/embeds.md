---
description: Videos, posts from other networks, link cards, frames and blocks with HTML.
---

# Embeds and HTML

Insert the block **Embed** and paste a link, or the embed code that the other site offers.
Of an embed code, Chapisho keeps the address, the height and the title.

## What a link becomes

| Link to | What the blog shows |
| --- | --- |
| YouTube, PeerTube | A preview image from your server. The video loads after a click. |
| Mastodon, Bluesky, X | A copy of the post as a card. A button loads the original. |
| Vimeo, TikTok, Instagram | The player of that site, in a frame |
| Any other page | A link card |

This is the card of a post from Mastodon in the editor:

![A post from Mastodon as a card, with the name and picture of its author, its words and its image](../assets/shots/block-social-post-light.webp#only-light)
![A post from Mastodon as a card, with the name and picture of its author, its words and its image](../assets/shots/block-social-post-dark.webp#only-dark)

Spotify, Datawrapper, maps and many others work with their embed code.
They become a frame too.

Some posts become a link card instead: those that not everybody may read, and those from Pixelfed, Friendica and Misskey.
X does not tell Chapisho about the images of a post.

## Frames wait for a click

A frame loads from the other site, which then learns the IP address of the reader.
By default, it loads after a click.

![A frame on the blog before the click: its title, a button that loads it, and a note on what the other site learns](../assets/shots/waiting-frame-light.webp#only-light)
![A frame on the blog before the click: its title, a button that loads it, and a note on what the other site learns](../assets/shots/waiting-frame-dark.webp#only-dark)

Under **Settings > Design > Look**, you can let frames load immediately.
Your privacy policy should name the sites then.

In the editor, frames always load, so everybody who opens the draft contacts the other site.

## Copies do not change

Cards and preview images are copies on your server.
If the original is edited or deleted, the copy stays.
**Load again** in the bar above the block fetches the present state.
If that fails, the old copy stays.

**Remove images** takes the images out of the card of a post.

Feeds contain a link in place of a frame.

## HTML of your own

Editors and admins can insert the block **HTML**, also with `<style>` and `<script>`.
The editor shows the result below the code.

- CSS applies to the block alone.
- A block with a script stands in a closed frame.
  The script can change its own block, but not the page around it, and it has no cookies.
- Handlers such as `onclick` are removed, and so are iframes.
  Use `addEventListener` and the block **Embed**.
- Nothing loads from other servers.
  Put images into the media of the blog and paste the code of a library into the block.
- Feeds get the HTML without styles and scripts.

Scripts run in the editor after a click on **Run JavaScript**.
Do that once before you publish, so the page reserves the right height.

Authors and contributors can move or delete such a block, but not change its code.
