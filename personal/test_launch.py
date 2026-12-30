"""Test launchers and fresh installs without starting services or a desktop."""
import hashlib
import json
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

    def test_network_phase_only_passes_verified_bytes(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(install, "run") as run:
            root = Path(directory)
            (root / "personal").mkdir()
            target = root / install.NETWORK_HELPER
            target.parent.mkdir(parents=True)
            script = b"fixture"
            (root / "personal/sources.lock.json").write_text(json.dumps([
                {"target": install.NETWORK_HELPER, "sha256": hashlib.sha256(script).hexdigest()}
            ]))
            with patch.object(install, "ROOT", root):
                target.write_bytes(b"changed")
                with self.assertRaisesRegex(ValueError, "differs"):
                    install.install_network(root)
                run.assert_not_called()
                target.write_bytes(script)
                install.install_network(root)
                run.assert_called_once()
                self.assertEqual(run.call_args.kwargs["input"], script)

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


class ShellCompatibility(unittest.TestCase):
    def test_compatible_patched_or_newer_skips_build(self):
        for version in ("0.3.2-1.2", "0.4.0-1"):
            with (self.subTest(version=version),
                  patch.object(subprocess, "check_output", return_value=f"quickshell {version}\n"),
                  patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0)) as run):
                install.ensure_quickshell()
                run.assert_called_once_with(["/usr/bin/qs", "--private-check-compat"])

    def test_known_unpatched_or_incompatible_rebuilds_in_clean_directory(self):
        for version, status in (("0.3.2-1", 0), ("0.3.2-1.1", 0), ("0.3.2-1.2", 1)):
            commands = []

            def record(command, **kwargs):
                commands.append(command)
                if command[0] == "makepkg":
                    directory = Path(kwargs["cwd"])
                    self.assertNotEqual(directory, install.ROOT / "personal/quickshell")
                    recipe = (directory / "PKGBUILD").read_text()
                    source = directory / "desktop-entry-writes.patch"
                    self.assertIn(source.name, recipe)
                    self.assertIn(hashlib.sha256(source.read_bytes()).hexdigest(), recipe)

            with (self.subTest(version=version, status=status),
                  patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], status)),
                  patch.object(subprocess, "check_output", return_value=f"quickshell {version}\n"),
                  patch.object(install, "run", side_effect=record)):
                install.ensure_quickshell()
                self.assertEqual(commands, [["makepkg", "-si"], ["/usr/bin/qs", "--private-check-compat"]])

    def test_other_package_cannot_be_downgraded(self):
        with (patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 1)),
              patch.object(subprocess, "check_output", return_value="quickshell 0.4.0-1"),
              patch.object(install, "run") as run, self.assertRaises(RuntimeError)):
            install.ensure_quickshell()
        run.assert_not_called()
