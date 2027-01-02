---
description: Running Chapisho behind a Caddy with a Caddyfile, or behind another proxy.
---

# Your own proxy

Use this page if a Caddy with its own Caddyfile or another proxy already runs on your server.
It covers the whole installation.
On a new server, the [recommended installation](recommended.md) is less work.

## What you need

- A server with Docker and the Compose plugin
- Your proxy on the same server, outside of Docker
- A domain that points to the server, for the studio, such as `blog.example.org`

--8<-- "docs/install/recommended.md:domain"

## 1. Make two folders

Chapisho gets the folder `/opt/chapisho`:

```sh
sudo mkdir /opt/chapisho
sudo chown "$USER" /opt/chapisho
cd /opt/chapisho
curl -fsSLO \
  https://github.com/oliverandrich/chapisho/releases/latest/download/compose-complete.yaml
curl -fsSLO \
  https://github.com/oliverandrich/chapisho/releases/latest/download/compose-own-proxy.yaml
```

The two files describe the containers.
Run all commands of this guide in this folder.

The files of your blogs get a folder of their own, `/srv/chapisho`:

```sh
sudo mkdir -m 755 /srv/chapisho
```

Chapisho writes into this folder, and Caddy reads the files there:

| Folder | Holds |
| --- | --- |
| `/srv/chapisho/pages` | The finished pages of the blogs |
| `/srv/chapisho/media` | The uploaded images |
| `/srv/chapisho/themes` | The uploaded themes |
| `/srv/chapisho/backups` | The nightly dumps of the database |

The database itself is not among them, it stays in a volume of Docker.

!!! tip "You can choose another folder"

    The files can also lie elsewhere, such as in `/mnt/data/chapisho` on a larger disk.
    Make that folder instead of `/srv/chapisho`, and name it in the steps 2 and 4.
    Decide this before the first start, since Docker does not move files that are already there.

## 2. Write the settings

Your own settings and the secrets go into the file `.env` in `/opt/chapisho`.
Put your domain into the line `SITE_URL`:

=== "Bash, Zsh"

    ```sh
    umask 077
    cat > .env <<EOF
    COMPOSE_FILE=compose-complete.yaml:compose-own-proxy.yaml
    SITE_URL=https://blog.example.org
    CHAPISHO_FOLDER=/srv/chapisho
    SECRET_KEY=$(openssl rand -hex 48)
    POSTGRES_PASSWORD=$(openssl rand -hex 32)
    TIME_ZONE=Europe/Berlin
    EOF
    ```

=== "fish"

    ```fish
    umask 077
    printf '%s\n' \
      COMPOSE_FILE=compose-complete.yaml:compose-own-proxy.yaml \
      SITE_URL=https://blog.example.org \
      CHAPISHO_FOLDER=/srv/chapisho \
      SECRET_KEY=(openssl rand -hex 48) \
      POSTGRES_PASSWORD=(openssl rand -hex 32) \
      TIME_ZONE=Europe/Berlin \
      > .env
    ```

`CHAPISHO_FOLDER` is the folder for the files from step 1.
`COMPOSE_FILE` tells Docker Compose to read both Compose files.
[Settings](../operate/settings.md) lists all other variables.

--8<-- "docs/install/recommended.md:identity"

## 3. Start Chapisho

```sh
docker compose up --detach --wait
```

The command downloads the images, creates the tables and waits until the application answers.
Three containers run:

--8<-- "docs/install/recommended.md:containers"

Chapisho now answers on the server at port 8000:

```sh
curl http://127.0.0.1:8000/health/ready
```

## 4. Connect your proxy

Follow the part for Caddy or the one for another proxy.

### Caddy

Caddy serves the pages of your blogs from files, so they stay online while Chapisho restarts.
This needs a Caddy on the server itself, such as from the packages of your distribution.

Load the rules for Chapisho into the folder of your Caddyfile:

```sh
sudo curl -fsSLo /etc/caddy/chapisho.caddy \
  https://github.com/oliverandrich/chapisho/releases/latest/download/Caddyfile
```

Then import them in your Caddyfile:

```caddyfile
{
    on_demand_tls {
        ask http://127.0.0.1:8000/tls/ask
    }
}

import chapisho.caddy
```

If your Caddyfile already starts with a block without a name, add `on_demand_tls` to that one.
Then load it:

```sh
sudo systemctl reload caddy
```

The imported file takes every domain that no other block names, so other sites in the same Caddy keep their own blocks.
It also writes an [access log](../operate/settings.md#the-access-log) to `/var/log/caddy/chapisho.log`.
Caddy asks Chapisho whether it knows a domain, and only then requests a certificate.

!!! tip "If you chose another folder"

    Caddy looks in `/srv/chapisho` unless you tell it otherwise.
    Open the settings of its service with `sudo systemctl edit caddy` and add these lines:

    ```ini
    [Service]
    Environment=CHAPISHO_FOLDER=/mnt/data/chapisho
    ```

    Then run `sudo systemctl restart caddy`.

### Another proxy

!!! warning "Fast, but not as fast as with Caddy"

    Without Caddy, Chapisho answers every request itself, from a cache of finished pages.
    On our test computer, that was about 27,000 pages per minute.
    Caddy served about 700,000 per minute from files on [the same computer](../reference/speed.md).

    27,000 pages per minute are still more than most blogs will ever need.
    The bigger difference is a restart: The blogs do not answer until Chapisho is back.

Let your proxy pass the requests on to `127.0.0.1:8000`.
It has to:

- get a certificate for the studio and for the domain of each blog
- pass on the header `Host` unchanged
- set `X-Forwarded-Proto` to `https`, or Chapisho redirects forever
- set `X-Forwarded-For` to the address of the reader
- accept requests of up to 30 MB, for images
- pass on responses without a buffer, for the live updates of the studio

Chapisho trusts what the proxy says in these headers.
Keep port 8000 closed to everybody else, as the Compose file does.

## 5. Create the first account

```sh
docker compose exec web chapisho claim
```

--8<-- "docs/install/recommended.md:invitation"

## Updates

[Backup and updates](../operate/backup.md#update) explains how to update Chapisho.
With Caddy, load `chapisho.caddy` again too, then reload Caddy.
