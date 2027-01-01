---
description: What readers send, what Chapisho stores, and which other servers it contacts.
---

# Privacy

This page helps you write a privacy policy.
It describes Chapisho with its own themes, and does not replace legal advice.

## What a browser loads

Pages, fonts, styles and images come from your server.
There is no tracking and no advertising.

These parts load from other servers:

| Part | When |
| --- | --- |
| Videos from YouTube and PeerTube | After a click |
| The original of a post from Mastodon, Bluesky or X | After a click |
| Frames, such as maps, charts and Vimeo | After a click, or immediately if the blog is [set so](../guide/embeds.md#frames-wait-for-a-click) |

The other server then learns the IP address of the reader, and may set cookies.

## Cookies

A blog sets no cookie for its readers, with one exception.
If somebody enters the password of a post or blog, a cookie remembers it for 30 days.

The studio uses cookies for the sign-in and for the protection of its forms.

## What the server stores about readers

- **The access log** holds each request for a page of a blog: time, address of the page, the page that linked to it, browser, and a shortened IP address.
  Caddy removes the second half of an IPv4 address before it writes the line, and three quarters of an IPv6 address.
  Cookies, search words and everything else behind a question mark are left out.
  The recommended installation deletes a line after about a week.
  [Settings](../operate/settings.md#the-access-log) has the details.
  A proxy other than Caddy decides itself what it logs.
- **The logs of Chapisho itself** hold no IP address, no browser and no search words.
- **Passwords and the search** are limited per hour.
  For that, Chapisho stores a hash of the reader's address for about a day.

## Reactions

Replies hold the name, the text and the address of the reply, and for Mastodon a copy of the picture.
They come from public posts.
If somebody deletes their reply, Chapisho notices with one of its later checks and removes it.
You can delete any reaction yourself.
Of likes and shares on Mastodon, readers see only the number.

## Whom your server contacts

| Other server | Why |
| --- | --- |
| Your Mastodon server | To share posts and collect reactions, once you connected an account |
| Servers of people who reply | For their picture |
| Pages that you link or embed | For the title, the preview image and webmentions |
| Pages that send a webmention | To check that they really link to you |
| Your mail server | For invitations, if accounts are named by address |

Chapisho reports nothing to its developers.

## Images

An upload loses its metadata, such as the place where a photo was taken.
Images have addresses of their own.
Somebody who knows one can open the image, also of a draft or behind a password.
