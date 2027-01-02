<h1>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/wordmark-dark.svg">
    <img src="docs/assets/wordmark-light.svg" alt="Chapisho" height="56">
  </picture>
</h1>

Chapisho is a fast, secure blog engine for your own server.
You write in the browser, and your readers get static pages.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/shots/editor-dark.webp">
  <img src="docs/assets/shots/editor-light.webp" alt="A draft in the editor with the slash menu open and the details beside it">
</picture>

**[Website](https://chapisho.org)** · [Install](https://chapisho.org/install/) · [Guide](https://chapisho.org/guide/) · [Themes](https://chapisho.org/themes/) · [Trailer (36 seconds)](https://chapisho.org/assets/trailer.mp4)

- Articles, notes, photos and links, each with its own feed
- Drafts, planned posts and versions that you can compare and restore
- Several blogs in one installation, each with its own domain, theme and team
- Mastodon and webmentions: share posts, collect replies and answer them
- Themes with Liquid and Tailwind, and an import from Ghost and WordPress
- Finished pages that Caddy serves without Chapisho, see [how fast that is](https://chapisho.org/reference/speed/)
- Passkeys in place of passwords, and no tracking

## Install

Version 1.0 is not released yet, and the downloads in the guides work once it is.
The [changelog](https://chapisho.org/changelog/) lists what it contains.

Chapisho runs with Docker Compose on a Linux server.
[Install](https://chapisho.org/install/) compares the three ways to set it up, and the [guide](https://chapisho.org/guide/) explains the first steps.

## Develop

Chapisho is a Django project.
You need [mise](https://mise.jdx.dev/), gettext and a running PostgreSQL server.

```sh
git clone https://github.com/oliverandrich/chapisho.git
cd chapisho
mise run bootstrap
mise run manage claim
mise run runserver
```

`claim` prints the link that creates the first account.

[AGENTS.md](AGENTS.md) holds the commands and conventions, for people and coding agents alike.
Questions and bugs belong into the [issues](https://github.com/oliverandrich/chapisho/issues).

## License

Copyright (C) 2026 Oliver Andrich and contributors

Chapisho is free software under the [GNU Affero General Public License v3.0 or later](LICENSE).
The themes in `chapisho/themes` are under the MIT license, and so are the examples for authors of themes.
A theme that you write for Chapisho may stand under any license.
[Built on](https://chapisho.org/built-on/) names the projects that it uses.
