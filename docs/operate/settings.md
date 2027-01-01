---
description: The environment variables of Chapisho.
---

# Settings

Chapisho reads its settings from environment variables.
With Docker Compose, they are in `.env`, one `NAME=value` per line.
After a change, run the `up` command of the [installation](../install/recommended.md#3-start-chapisho) again.

## Required

| Variable | What it is |
| --- | --- |
| `SITE_URL` | The address of the studio, such as `https://blog.example.org` |
| `SECRET_KEY` | A long random value. It signs sessions and encrypts the connection to Mastodon. |
| `POSTGRES_PASSWORD` | The password of the database, of letters and digits. The Compose file builds `DATABASE_URL` from it, so [your own PostgreSQL](../install/own-postgres.md) does not need it. |

To change `SECRET_KEY`, put the former value into `SECRET_KEY_FALLBACKS`.
Sessions and connections then go on working.

## Accounts and mail

| Variable | Default | What it does |
| --- | --- | --- |
| `ACCOUNT_IDENTITY` | `username` | `email` names accounts by address. Choose before the first account. |
| `EMAIL_URL` | | The mail server, such as `submission://user:password@mail.example.org:587` |
| `DEFAULT_FROM_EMAIL` | | The sender of invitations |

Chapisho sends mail only if accounts are named by address, see [Mail](mail.md).

## Language and time

| Variable | Default | What it does |
| --- | --- | --- |
| `TIME_ZONE` | `UTC` | The time zone of the background tasks. Each blog has its own in its settings. |
| `LANGUAGE_CODE` | `en` | The language of the studio when the browser asks for one that Chapisho lacks |

The studio speaks English and German.

## Security

| Variable | Default | What it does |
| --- | --- | --- |
| `SECURE_HSTS_SECONDS` | `0` | How long browsers insist on HTTPS. They keep it for the whole time, so start small. |
| `TRUSTED_PROXIES` | Private networks | The proxies that may name the address of a reader |

## Database, cache and files

| Variable | Default | What it does |
| --- | --- | --- |
| `DATABASE_URL` | Set by Compose | [Your own PostgreSQL](../install/own-postgres.md) |
| `DATABASE_POOL_MAX_SIZE` | `10` | Connections of each process |
| `DATABASE_POOL` | `true` | `false` turns the pool off, for PgBouncer |
| `CACHE_URL` | The database | Another cache |
| `PAGE_CACHE_SECONDS` | `60` | How long a finished page is kept. `0` turns it off. |
| `PAGES_ROOT` | | Where to write the pages as files for Caddy. `compose-complete.yaml` sets it. |
| `MEDIA_ROOT`, `THEMES_ROOT` | In `/data` | Images and uploaded themes |
| `BACKUPS_ROOT` | `/data/backups` | The [nightly dumps](backup.md#the-nightly-dump) of the database. Empty turns them off. |

A PostgreSQL server of your own has to allow the extension `pg_trgm`.
Chapisho creates it if its user has the right `CREATE` on the database.

## Processes and logs

| Variable | Default | What it does |
| --- | --- | --- |
| `GRANIAN_WORKERS` | `1` | Processes that serve pages |
| `TASKS_STALE_AFTER_MINUTES` | `60` | When a task that does not end counts as failed |
| `LOG_LEVEL` | `INFO` | `WARNING` logs less, `DEBUG` more |
| `LOG_FORMAT` | `json` | `console` is easier to read |

One process is enough for most blogs, since Caddy serves the finished pages from files.
Try `2` if the studio is slow while many people work in it.
Each process needs memory of its own and up to 16 connections to the database.

The server is [Granian](https://github.com/emmett-framework/granian), and its other `GRANIAN_*` variables work too.
Leave `GRANIAN_HOST` and `GRANIAN_PORT` as they are, because the Compose files rely on them.

### The access log

Caddy writes one line of JSON for each request to a blog.
Chapisho alone could not do that, since Caddy serves most pages without it.

| Installation | File |
| --- | --- |
| [Recommended](../install/recommended.md) | `/var/log/chapisho/access.log` in the container of Caddy, on the volume `chapisho_access-log` |
| [Your own Caddy](../install/own-proxy.md) | `/var/log/caddy/chapisho.log` |

Show it with this command in the folder of Caddy:

```sh
docker compose exec caddy tail -f /var/log/chapisho/access.log
```

Requests for the studio, previews, images and styles are not in it.
Caddy deletes former files after seven days.
In its container, it starts a new one each midnight (UTC).
Your own Caddy starts a new one after 1 MB instead, which is about 2,000 requests, so the log of a small blog stays longer.
From Caddy 2.11 on, you can add the line `roll_at 00:00` below `roll_size` in `chapisho.caddy` for a new file each day.
Older versions may not start with it.
[Privacy](../reference/privacy.md#what-the-server-stores-about-readers) says what a line holds about a reader.
