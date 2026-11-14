"""Tests for the temporary launcher without installing or deleting real environments."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import launch_windows


class LauncherTests(unittest.TestCase):
    def test_removes_previous_environment_before_creating_new_one(self):
        with tempfile.TemporaryDirectory() as tmp:
            environment = Path(tmp) / "EricBusquedaSemantica" / "venv"
            environment.mkdir(parents=True)
            (environment / "old").write_text("left over")
            calls = []

            def run(args, **kwargs):
                if "venv" in args:
                    self.assertFalse(environment.exists())
                    environment.mkdir(parents=True)
                calls.append(args)
                return SimpleNamespace(returncode=0)

            with patch.dict(os.environ, {"LOCALAPPDATA": tmp}), \
                    patch.object(launch_windows.subprocess, "run", side_effect=run):
                self.assertEqual(launch_windows.main(), 0)
            self.assertFalse(environment.exists())
            self.assertEqual(len(calls), 3)

    def test_cleanup_after_normal_exit_or_interrupt(self):
        for interrupted in (False, True):
            with self.subTest(interrupted=interrupted), tempfile.TemporaryDirectory() as tmp:
                environment = Path(tmp) / "EricBusquedaSemantica" / "venv"
                untouched = Path(tmp) / "do-not-delete"
                untouched.write_text("keep", encoding="utf-8")

                def run(args, **kwargs):
                    if "-m" in args and "venv" in args:
                        environment.mkdir(parents=True)
                        (environment / "test").write_text("temporary")
                    if str(args[1]).endswith("search.py") and interrupted:
                        raise KeyboardInterrupt()
                    return SimpleNamespace(returncode=0)

                with patch.dict(os.environ, {"LOCALAPPDATA": tmp}), \
                        patch.object(launch_windows.subprocess, "run", side_effect=run):
                    self.assertEqual(launch_windows.main(), 0)
                self.assertFalse(environment.exists())
                self.assertEqual(untouched.read_text(encoding="utf-8"), "keep")

    def test_cleanup_after_install_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            environment = Path(tmp) / "EricBusquedaSemantica" / "venv"

            def run(args, **kwargs):
                if "venv" in args:
                    environment.mkdir(parents=True)
                else:
                    raise subprocess.CalledProcessError(1, args)

            with patch.dict(os.environ, {"LOCALAPPDATA": tmp}), \
                    patch.object(launch_windows.subprocess, "run", side_effect=run):
                self.assertEqual(launch_windows.main(), 1)
            self.assertFalse(environment.exists())


if __name__ == "__main__":
    unittest.main()
