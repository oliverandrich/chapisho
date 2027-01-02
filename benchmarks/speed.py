# SPDX-License-Identifier: AGPL-3.0-or-later
"""Compares how fast Chapisho, WordPress and Ghost serve the same page, for docs/reference/speed.md.

Run with `python benchmarks/speed.py`, or with the name of one system behind it.
It needs Docker with Compose and 12 CPU threads. DOCKER_CONTEXT selects another computer.
At the end it removes its containers and volumes. The images stay.

Each system serves one short post in its default theme, behind the same Caddy with HTTPS.
Only one of them runs at a time, on four threads. The load comes from four others.
"""

import json
import re
import secrets
import statistics
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve().parent
IMAGE = "chapisho-speed:latest"
PASSWORD = secrets.token_hex(24)
WORDS = "Welcome to the first post of this blog."
RUNS = 3

# As a browser sends them. WP Super Cache ignores requests that do not accept HTML.
HEADERS = (
    "Accept-Encoding: gzip, deflate, br, zstd",
    "Accept: text/html",
    "User-Agent: Mozilla/5.0",
)

WORDPRESS = f"""
wp core install --url=https://$HOST --title=Benchmark --admin_user=ada --skip-email \
    --admin_password={PASSWORD} --admin_email=ada@example.com
wp rewrite structure '/%postname%/'
wp post delete 1 --force
wp post create --post_title='Hello World' --post_status=publish \
    --post_content='<!-- wp:paragraph --><p>{WORDS}</p><!-- /wp:paragraph -->'
wp core version
"""

# The plugin writes the second setting when somebody opens its page in the admin area. Without it,
# no cached page is ever served.
PLUGIN = r"""
wp plugin install wp-super-cache --activate
wp eval 'wp_cache_enable(); wp_super_cache_enable();'
sed -i 's/^.wp_cache_mod_rewrite = 0;/&\n$wp_cache_slash_check = 1;/' wp-content/wp-cache-config.php
wp plugin get wp-super-cache --field=version
"""

# Apache sends the files of the cache without PHP. The rules of the plugin look for HTTPS at Apache,
# but Caddy ends it, so they would never match.
EXPERT = r"""
sed -i -e 's/wp_cache_mod_rewrite = 0/wp_cache_mod_rewrite = 1/' \
    -e 's/cache_compression = 0/cache_compression = 1/' wp-content/wp-cache-config.php
rm -rf wp-content/cache/supercache/$HOST
wp eval 'require_once ABSPATH . "wp-admin/includes/misc.php";
    require_once ABSPATH . "wp-admin/includes/file.php"; wpsc_update_htaccess();'
sed -i -e 's/%{HTTPS} on/%{HTTP:X-Forwarded-Proto} =https/' \
    -e 's/%{HTTPS} !on/%{HTTP:X-Forwarded-Proto} !=https/' .htaccess
printf '<FilesMatch "\\.html\\.gz$">\nForceType text/html\n</FilesMatch>\nAddEncoding gzip .gz\n' \
    > wp-content/cache/.htaccess
"""


def proxied(host: str, upstream: str) -> str:
    return f"""{host} {{
    tls internal
    encode zstd gzip
    log {{
        output file /var/log/caddy/{host}.log
    }}
    reverse_proxy {upstream}
}}
"""


def caddyfile() -> str:
    """The rules that an installation of Chapisho uses, and a plain proxy for the others."""

    rules = (ROOT / "docker" / "Caddyfile").read_text()
    rules = rules[rules.index("https:// {") :].replace("https:// {", "chapisho.test {", 1)
    rules = rules.replace("127.0.0.1:8000", "chapisho:8000")
    rules, found = re.subn(r"tls \{\s+on_demand\s+\}", "tls internal", rules)
    assert found == 1

    return (
        rules
        + proxied("wordpress.test", "wordpress:80")
        + proxied("ghost.test", "ghost:2368")
        # The same Chapisho without the files of Caddy.
        + proxied("direct.test", "chapisho:8000 {\n header_up Host chapisho.test\n}")
    )


