#!/bin/sh
# SPDX-License-Identifier: AGPL-3.0-or-later
# Starts docker/compose-complete.yaml with the image chapisho:latest and checks every process.
# CI runs it after building the image. It uses throwaway settings in a temporary env file and
# a project name of its own, so it leaves docker/.env and a running deployment alone.
set -eu

cd "$(dirname "$0")"
APP_ENV_FILE="$(mktemp)"
export APP_ENV_FILE
# Caddy is not part of the test, but the Compose file needs its network.
export CADDY_NETWORK=chapisho-smoke-caddy
compose="docker compose -f compose-complete.yaml -f compose-build.yaml --project-name chapisho-smoke --env-file $APP_ENV_FILE"

finish() {
    status=$?
    if [ "$status" -ne 0 ]; then
        $compose logs
    fi
    $compose down --volumes >/dev/null 2>&1
    docker network rm "$CADDY_NETWORK" >/dev/null 2>&1 || true
    rm -f "$APP_ENV_FILE"
    exit "$status"
}
trap finish EXIT

{
    echo "SECRET_KEY=$(openssl rand -hex 32)"
    echo "POSTGRES_PASSWORD=$(openssl rand -hex 16)"
    echo "SITE_URL=https://app.example.org"
} >"$APP_ENV_FILE"

docker network create "$CADDY_NETWORK" >/dev/null
$compose up --no-build --detach --wait

curl --fail --silent --show-error http://127.0.0.1:8000/health/ready
echo
# The proxy sends X-Forwarded-Proto; without it, the app redirects to HTTPS.
curl --fail --silent --show-error --output /dev/null \
    --header "Host: app.example.org" --header "X-Forwarded-Proto: https" \
    http://127.0.0.1:8000/studio/login/
# The guides create the first account with this command.
$compose exec -T web chapisho claim | grep --quiet https://app.example.org/
# The nightly dump must fit the server, and pg_restore must be able to read it.
$compose exec -T worker python manage.py shell --no-imports --command \
    "from chapisho.backups import write_backup; write_backup.call()"
$compose exec -T db createdb --username chapisho restored
$compose exec -T web sh -c 'cat /data/backups/chapisho-*.dump' |
    $compose exec -T db pg_restore --username chapisho --dbname restored --no-owner --exit-on-error
count="SELECT count(*) FROM django_migrations"
for database in chapisho restored; do
    $compose exec -T db psql --username chapisho --dbname "$database" --tuples-only --command "$count"
done | sort --unique | awk 'NF { lines++ } END { exit lines != 1 || $1 == 0 }' || {
    echo "the restored dump differs from the database" >&2
    exit 1
}
# A hole in the app must not let anybody change its code, the packages or Python.
# uv leaves an empty .lock behind that everybody may write.
writable="$($compose exec -T web \
    find /app /venv /python -writable ! -type l ! -path '/app/logs*' ! -name .lock)"
if [ -n "$writable" ]; then
    echo "the app may change its own files, such as:" >&2
    echo "$writable" | head -n 5 >&2
    exit 1
fi
# A process that exits at start shows as running between restarts. Wait, then count restarts.
sleep 10
state="$(docker inspect --format '{{.State.Running}} {{.RestartCount}}' "$($compose ps --quiet worker)")"
if [ "$state" != "true 0" ]; then
    echo "worker is not running steadily: running, restarts = $state" >&2
    exit 1
fi
echo "The compose example runs."
