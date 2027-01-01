---
description: Running Chapisho with a PostgreSQL server that you already have.
---

# Your own PostgreSQL

Each of the three installations brings its own PostgreSQL.
If you already run a server, Chapisho can use a database there instead.

This page describes what is different then.
Follow the guide of your choice for everything else: the [recommended installation](recommended.md), [Studio on Tailscale](tailscale.md) or [Your own proxy](own-proxy.md).

You need PostgreSQL 15 or later.

## 1. Create the database

Run this as an administrator of your PostgreSQL server, with a password of your own.
Use letters and digits only, since the password becomes part of an address:

```sql
CREATE ROLE chapisho LOGIN PASSWORD 'your-password';
CREATE DATABASE chapisho OWNER chapisho;
```

Chapisho creates its tables and the extension `pg_trgm` itself.
The extension is part of PostgreSQL, but some distributions have it in a package named `postgresql-contrib`.

## 2. Load another file

Where your guide loads the Compose files into `/opt/chapisho`, load this one too:

```sh
curl -fsSLO \
  https://github.com/oliverandrich/chapisho/releases/latest/download/compose-own-postgres.yaml
```

## 3. Change two lines of the settings

Write `.env` as your guide shows it, then change two lines there.

Add the file to the end of `COMPOSE_FILE`:

=== "Recommended installation"

    ```sh
    COMPOSE_FILE=compose-complete.yaml:compose-own-postgres.yaml
    ```

=== "Studio on Tailscale"

    ```sh
    COMPOSE_FILE=compose-complete.yaml:compose-tailscale.yaml:compose-own-postgres.yaml
    ```

=== "Your own proxy"

    ```sh
    COMPOSE_FILE=compose-complete.yaml:compose-own-proxy.yaml:compose-own-postgres.yaml
    ```

Replace the line `POSTGRES_PASSWORD` with the address of your database:

```sh
DATABASE_URL=postgres://chapisho:your-password@host.docker.internal:5432/chapisho
```

What to write for the host in `DATABASE_URL` depends on where PostgreSQL runs:

| PostgreSQL runs | Host |
| --- | --- |
| On the same server, outside of Docker | `host.docker.internal` |
| In another container on the same server | The name of that container, see [below](#postgresql-in-another-container) |
| On another server | Its name or address |

Then continue with your guide.
The container `db` from its list does not exist in this setup.

## PostgreSQL outside of Docker

PostgreSQL often accepts connections from its own server only, and a container counts as another one.
Two settings change that:

- `listen_addresses` in `postgresql.conf` has to include the address of Docker's network, usually `172.17.0.1`.
- `pg_hba.conf` needs a line for the containers:

    ```text
    host  chapisho  chapisho  172.16.0.0/12  scram-sha-256
    ```

Restart PostgreSQL afterwards, and keep port 5432 closed to the internet.

## PostgreSQL in another container

Chapisho has to join the Docker network of that container.
Save this as `compose-postgres-network.yaml` beside `compose-complete.yaml`, with the name of your network in place of `db`:

```yaml
services:
  web:
    networks: [postgres]
  worker:
    networks: [default, postgres]

networks:
  postgres:
    name: db
    external: true
```

Then add `:compose-postgres-network.yaml` to the end of `COMPOSE_FILE` in `.env`.

## Backup

The [nightly dump](../operate/backup.md#the-nightly-dump) also works with your own server, up to PostgreSQL 18.
With a newer one, the task **Back up the database** fails.
Pause it then, and include the database `chapisho` in the backup of your PostgreSQL server.

The commands under [Restore](../operate/backup.md#restore) are for the container `db`.
Use `pg_restore` of your own server instead.
