import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import apps
import common
import config
import services


class TransactionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name)

    def deploy(self, entries):
        with contextlib.redirect_stdout(io.StringIO()):
            return common.deploy(self.home, entries, "test")

    def test_repeat_install_does_nothing_and_upgrade_keeps_backup(self):
        self.assertEqual(self.deploy({".local/bin/tool": (b"old", 0o755)}), 1)
        self.assertEqual(self.deploy({".local/bin/tool": (b"old", 0o755)}), 0)
        self.assertEqual(self.deploy({".local/bin/tool": (b"new", 0o755)}), 1)
        backups = list((self.home / ".local/state/personal-desktop").glob("test-*/.local/bin/tool"))
        self.assertEqual([p.read_bytes() for p in backups], [b"old"])

    def test_unknown_edits_stop_all_writes(self):
        target = self.home / "personal"; target.write_bytes(b"mine")
        with self.assertRaises(ValueError):
            self.deploy({"other": (b"new", 0o644), "personal": (b"replacement", 0o644)})
        self.assertFalse((self.home / "other").exists())
        self.assertEqual(target.read_bytes(), b"mine")

    def test_partial_failure_rolls_back_files_and_ownership(self):
        self.deploy({"one": (b"old", 0o644)})
        record = self.home / ".local/state/personal-desktop/test.json"
        before = record.read_bytes()
        original = common.atomic
        calls = 0
        def fail(path, data, mode=0o644):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise OSError("disk full")
            original(path, data, mode)
        with patch.object(common, "atomic", fail), self.assertRaises(OSError):
            self.deploy({"one": (b"new", 0o644), "two": (b"new", 0o644)})
        self.assertEqual((self.home / "one").read_bytes(), b"old")
        self.assertFalse((self.home / "two").exists())
        self.assertEqual(record.read_bytes(), before)

    def test_streamed_upgrade_checks_cache_and_rolls_back_prior_writes(self):
        artifact = self.home / "asset"
        artifact.write_bytes(b"previous")
        payload = common.VerifiedFile(artifact, common.digest(b"previous"))
        entries = {"bin/tool": (payload, 0o755)}
        self.assertEqual(self.deploy(entries), 1)
        self.assertEqual(self.deploy(entries), 0)
        target = self.home / "bin/tool"
        target.chmod(0o644)
        self.assertEqual(self.deploy(entries), 1)
        self.assertEqual(target.stat().st_mode & 0o777, 0o755)
        record = self.home / ".local/state/personal-desktop/test.json"
        self.assertEqual(json.loads(record.read_text()), {"bin/tool": {"sha256": payload.sha256, "mode": 0o755}})
        before = record.read_bytes()
        artifact.write_bytes(b"upgrade")
        updated = common.VerifiedFile(artifact, common.digest(b"upgrade"))
        with self.assertRaisesRegex(ValueError, "changed during installation"):
            self.deploy({"bin/tool": (updated, 0o755), "bin/other": (payload, 0o755)})
        self.assertEqual(target.read_bytes(), b"previous")
        self.assertFalse((self.home / "bin/other").exists())
        self.assertEqual(record.read_bytes(), before)
        target.write_bytes(b"stranger")
        with self.assertRaisesRegex(ValueError, "Personal file differs"):
            self.deploy(entries)
        self.assertEqual(target.read_bytes(), b"stranger")

    def test_staging_leaves_no_snapshots_in_user_home(self):
        temp_home = self.home / "fake"
        temp_home.mkdir()
        with patch.dict(os.environ, HOME=str(temp_home), XDG_STATE_HOME=str(temp_home / "state")):
            config.stage(self.home / "stage")
        self.assertEqual(list(temp_home.iterdir()), [])

    def test_layer_checks_preserve_failure_and_reporting_order(self):
        def mock_check(source, target, layer, action, env):
            code = int(layer == "settings")
            return subprocess.CompletedProcess([], code, "Compatible: 0 " + layer, "")
        with patch.object(config, "run_layer", mock_check):
            results = config.check_layers(self.home, self.home)
        self.assertEqual(tuple(layer for layer, _ in results), config.LAYERS)
        self.assertEqual([name for name, result in results if not config.layer_installed(result)], ["settings"])

    def test_external_symlink_cannot_redirect_writes(self):
        with tempfile.TemporaryDirectory() as other:
            (self.home / "escape").symlink_to(other)
            with self.assertRaises(ValueError):
                self.deploy({"escape/file": (b"bad", 0o644)})
            self.assertFalse((Path(other) / "file").exists())


