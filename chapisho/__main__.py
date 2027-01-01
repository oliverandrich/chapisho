# SPDX-License-Identifier: AGPL-3.0-or-later
"""The command `chapisho`, which runs the management commands of an installation."""

import os
import sys

from django.core.management import execute_from_command_line


def main() -> None:
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "chapisho.settings")
    execute_from_command_line(sys.argv)


if __name__ == "__main__":
    main()
