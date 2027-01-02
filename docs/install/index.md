---
title: Install Chapisho
description: Three ways to install Chapisho, and what it does not include yet.
---

# Install Chapisho

!!! note "Not released yet"

    Chapisho 1.0 is not released yet.
    The downloads in these guides work once it is.

Chapisho runs with Docker Compose on a Linux server.
There are three ways, which differ in what stands in front of it:

| Guide | For |
| --- | --- |
| [Recommended installation](recommended.md) | Most servers. Caddy runs in Docker, manages the HTTPS certificates and serves the blogs from files. |
| [Studio on Tailscale](tailscale.md) | People who use Tailscale. The studio is on your tailnet only, and the blogs are public. |
| [Your own proxy](own-proxy.md) | Servers on which a Caddy or another proxy already runs. |

If you are not sure, take the first one.

Each of them brings its own PostgreSQL.
If you already run a server, you can [use that one](own-postgres.md).

## Not included yet

- There is no import from WordPress. One from [Ghost](../guide/import.md) exists.
- Posts can be shared on Mastodon, but not yet on Bluesky.
- Readers can follow a blog through its feeds, but not by email.
