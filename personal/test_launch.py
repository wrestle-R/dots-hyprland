"""Test launchers and fresh installs without starting services or a desktop."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import apps
import config
import install


class LaunchTests(unittest.TestCase):
    def test_launch_with_spaces_and_extraction_fallback(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "path with 'quotes'"
            target.write_text('#!/bin/sh\necho "${APPIMAGE_EXTRACT_AND_RUN:-mount} $1"\n')
            target.chmod(0o755)
            def invoke(script, **env):
                return subprocess.check_output(["/bin/sh", "-c", script.decode(), "launcher", "one two"],
                                               env=env, text=True).strip()
            app = apps.launcher(target, appimage=True)
            self.assertEqual(invoke(app, PATH=directory), "1 one two")
            self.assertEqual(invoke(app, PATH="/usr/bin", APPIMAGE_EXTRACT_AND_RUN="1"), "1 one two")
            self.assertEqual(invoke(apps.launcher(target), PATH=directory), "mount one two")
            if os.access("/dev/fuse", os.R_OK | os.W_OK) and Path("/usr/bin/fusermount").exists():
                self.assertEqual(invoke(app, PATH="/usr/bin"), "mount one two")

    def test_spotify_desktop_uses_terminal_launcher(self):
        data = apps.desktop("Spotify TUI", "/test path/player", spotify=True).decode()
        self.assertIn('Exec="/test path/player" open\n', data)
        self.assertIn("StartupWMClass=spotify-tui", data)

    def test_failed_download_never_deploys(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            with patch.object(apps, "download", side_effect=ValueError("checksum")), self.assertRaises(ValueError):
                apps.install(home, home / "cache")
            self.assertFalse((home / ".local").exists())

    def test_config_phase_reuses_checked_tree(self):
        with (tempfile.TemporaryDirectory() as directory,
              patch.dict(os.environ, {"HOME": directory, "XDG_DATA_HOME": "", "XDG_CONFIG_HOME": "", "XDG_STATE_HOME": ""}),
              patch.object(install.platform, "freedesktop_os_release", return_value={"ID": "arch"}),
              patch.object(install.platform, "machine", return_value="x86_64"),
              patch.object(install.os, "geteuid", return_value=1000),
              patch.object(Path, "is_dir", return_value=True),
              patch.object(install, "run"),
              patch.object(config, "stage") as stage,
              patch.object(config, "deploy_staged") as deploy,
              patch("sys.argv", ["install", "config", "--apply"])):
            self.assertEqual(install.main(), 0)
            stage.assert_called_once()
            deploy.assert_called_once_with(Path(directory).resolve(), stage.return_value)