def services() -> dict[str, Any]:
    def limited(**details: Any) -> dict[str, Any]:
        return {"cpuset": "0-3", "mem_limit": "4g", **details}

    def database(name: str) -> dict[str, Any]:
        return limited(
            image="mysql:8.4", environment={"MYSQL_ROOT_PASSWORD": PASSWORD, "MYSQL_DATABASE": name}
        )

    chapisho = limited(
        image=IMAGE,
        volumes=["chapisho:/data"],
        environment={
            "SECRET_KEY": PASSWORD,
            "SITE_URL": "https://studio.test",
            "DATABASE_URL": f"postgres://postgres:{PASSWORD}@postgres:5432/postgres",
            "PAGES_ROOT": "/data/pages",
        },
    )
    wordpress = {
        "volumes": ["wordpress:/var/www/html"],
        "environment": {
            "HOST": "wordpress.test",
            "WORDPRESS_DB_HOST": "wordpress-db",
            "WORDPRESS_DB_USER": "root",
            "WORDPRESS_DB_PASSWORD": PASSWORD,
            "WORDPRESS_DB_NAME": "wordpress",
        },
    }
    ghost = {
        "url": "https://ghost.test",
        "database__client": "mysql",
        "database__connection__host": "ghost-db",
        "database__connection__user": "root",
        "database__connection__password": PASSWORD,
        "database__connection__database": "ghost",
        # Nobody receives the code that it would send by email.
        "security__staffDeviceVerification": "false",
    }
    hosts = ["chapisho.test", "direct.test", "wordpress.test", "ghost.test"]
    return {
        "caddy": limited(
            image="caddy:2.11-alpine",
            configs=[{"source": "caddy", "target": "/etc/caddy/Caddyfile"}],
            volumes=["chapisho:/srv/chapisho:ro"],
            networks={"default": {"aliases": hosts}},
        ),
        "postgres": limited(image="postgres:18", environment={"POSTGRES_PASSWORD": PASSWORD}),
        "chapisho": chapisho,
        "worker": {**chapisho, "command": "worker"},
        "wordpress-db": database("wordpress"),
        "wordpress": limited(image="wordpress:latest", **wordpress),
        # The user of the image with Apache.
        "wordpress-cli": {"image": "wordpress:cli", "user": "33:33", **wordpress},
        "ghost-db": database("ghost"),
        "ghost": limited(image="ghost:6", environment=ghost),
        "load": {"image": "ghcr.io/hatoo/oha:latest", "cpuset": "8-11"},
    }


class Stack:
    def __init__(self, folder: Path):
        self.file = folder / "compose.json"
        content = {
            "name": "chapisho-speed",
            "services": services(),
            "volumes": {"chapisho": {}, "wordpress": {}},
            # Compose reads a dollar sign as the start of a variable.
            "configs": {"caddy": {"content": caddyfile().replace("$", "$$")}},
        }
        self.file.write_text(json.dumps(content))

    def compose(self, *words: str, given: str | None = None) -> str:
        command = ["docker", "compose", "-f", str(self.file), *words]
        done = subprocess.run(command, input=given, capture_output=True, text=True, check=False)
        if done.returncode:
            sys.exit(f"{' '.join(words[:6])} failed:\n{done.stdout[-2000:]}{done.stderr[-2000:]}")
        return done.stdout

    def only(self, *names: str) -> None:
        """Run these services next to Caddy, and no others."""

        running = set(self.compose("ps", "--services").split()) - {"caddy", *names}
        if running:
            self.compose("stop", "-t", "5", *running)
        for name in names:
            self.compose("up", "-d", "--no-deps", name)
            # A database listens only after it has prepared its files.
            time.sleep(20 if name in ("postgres", "wordpress-db", "ghost-db") else 8)

    def wordpress(self, script: str) -> str:
        return self.compose(
            "run", "--rm", "-T", "--no-deps", "wordpress-cli", "sh", "-ec", script
        ).strip()

    def load(self, address: str, seconds: int, connections: int) -> dict[str, Any]:
        headers = [word for header in HEADERS for word in ("-H", header)]
        options = f"--no-tui --insecure --output-format json -z {seconds}s -c {connections}"
        words = ("run", "--rm", "-T", "--no-deps", "load", *options.split(), *headers, address)
        return json.loads(self.compose(*words))

    def measure(self, name: str, address: str) -> None:
        page = self.compose(
            "exec", "-T", "caddy", "wget", "-qO-", "--no-check-certificate", address
        )
        assert WORDS in page, f"{name} serves another page"

        # The first requests fill the caches.
        self.load(address, 4, 20)
        single, many = [], []
        for _ in range(RUNS):
            single.append(self.load(address, 4, 1))
            many.append(self.load(address, 6, 50))
        codes = {code for run in single + many for code in run["statusCodeDistribution"]}
        assert codes == {"200"}, f"{name} answered with {codes}"

        latency = statistics.median(run["latencyPercentiles"]["p50"] * 1000 for run in single)
        rate = statistics.median(run["summary"]["requestsPerSec"] * 60 for run in many)
        size = single[0]["summary"]["sizePerRequest"] / 1000
        print(f"| {name} | {latency:.1f} ms | {rate:,.0f} | {size:.1f} KB |", flush=True)


