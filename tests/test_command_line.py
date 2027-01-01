# SPDX-License-Identifier: AGPL-3.0-or-later
import subprocess
import sys
import tempfile
from pathlib import Path

from django.test import SimpleTestCase


class CommandLineTest(SimpleTestCase):
    def test_chapisho_runs_the_management_commands_in_any_folder(self):
        command = Path(sys.executable).with_name("chapisho")

        with tempfile.TemporaryDirectory() as folder:
            result = subprocess.run(
                [command, "claim", "--help"], cwd=folder, capture_output=True, text=True
            )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("usage: chapisho claim", result.stdout)
