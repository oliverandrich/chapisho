# chapisho

Generated from [django-project-starter](https://github.com/oliverandrich/django-project-starter).
See AGENTS.md for the conventions and `mise run` tasks.

`uvx copier update --trust` pulls later changes of the starter into this project.
`--trust` lets Copier run `.mise/tasks/license --fix` afterwards; without it, Copier refuses.

## Backup

An installation with `docker/compose.yaml` consists of three parts. Back up all of them:

- the database, with all texts, accounts and passkeys
- the volume `/data`, with the images and the uploaded themes
- `docker/.env`, with `SECRET_KEY`; without this key, Mastodon needs a new connection

```bash
docker compose -f docker/compose.yaml exec -T db pg_dump -U chapisho -Fc chapisho > chapisho.dump
docker compose -f docker/compose.yaml exec -T web tar -C /data --exclude=./pages -cz . > chapisho-data.tar.gz
```

`/data/pages` holds finished pages, which the worker writes again.
The files contain secrets, so store them where nobody else can read them.

To restore them on a new server, put `docker/.env` in its place and use the same version of the image:

```bash
docker compose -f docker/compose.yaml up --detach --wait db
docker compose -f docker/compose.yaml exec -T db pg_restore -U chapisho -d chapisho --no-owner < chapisho.dump
docker compose -f docker/compose.yaml run --rm -T --no-deps --entrypoint tar web -C /data -xz < chapisho-data.tar.gz
docker compose -f docker/compose.yaml up --detach --wait
```

Passkeys belong to the host of `SITE_URL`. With another host, nobody can sign in with them.

## License

Copyright (C) 2026 Oliver Andrich and contributors

This project is licensed under the [GNU Affero General Public License v3.0 or later](LICENSE).