class DownloadTests(unittest.TestCase):
    def test_corrupt_download_is_rejected_without_caching(self):
        with tempfile.TemporaryDirectory() as temp:
            asset = {"url": "https://github.com/example/release", "sha256": common.digest(b"expected")}
            def corrupt(command, **kwargs):
                Path(command[command.index("--output") + 1]).write_bytes(b"corrupt")
            with patch.object(apps.subprocess, "run", side_effect=corrupt):
                with self.assertRaises(ValueError):
                    apps.download(asset, Path(temp))
            self.assertEqual(list(Path(temp).iterdir()), [])

    def test_cached_verified_download_needs_no_network(self):
        with tempfile.TemporaryDirectory() as temp:
            data = b"verified release"; checksum = common.digest(data)
            target = Path(temp) / checksum; target.write_bytes(data)
            with patch.object(apps.subprocess, "run", side_effect=AssertionError("network used")):
                self.assertEqual(apps.download({"url": "https://github.com/a/b", "sha256": checksum}, Path(temp)), target)

    def test_archive_traversal_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            archive = Path(temp) / "bad.tar.gz"
            with tarfile.open(archive, "w:gz") as stream:
                entry = tarfile.TarInfo("../escape"); entry.size = 3
                stream.addfile(entry, io.BytesIO(b"bad"))
            with self.assertRaises(tarfile.FilterError):
                apps.unpack(archive, Path(temp) / "out")
            self.assertFalse((Path(temp) / "escape").exists())


class FreshConfigTests(unittest.TestCase):
    def test_fresh_config_installs_all_layers_and_reruns_without_writes(self):
        with tempfile.TemporaryDirectory(prefix="desktop-home with spaces ") as temp:
            home = Path(temp)
            with contextlib.redirect_stdout(io.StringIO()):
                first = config.install(home)
                self.assertGreater(first, 100)
                self.assertEqual(config.install(home), 0)
                services.install(home)
                self.assertEqual(services.install(home), 0)
            # Each actual guarded layer must consider the final generated config installed.
            for layer in config.LAYERS:
                result = subprocess.run([sys.executable, str(config.ROOT / "dots/.config/hypr/custom" / layer / "customizations.py"),
                                         "check", "--config-root", str(home / ".config")], capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, (layer, result.stdout, result.stderr))
                self.assertTrue(result.stdout.startswith("Compatible: 0 "), (layer, result.stdout))
            self.assertTrue((home / ".config/hypr/custom/personal-desktop.lua").is_file())
            shapes = home / ".config/quickshell/ii/modules/common/widgets/shapes"
            self.assertTrue(any(shapes.glob("*.js")))
            self.assertFalse((shapes / ".git").exists())
            # A personal edit must survive a subsequent reinstall attempt.
            target = home / ".config/hypr/custom/personal-desktop.lua"
            target.write_text("-- my edited shortcuts\n")
            with self.assertRaises(ValueError):
                config.install(home)
            self.assertEqual(target.read_text(), "-- my edited shortcuts\n")

    def test_plan_does_not_create_home_files(self):
        with tempfile.TemporaryDirectory() as temp:
            result = subprocess.run([str(config.ROOT / "setup"), "personal-install"],
                                    cwd=temp, env={**os.environ, "HOME": temp}, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(list(Path(temp).iterdir()), [])


if __name__ == "__main__":
    unittest.main()
