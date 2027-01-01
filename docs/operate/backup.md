---
description: Backing up, restoring and updating Chapisho.
---

# Backup and updates

Chapisho writes a copy of the database every night.
Your part is to copy it to another computer, together with the images and the settings.

## The nightly dump

At 02:30, Chapisho saves the whole database in one file, a dump.
The file goes to `/data/backups`, beside the images, and the last seven stay.

**Global administration > Regular tasks** shows when **Back up the database** ran last.
There you can also run it now or change its times.
If it fails, the sidebar counts it under **Failures**.

!!! warning

    The dump is on the same server as the database.
    If the server is lost, both are gone, so copy it to another computer.

## What to copy

| Part | Holds |
| --- | --- |
| The volume `/data` | The dumps, images and uploaded themes |
| The folder `/opt/chapisho` | `.env` with `SECRET_KEY`, and the Compose files. Without this key, Mastodon needs a new connection. |

Run these two commands on the other computer, with macOS or Linux.
Replace `you@server` by your login on the server:

```sh
ssh you@server 'cd /opt/chapisho && docker compose exec -T web \
  tar -C /data --exclude=./pages -cz .' > chapisho-data.tar.gz
ssh you@server 'tar -C /opt/chapisho -cz .' > chapisho-settings.tar.gz
```

The first command runs `tar` in the container, since only root can read the volume on the server itself.
It leaves out `/data/pages`, the finished pages, which Chapisho writes again.

`.env` holds passwords, so keep the copies where only you can read them.

### With many images

The commands above copy every image each time.
A program such as [restic](https://restic.net) copies only what is new.
It runs on the server, as root, and needs the folders to back up:

| Folder | Holds |
| --- | --- |
| `/opt/chapisho` | `.env` and the Compose files |
| `/var/lib/docker/volumes/chapisho_app-data/_data` | The volume `/data`. With [your own proxy](../install/own-proxy.md), it is `/srv/chapisho` instead. |

Leave out the folder `pages` in the second one.

## Restore

On a new server, unpack `chapisho-settings.tar.gz` into `/opt/chapisho` and put `chapisho-data.tar.gz` beside it.
Then run in this folder:

```sh
docker network create caddy
docker compose run --rm -T --no-deps --entrypoint tar web \
  -C /data -xz < chapisho-data.tar.gz
docker compose up --detach --wait db
docker compose run --rm -T --no-deps --entrypoint sh web \
  -c 'cat "$(ls /data/backups/*.dump | tail -n 1)"' |
  docker compose exec -T db \
  pg_restore -U chapisho -d chapisho --no-owner
docker compose up --detach --wait
```

Then [start Caddy](../install/recommended.md#4-start-caddy).

This restores the newest dump.
What somebody wrote after it is missing.
The dump holds no sessions, so everybody has to sign in again.
About an hour later, **Failures** may list **Back up the database** as interrupted.
The task was still running when it wrote the dump, so you can delete this entry.

To move to another server, run **Back up the database** first and copy the files then.

Keep the domain of the studio.
Passkeys only work there.
With another one, everybody has to sign in with a recovery code and create a new passkey.

## Update

Run **Back up the database** first, under **Global administration > Regular tasks**.
Then load the Compose file of the new version and start it, in the folder `/opt/chapisho`:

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
There is no way back to an older version without the dump.

## Is it running?

```sh
docker compose ps
```

`web` is `healthy` if the application, the database and the cache answer.
For a monitoring of your own, the studio and each blog answer at `/health` and, with the database and the cache, at `/health/ready`.

The logs are in `docker compose logs web worker`.
