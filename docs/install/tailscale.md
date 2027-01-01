---
description: Serving the studio on a tailnet only, while everybody can read the blogs.
---

# Studio on Tailscale

With this setup, only devices in your [Tailscale](https://tailscale.com) network reach the studio.
Everybody can still read your blogs, which [caddy-docker-proxy](https://github.com/lucaslorentz/caddy-docker-proxy) serves as in the [recommended installation](recommended.md).
This page covers the whole installation.

It is the setup for people who know Tailscale already.
Everybody in your team needs access to your tailnet, also to accept an invitation.

!!! tip "Why we like this setup"

    Most blog systems have their sign-in page and their administration on the same public address as the blog.
    Everybody can reach them, so bots try passwords there day and night.
    A security hole in the administration is then open to the whole internet.

    With Chapisho you sign in with a passkey, so there is no password to guess.
    This setup goes one step further: The studio is not on the public internet at all.
    Your readers do not notice any difference.

## What you need

- A server with Docker and the Compose plugin, with the ports 80 and 443 open and free
- A domain for each blog, which points to the server, such as `blog.example.org`
- A tailnet in which you may change the DNS settings and create auth keys
- Tailscale on every device that opens the studio

The studio gets the address `https://chapisho.<tailnet>.ts.net`.
The [DNS page](https://console.tailscale.com/admin/dns) of Tailscale shows the name of your tailnet.
Passkeys only work on this address.
If you switch an existing installation, everybody has to sign in with a recovery code and create a new passkey.

## 1. Prepare the tailnet

1. Turn on **MagicDNS** on the [DNS page](https://console.tailscale.com/admin/dns).
2. Select **Enable HTTPS** under **HTTPS Certificates** on the same page.
   The name of the studio then appears in a public list of certificates, but its address stays private.
3. Generate an auth key on the [Keys page](https://console.tailscale.com/admin/settings/keys).
   One that works once is enough.

## 2. Make a folder

Chapisho gets the folder `/opt/chapisho`:

```sh
sudo mkdir /opt/chapisho
sudo chown "$USER" /opt/chapisho
cd /opt/chapisho
curl -fsSLO \
  https://github.com/oliverandrich/chapisho/releases/latest/download/compose-complete.yaml
curl -fsSLO \
  https://github.com/oliverandrich/chapisho/releases/latest/download/compose-tailscale.yaml
```

The two files describe the containers, and you do not need to change them.
Run all commands of this guide in this folder, unless it says otherwise.

## 3. Write the settings

Your own settings and the secrets go into the file `.env` in the same folder.
Put the name of your tailnet into `SITE_URL`, and your auth key into `TS_AUTHKEY`:

=== "Bash, Zsh"

    ```sh
    umask 077
    cat > .env <<EOF
    COMPOSE_FILE=compose-complete.yaml:compose-tailscale.yaml
    SITE_URL=https://chapisho.example.ts.net
    TS_AUTHKEY=tskey-auth-…
    SECRET_KEY=$(openssl rand -hex 48)
    POSTGRES_PASSWORD=$(openssl rand -hex 32)
    TIME_ZONE=Europe/Berlin
    EOF
    ```

=== "fish"

    ```fish
    umask 077
    printf '%s\n' \
      COMPOSE_FILE=compose-complete.yaml:compose-tailscale.yaml \
      SITE_URL=https://chapisho.example.ts.net \
      TS_AUTHKEY=tskey-auth-… \
      SECRET_KEY=(openssl rand -hex 48) \
      POSTGRES_PASSWORD=(openssl rand -hex 32) \
      TIME_ZONE=Europe/Berlin \
      > .env
    ```

`COMPOSE_FILE` tells Docker Compose to read both files.
For another name than `chapisho`, set `TS_HOSTNAME` too.
[Settings](../operate/settings.md) lists all other variables.

--8<-- "docs/install/recommended.md:identity"

## 4. Start Chapisho

```sh
docker network create caddy
docker compose up --detach --wait
```

The second command downloads the images, creates the tables and waits until the application answers.
Four containers run:

| Container | What it does |
| --- | --- |
| `web` | Serves the studio, and updates the database when it starts |
| `worker` | Writes the pages of the blogs and runs the other background tasks |
| `db` | PostgreSQL 18 |
| `tailscale` | Joins your tailnet and passes the requests on to `web` |

Ask for the address of the studio:

```sh
docker compose exec tailscale tailscale serve status
```

If it ends in a number, such as `chapisho-1`, the name was taken.
Remove the old machine on the [Machines page](https://console.tailscale.com/admin/machines), then rename the new one.

After the first start:

- Delete the line `TS_AUTHKEY` from `.env`.
  The volume `tailscale-state` keeps the machine signed in.
- Select **Disable Key Expiry** in the menu of the machine on the Machines page.
  Otherwise the studio is gone after 180 days.

## 5. Start Caddy

--8<-- "docs/install/recommended.md:caddy"

## 6. Create the first account

--8<-- "docs/install/recommended.md:claim"

The command prints an invitation.
Open it on a device in your tailnet, choose a username or enter your email address, and create your passkey.
This account is a superadmin.

[Using Chapisho](../guide/index.md) continues with the first blog.
Give it a domain that points to the server, and everybody can read it there.
Caddy gets the certificate with the first visit.

## What is public

| Address | Who reaches it |
| --- | --- |
| The studio, with sign-in and invitations | Devices in your tailnet |
| The blogs, with search, feeds and webmentions | Everybody |
| The preview of a draft | Everybody with the signed link, for a week |

Caddy closes every connection that asks for the studio, whatever the spelling of its name.
Sharing on Mastodon works as usual, since Chapisho itself contacts the server.

## What to know

--8<-- "docs/install/recommended.md:know"
