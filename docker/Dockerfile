# syntax=docker.io/docker/dockerfile:1
# SPDX-License-Identifier: AGPL-3.0-or-later

# Stage 1: General debian environment
FROM debian:stable-slim AS linux-base

# Assure UTF-8 encoding is used.
ENV LC_CTYPE=C.utf8
# Write output at once. Without a tty, Python buffers stdout until the process exits.
ENV PYTHONUNBUFFERED=1
# manage.py runprodserver runs granian, which binds to 127.0.0.1 unless told otherwise.
ENV GRANIAN_HOST=0.0.0.0
# Location of the virtual environment
ENV UV_PROJECT_ENVIRONMENT="/venv"
# Location of the python installation via uv
ENV UV_PYTHON_INSTALL_DIR="/python"
# Byte compile the python files on installation
ENV UV_COMPILE_BYTECODE=1
# Python version to use
ENV UV_PYTHON=python3.14
# Tweaking the PATH variable for easier use
ENV PATH="$UV_PROJECT_ENVIRONMENT/bin:$PATH"

# Update debian and install general required dependencies
RUN apt-get update \
    && apt-get upgrade -y \
    && apt-get install --no-install-recommends -y ca-certificates tzdata \
    && rm -rf /var/lib/apt/lists/*

# Stage 2: Python environment
FROM linux-base AS python-base

# Install debian dependencies
RUN apt-get update \
    && apt-get install --no-install-recommends -y build-essential gettext \
    && rm -rf /var/lib/apt/lists/*

# Install uv, pinned so a rebuild does not change the toolchain
COPY --from=ghcr.io/astral-sh/uv:0.12.22 /uv /usr/local/bin/uv

# Create virtual environment and install dependencies
COPY pyproject.toml ./
COPY uv.lock ./
RUN uv sync --all-extras --frozen --no-dev --no-install-project

# Stage 3: Building environment
FROM python-base AS builder-base

WORKDIR /app
COPY . /app

# Installs the project itself, editable from /app, so its metadata carries the version.
# The build context holds no .git, so the release workflow passes the tag's version.
ARG VERSION=0.0.0
RUN SETUPTOOLS_SCM_PRETEND_VERSION=$VERSION uv sync --all-extras --frozen --no-dev

# Build static files. The build has no runtime settings.
# A project's system checks on them would fail here.
# The entrypoint's `check --deploy` runs them at start.
RUN python manage.py tailwind build --skip-checks
RUN python manage.py collectstatic --no-input

# Compile translation files
RUN python manage.py compilemessages

# Stage 4: Webapp environment
FROM linux-base AS webapp

# For backups.py. Debian's pg_dump is older than the server of compose-complete.yaml and refuses it.
# The package from apt.postgresql.org would add Perl and 80 MB. libpq5 brings what both files need.
RUN apt-get update \
    && apt-get install --no-install-recommends -y libpq5 \
    && rm -rf /var/lib/apt/lists/*
COPY --from=postgres:18 /usr/lib/postgresql/18/bin/pg_dump /usr/local/bin/
COPY --from=postgres:18 /usr/lib/*-linux-gnu/libpq.so.5 /usr/local/lib/
RUN ldconfig

# Create a non-root user
RUN useradd -m appuser

# Copy python, virtual env and static assets
COPY --from=builder-base $UV_PYTHON_INSTALL_DIR $UV_PYTHON_INSTALL_DIR
COPY --from=builder-base $UV_PROJECT_ENVIRONMENT $UV_PROJECT_ENVIRONMENT
COPY --from=builder-base --exclude=uv.lock --exclude=pyproject.toml /app /app

# Uploads live outside the image, so a new release keeps them.
# Every container of the app mounts the same named volume here, such as -v app-data:/data.
# Without it, each container gets an anonymous volume of its own.
# A named volume takes the directory's owner on first use.
ENV MEDIA_ROOT=/data/media THEMES_ROOT=/data/themes BACKUPS_ROOT=/data/backups
# The app writes here alone. Its code, the packages and Python belong to root.
RUN mkdir -p /data/media /app/logs && chown -R appuser:appuser /data /app/logs
VOLUME /data

# Switch to the non-root user
USER appuser

# Start the application server. `docker run <image> worker` starts the task worker.
WORKDIR /app
EXPOSE 8000
ENTRYPOINT ["docker/entrypoint.sh"]
CMD ["web"]
