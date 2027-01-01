---
description: Running Chapisho with Docker Compose behind caddy-docker-proxy, up to the first account.
---

# Recommended installation

This page explains how to run Chapisho with Docker Compose on a Linux server, behind [caddy-docker-proxy](https://github.com/lucaslorentz/caddy-docker-proxy).
That is a Caddy that reads its configuration from the labels of containers.
It manages the HTTPS certificates and serves the pages of your blogs from files, so they stay online while Chapisho restarts.

!!! tip "Already using Caddy? Have a look at caddy-docker-proxy"

    We recommend caddy-docker-proxy for every server that runs its projects in Docker, not only for Chapisho.
    Each project brings its own Caddy configuration, as labels in its Compose file.
    When you start a project, its site is online, and when you remove it, its configuration is gone too.
    You no longer edit a central Caddyfile.

    It is still the Caddy that you know, and it can read your present Caddyfile as well, so you can move one site at a time.

## What you need

- A server with Docker and the Compose plugin, with the ports 80 and 443 open and free
- A domain that points to it, for the studio, such as `blog.example.org`

<!-- --8<-- [start:domain] -->
The studio is where you write and manage your blogs.
You open it at `https://blog.example.org/studio/`.

You can use the same domain for your first blog.
Readers then find it at `https://blog.example.org/`.

Choose this domain carefully.
Passkeys only work on the domain of the studio.
If you change it later, everybody has to sign in with a recovery code and create a new passkey.
<!-- --8<-- [end:domain] -->

!!! tip "Already using Tailscale?"

    Then have a look at [Studio on Tailscale](tailscale.md) before you start.
    It is the same installation with one more file, and the studio is not on the public internet.
    The studio gets another address there, so it is easier to decide now than to switch later.

## 1. Make a folder

Chapisho gets the folder `/opt/chapisho`:

```sh
sudo mkdir /opt/chapisho
sudo chown "$USER" /opt/chapisho
cd /opt/chapisho
curl -fsSLO \
  https://github.com/oliverandrich/chapisho/releases/latest/download/compose-complete.yaml
```

`compose-complete.yaml` describes the containers of Chapisho, and you do not need to change it.
Run all commands of this guide in this folder, unless it says otherwise.

## 2. Write the settings

Your own settings and the secrets go into the file `.env` in the same folder.
Put your domain into the line `SITE_URL`:

=== "Bash, Zsh"

    ```sh
    umask 077
    cat > .env <<EOF
    COMPOSE_FILE=compose-complete.yaml
    SITE_URL=https://blog.example.org
    SECRET_KEY=$(openssl rand -hex 48)
    POSTGRES_PASSWORD=$(openssl rand -hex 32)
    TIME_ZONE=Europe/Berlin
    EOF
    ```

=== "fish"

    ```fish
    umask 077
    printf '%s\n' \
      COMPOSE_FILE=compose-complete.yaml \
      SITE_URL=https://blog.example.org \
      SECRET_KEY=(openssl rand -hex 48) \
      POSTGRES_PASSWORD=(openssl rand -hex 32) \
      TIME_ZONE=Europe/Berlin \
      > .env
    ```

`COMPOSE_FILE` tells Docker Compose which file to read.
[Settings](../operate/settings.md) lists all other variables.

<!-- --8<-- [start:identity] -->
!!! warning "Decide now: names or email addresses"

    Accounts have a username, and Chapisho sends no mail.
    If you prefer email addresses, set up [mail](../operate/mail.md) now.
    You cannot change this once the first account exists.
<!-- --8<-- [end:identity] -->

## 3. Start Chapisho

```sh
docker network create caddy
docker compose up --detach --wait
```

The second command downloads the images, creates the tables and waits until the application answers.
Three containers run:

<!-- --8<-- [start:containers] -->
| Container | What it does |
| --- | --- |
| `web` | Serves the studio, and updates the database when it starts |
| `worker` | Writes the pages of the blogs and runs the other background tasks |
| `db` | PostgreSQL 18 |
<!-- --8<-- [end:containers] -->

## 4. Start Caddy

<!-- --8<-- [start:caddy] -->
Caddy serves all projects on the server, so it gets a folder of its own:

```sh
sudo mkdir /opt/caddy
sudo chown "$USER" /opt/caddy
cd /opt/caddy
```

Save this there as `compose.yaml`:

```yaml
services:
  caddy:
    image: lucaslorentz/caddy-docker-proxy:2.13
    restart: unless-stopped
    ports: ["80:80", "443:443", "443:443/udp"]
    environment:
      CADDY_INGRESS_NETWORKS: caddy
      # Keeps the blogs online while Chapisho is stopped.
      CADDY_DOCKER_SCAN_STOPPED_CONTAINERS: "true"
    networks: [caddy]
    volumes:
      - /var/run/docker.sock:/var/run/docker.sock:ro
      - caddy-data:/data
      # The pages, images and themes of the blogs.
      - chapisho_app-data:/chapisho:ro
      # The access log.
      - chapisho_access-log:/var/log/chapisho

networks:
  caddy:
    external: true

volumes:
  caddy-data:
  chapisho_app-data:
    external: true
  chapisho_access-log:
    external: true
```

Then start it:

```sh
docker compose up --detach
```

If you already run caddy-docker-proxy, add the variable `CADDY_DOCKER_SCAN_STOPPED_CONTAINERS` and the volumes `chapisho_app-data` and `chapisho_access-log` to it.
It has to be version 2.13 or newer.
<!-- --8<-- [end:caddy] -->

Open your domain.
The first visit takes a moment, while Caddy gets the certificate.

## 5. Create the first account

<!-- --8<-- [start:claim] -->
Go back to the folder of Chapisho:

```sh
cd /opt/chapisho
docker compose exec web chapisho claim
```
<!-- --8<-- [end:claim] -->

<!-- --8<-- [start:invitation] -->
The command prints an invitation.
Open it, choose a username or enter your email address, and create your passkey.
This account is a superadmin.

[Using Chapisho](../guide/index.md) continues with the first blog.
<!-- --8<-- [end:invitation] -->

## Another blog

Point its domain to the server, then create it with **New site** in the studio.
Caddy gets the certificate with the first visit.

## What to know

<!-- --8<-- [start:know] -->
- The worker writes the pages within a minute after a change.
  A post that you withdraw disappears immediately.
- The search, passwords and the studio need Chapisho.
  A request for them waits up to 30 seconds while it restarts.
- A new blog needs no change in Caddy, which gets the certificate by itself.
  It asks Chapisho first, so nobody can make it request certificates for other domains.
- Other projects behind the same Caddy keep their own domains and certificates.
  Only a second project that accepts any domain, as Chapisho does, needs additional configuration.
- If Caddy itself starts while Chapisho is stopped, new connections wait for Chapisho.
<!-- --8<-- [end:know] -->
