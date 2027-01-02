---
description: The open source projects that Chapisho uses.
---

# Built on

Chapisho uses the work of many other projects.
These are the ones you meet most, with a thank you to everybody behind them.

## The foundation

| Project | What it does in Chapisho | License |
| --- | --- | --- |
| [Django](https://www.djangoproject.com/) | Everything between a request and its answer: models, forms, templates, translations and background tasks | BSD-3-Clause |
| [PostgreSQL](https://www.postgresql.org/) | Stores the texts, and also runs the search, the cache and the live updates | PostgreSQL |
| [Python](https://www.python.org/) | The language of the server | PSF-2.0 |
| [Granian](https://github.com/emmett-framework/granian) | Serves the application over HTTP | BSD-3-Clause |
| [Caddy](https://caddyserver.com/) | Recommended in front: fetches the certificates and can serve the finished pages | Apache-2.0 |
| [caddy-docker-proxy](https://github.com/lucaslorentz/caddy-docker-proxy) | Sets up Caddy from the labels in the Compose file, in the recommended installation | MIT |

## Writing and the studio

| Project | What it does in Chapisho | License |
| --- | --- | --- |
| [Lexical](https://lexical.dev/) | The base of the editor, by Meta | MIT |
| [htmx](https://htmx.org/) | Lets the server update parts of a page, without a JavaScript framework | 0BSD |
| [Tailwind CSS](https://tailwindcss.com/) | The styles of the studio and of themes | MIT |
| [Lucide](https://lucide.dev/) | The icons | ISC |
| [Simple Icons](https://simpleicons.org/) | The logos of the networks | CC0-1.0 |

## From a draft to a page

| Project | What it does in Chapisho | License |
| --- | --- | --- |
| [Liquid](https://shopify.github.io/liquid/), through [Python Liquid](https://jg-rp.github.io/liquid/) | The templates of the themes | MIT |
| [Pillow](https://python-pillow.org/) and [django-pictures](https://github.com/codingjoe/django-pictures) | Check, scale and convert the images | MIT-CMU, BSD-2-Clause |
| [Pygments](https://pygments.org/) | Colours the code | BSD-2-Clause |
| [Pele](https://pele.run) and [QuickJS](https://github.com/quickjs-ng/quickjs) | Draw the diagrams from Mermaid text | MIT |
| [nh3](https://github.com/messense/nh3) and [Ammonia](https://github.com/rust-ammonia/ammonia) | Clean HTML | MIT |
| [markdown-it-py](https://github.com/executablebooks/markdown-it-py) | Reads Markdown that you insert | MIT |
| [html-to-markdown](https://github.com/xberg-io/html-to-markdown) | Writes the Markdown versions | MIT |
| [django-reversion](https://github.com/etianen/django-reversion) | Keeps the versions of posts and pages | BSD-3-Clause |
| [Mulish](https://github.com/googlefonts/mulish) | The font of the default theme | OFL-1.1 |

## Made for Chapisho and its siblings

These parts are useful outside of Chapisho too, so they are packages of their own.

| Project | What it does |
| --- | --- |
| [django-ithibati](https://django-ithibati.readthedocs.io/) | Accounts with passkeys and invitations |
| [django-pg-sse](https://django-pg-sse.readthedocs.io/) | Live updates through PostgreSQL |
| [django-static-bundle](https://github.com/oliverandrich/django-static-bundle) | Bundles and compresses the static files |
| [django-granian-asgi](https://github.com/oliverandrich/django-granian-asgi) | Runs Django on Granian |
| [django-tailwind-cli](https://django-tailwind-cli.rtfd.io/) | Tailwind CSS without Node.js |

## This site

[Zensical](https://zensical.org/) builds these pages, set in [IBM Plex](https://github.com/IBM/plex).

The complete list, with every version, is `uv.lock` in the repository.
If a project is missing here,
please [open an issue](https://github.com/oliverandrich/chapisho/issues).
