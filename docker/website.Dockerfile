# syntax=docker/dockerfile:1
# SPDX-License-Identifier: AGPL-3.0-or-later
# The website chapisho.org, not the blog engine. The folder `site` is the build context:
# mise run build-docs && docker build --file docker/website.Dockerfile site
FROM caddy:2.11-alpine

LABEL org.opencontainers.image.title="chapisho.org"
LABEL org.opencontainers.image.description="The website chapisho.org, not the blog engine"

COPY <<EOF /etc/caddy/Caddyfile
{
	admin off
	persist_config off
}

# A proxy in front of it has the certificate.
:80 {
	root * /srv
	encode zstd gzip
	# Files keep their names after a change, so browsers have to ask each time.
	header Cache-Control no-cache
	file_server

	handle_errors {
		rewrite * /404.html
		file_server
	}
}
EOF

COPY . /srv
