---
description: Backing up, restoring and updating Chapisho.
---

# Backup and updates

Run the commands of this page in the folder `/opt/chapisho`.

## What to back up

| Part | Holds |
| --- | --- |
| The database | All texts, accounts and passkeys |
| The volume `/data` | Images and uploaded themes |
| `.env` | The settings with `SECRET_KEY`. Without this key, Mastodon needs a new connection. |
| `compose-complete.yaml` and the files that you loaded with it | The version of Chapisho |

```sh
docker compose exec -T db \
  pg_dump -U chapisho -Fc chapisho > chapisho.dump
docker compose exec -T web \
  tar -C /data --exclude=./pages -cz . > chapisho-data.tar.gz
```

`/data/pages` holds finished pages, which the worker writes again.

With [your own PostgreSQL](../install/own-postgres.md), back up the database there.

The files contain secrets, so keep them where nobody else can read them, and not on the same server.

## Restore

On a new server, put `.env`, the Compose files and the backup into `/opt/chapisho`.
Then run there:

```sh
docker network create caddy
docker compose up --detach --wait db
docker compose exec -T db \
  pg_restore -U chapisho -d chapisho --no-owner < chapisho.dump
docker compose run --rm -T --no-deps --entrypoint tar web \
  -C /data -xz < chapisho-data.tar.gz
docker compose up --detach --wait
```

Then [start Caddy](../install/recommended.md#4-start-caddy).

Keep the domain of the studio.
Passkeys only work there.
With another one, everybody has to sign in with a recovery code and create a new passkey.

## Update

Make a backup first, then load the Compose file of the new version and start it:

```sh
curl -fsSLO \
  https://github.com/oliverandrich/chapisho/releases/latest/download/compose-complete.yaml
docker compose pull
docker compose up --detach --wait
```

The file names the version of Chapisho.
If you loaded others with it, such as `compose-tailscale.yaml`, load those again too.

`web` updates the database when it starts.
The blogs do not answer for that moment, unless Caddy serves them from files, as in the [recommended installation](../install/recommended.md).
There is no way back to an older version without the backup.

## Is it running?

```sh
docker compose ps
```

`web` is `healthy` if the application, the database and the cache answer.
For a monitoring of your own, the studio and each blog answer at `/health` and, with the database and the cache, at `/health/ready`.

The logs are in `docker compose logs web worker`.
