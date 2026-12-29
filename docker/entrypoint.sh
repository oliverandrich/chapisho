#!/bin/sh
# SPDX-License-Identifier: AGPL-3.0-or-later

set -eu

# One image runs two processes. The Dockerfile's CMD selects "web".
# Any other command runs as given, such as `python manage.py claim`.
case "${1:-web}" in
web)
    # Fails on errors only; Django's own deploy checks are warnings.
    python manage.py check --deploy --fail-level ERROR

    echo "Migrating database..."
    python manage.py migrate

    # For Caddy, before a page names them. Does nothing without PAGES_ROOT.
    python manage.py copy_static

    echo "Starting granian..."
    exec python manage.py runprodserver
    ;;
worker)
    # Runs the queued tasks and enqueues the periodic ones.
    exec python manage.py worker
    ;;
*)
    exec "$@"
    ;;
esac