def measure_chapisho(stack: Stack) -> None:
    stack.only("postgres", "chapisho", "worker")
    script = (HERE / "chapisho_post.py").read_text().replace('"WORDS"', repr(WORDS))
    path = stack.compose(
        "exec", "-T", "chapisho", "python", "manage.py", "shell", "--verbosity", "0", given=script
    ).split()[-1]

    # The worker writes the files.
    time.sleep(10)
    file = f"/srv/chapisho/pages/chapisho.test{path}index.html.br"
    stack.compose("exec", "-T", "caddy", "test", "-f", file)

    stack.measure("Chapisho", f"https://chapisho.test{path}")
    stack.measure("Chapisho without the files", f"https://direct.test{path}")


def measure_wordpress(stack: Stack) -> None:
    stack.only("wordpress-db", "wordpress")
    page = "https://wordpress.test/hello-world/"
    version = stack.wordpress(WORDPRESS).split()[-1]
    stack.measure(f"WordPress {version}", page)

    plugin = stack.wordpress(PLUGIN).split()[-1]
    stack.measure(f"WordPress with WP Super Cache {plugin}", page)

    stack.wordpress(EXPERT)
    stack.measure("The same in expert mode", page)


def measure_ghost(stack: Stack) -> None:
    stack.only("ghost-db", "ghost")
    script = (HERE / "ghost_post.js").read_text()
    script = script.replace("WORDS", json.dumps(WORDS)).replace("PASSWORD", json.dumps(PASSWORD))
    version = stack.compose("exec", "-T", "ghost", "node", "-", given=script).split()[-1]
    stack.measure(f"Ghost {version}", "https://ghost.test/hello-world/")


SYSTEMS = {"chapisho": measure_chapisho, "wordpress": measure_wordpress, "ghost": measure_ghost}


def main() -> None:
    chosen = sys.argv[1:] or [*SYSTEMS]
    if unknown := {*chosen} - {*SYSTEMS}:
        sys.exit(f"Unknown: {', '.join(unknown)}. Choose from {', '.join(SYSTEMS)}.")

    build = ["docker", "build", "-q", "-f", "docker/Dockerfile", "-t", IMAGE, "."]
    subprocess.run(build, cwd=ROOT, check=True, stdout=subprocess.DEVNULL)

    print("| | One connection | Pages per minute | Size |\n| --- | --- | --- | --- |", flush=True)
    with TemporaryDirectory() as folder:
        stack = Stack(Path(folder))
        try:
            stack.compose("up", "-d", "caddy")
            for name in chosen:
                SYSTEMS[name](stack)
        finally:
            stack.compose("down", "--volumes", "--timeout", "5", "--remove-orphans")


if __name__ == "__main__":
    main()
