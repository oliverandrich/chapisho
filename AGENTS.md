# AGENTS.md

Conventions for this Django project. They apply to people and coding agents alike.

Chapisho is a blog engine. One installation serves the studio, where people write, and any number of blogs.
`docs/` explains it to users and operators, and `docs/themes` to authors of themes.

This file holds what no single place in the code can tell.
What a module does belongs into its docstring, and a warning about one place into a comment there.

## Layout

The project uses the [single folder layout](https://noumenal.es/notes/django/single-folder-layout/).
The package `chapisho` is itself the one Django app. Models, views, templates and commands live there next to `settings.py`.
`chapisho.User`, a subclass of `AbstractUser`, is `AUTH_USER_MODEL`; account fields go there.

- `chapisho/`: settings, URLs, views, models, templates, themes, locale, management commands
- `tests/`: the test suite
- `assets/`: static source files; `assets/css/tailwind.css` is generated
- `docker/`: Dockerfile, entrypoint, Compose files and Caddyfile
- `docs/`, `site-theme/`: the product site
- `logs/`: log files of management commands, ignored by git

Do not create apps by default. File size alone does not justify one.

## Commands

Run everything through mise. It pins Python and uv.

```bash
mise run bootstrap       # first setup: .env, dependencies, database, CSS, git, pre-commit hook
mise run upgrade         # upgrade all dependencies
mise run runserver       # granian (ASGI), Tailwind and worker; Ctrl-C stops all
mise run migrate
mise run makemigrations
mise run shell           # Django shell with the models imported
mise run worker          # run queued tasks and enqueue scheduled ones
mise run manage <args>   # any other manage.py command
mise run lint            # pre-commit: ruff, ty, django-upgrade, djade, license markers
mise run license --fix   # add the SPDX marker to files that lack it
mise run check           # ruff and ty alone, on tracked and untracked files
mise run test            # test suite with coverage, without the browser tests
mise run test-browser    # browser tests in Chromium
mise run messages        # compile the translations, after a change to a .po file
mise run serve-docs      # the product site on localhost
mise run build-docs      # build it, failing on any warning
mise run screenshots     # take its pictures, after a change that they show
mise run update-htmx <version>   # also update-lexical, update-pele, update-simple-icons
```

Run ruff and ty through `uv run` or `mise run check`, never bare.
A bare `ruff` or `ty` resolves through `PATH` and can be another version than `uv.lock` pins.

The database is PostgreSQL. `DATABASE_URL` defaults to `postgres:///chapisho` over the local Unix socket.
Tests need a running server and the CREATEDB privilege.

## Done means checked

Write a failing test before a fix or a feature.
Test a change to a template, CSS or JavaScript in a browser test, since the test client sees no htmx.
Run `mise run lint`, `mise run test` and `mise run test-browser` before calling a change done.
CI runs all three on every pull request and builds the Docker image.

After a change to the editor, run `tests.test_browser_editor` with `BROWSER=firefox` and `BROWSER=webkit` too.

## How it works

**Hosts.** `middleware.py` selects by the host. The host of `SITE_URL` serves the studio below `/studio/`, with `urls.py`.
The domain of a site serves its blog, with `blog_urls.py`. Both may be the same host, so a blog must never get the rights of the studio.

**Entries.** `Post` and `Page` share the model `Entry`, which holds what readers see.
`entry.draft` holds what somebody works on, and only `publish()` brings it to the readers.
Only one window holds a draft, so a view that changes one checks `locks.is_held()` first.
A page of the blog never reads a draft. A list of the studio needs `with_drafts()`.
Lists and feeds use `public()`. `reachable()` also includes unlisted posts.

**Delivery.** `page_cache.py` keeps finished pages, and the worker writes them as files, which Caddy serves without Django.
A page of a blog therefore must not depend on the query, a cookie or the language of the browser.
Signals drop outdated pages. `update()` and `bulk_update()` send none, so call `renew_entries()` or `renew_pages()` after them.
Change mentions inside `dropping_pages()` or `dropping_entries()`.
Never change a text, its images or a field that the search reads with `update()`, since `Entry.save()` also stores their use and the search index.

**Themes.** A theme may come from anybody. It gets plain values from `theme_data.py`, never a model.
Only superadmins may upload one with JavaScript or a plugin for Tailwind, since a script can act in a studio on the same host.
The page of a post shows nothing about other posts, since their changes do not renew it. The box of a series is the exception.

**Strangers.** Requests to addresses from strangers go through `outbound.request()`.
HTML of other sites is never stored. HTML that editors write never appears in a page of the studio, and its scripts run in a frame without an origin.

**Accounts.** People sign in with passkeys alone, through django-ithibati. Its templates are overridden in `templates/ithibati/`.
A username is a login, so a blog never shows it.

## When you add something

| New | Also needs |
| --- | --- |
| Page of the studio | `@site_view(Right.X)`, and an entry in `navigation()` in `templatetags/studio.py` |
| Field of an entry that people edit | `COPIED` in `models.py`, `STATE` or `POST_STATE` in `versions.py`, `comparison.py` |
| Field that readers never see | `UNSEEN` in `page_cache.py` |
| Model that a blog shows | The signals in `apps.py` |
| List or feed of a blog | `list_paths()` in `page_files.py`, the rules in `docker/compose-complete.yaml` and `docker/Caddyfile` |
| Kind of block | A node in `editor/blocks.mjs`, a method in `content.py`, `image_ids()` if it has images |
| Value for themes | `sample_pages()` in `theme_uploads.py`, and `docs/themes` |
| Background task | `TASK_TITLES` in `administration.py`. It must be short and safe to repeat, since nothing retries it |
| Management command | `@command()` from `management/base.py` |
| Setting | An environment variable with a development default, and `docs/operate/settings.md` |
| Source file | The license line, which `mise run license --fix` adds |

## Interface

- The server renders the pages, and htmx adds interactivity. There is no SPA framework, and development needs no build step for JavaScript.
- Scripts and styles load only from the own origin. Inline scripts, `style` attributes and `hx-on` are blocked.
- htmx 4 passes attributes to descendants only with the suffix `:inherited`.
- A link from the studio to a blog needs `target="_blank"` or `hx-boost="false"`, or htmx puts the blog into the page.
- A switch or a select saves itself, with `hx-trigger="change, submit"` and `hx-sync`. A form has a button if somebody types in it.
- A button that deletes asks first and names the effect, unless one step in the same place brings the thing back.
- Templates use the colours `accent`, `accent-strong` and `on-accent`, and the utilities of `styles/app.css` such as `page-title`, `list-box` and `popup-panel`.
- Every text goes through gettext and has a German translation.

## Decisions

- PostgreSQL is the only database, also for the cache, the tasks and the search.
- A blog loads nothing from other servers before a reader clicks, unless the site lets frames load immediately. There is no tracking.
- Only Mastodon itself counts for replies and limits, no other software of the Fediverse.
- The default theme is a design of its own, since the license of Tailwind Plus forbids themes made from its templates.
