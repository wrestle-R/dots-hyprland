import importlib.util
import base64
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch


HERE = Path(__file__).resolve().parent


def load(name, filename):
    spec = importlib.util.spec_from_file_location(name, HERE / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


paste = load("clipboard_paste", "clipboard-paste.py")
custom = load("customizations", "customizations.py")
pins = load("clipboard_pins", "clipboard-pins.py")
TARGET = {"address": "0x123", "pid": 123, "stableId": "a", "mapped": True, "class": "kitty"}


class PasteTests(unittest.TestCase):
    def test_terminal_shortcuts_do_not_include_enter(self):
        for app in ("kitty", "Alacritty", "footclient", "org.wezfurlong.wezterm", "org.gnome.Terminal", "org.kde.konsole"):
            with self.subTest(app=app):
                keys = paste.paste_mods({"class": app, "initialClass": ""})
                self.assertEqual(keys, "CTRL SHIFT")

    def test_invalid_lua_fields_do_not_reach_dispatch(self):
        for field, value in (("pid", True), ("pid", -1), ("pid", 2**40),
                             ("address", "0x0"), ("address", '0x1"'), ("stableId", 5),
                             ("stableId", "A"), ("stableId", 'a"; error()'), ("stableId", "a\n")):
            target = dict(TARGET, **{field: value})
            with self.subTest(field=field, value=value), patch.object(paste, "run") as run:
                with self.assertRaises(paste.PasteError):
                    paste.deliver(target, target)
                run.assert_not_called()

    def test_eval_success_without_dispatch_receipt_is_not_delivery(self):
        from unittest.mock import MagicMock
        sock = MagicMock()
        sock.return_value.__enter__.return_value.recv.return_value = b""
        with patch.object(paste.socket, "socket", sock), patch.object(paste, "run") as run, \
             patch.dict(paste.os.environ, XDG_RUNTIME_DIR="/fixture", HYPRLAND_INSTANCE_SIGNATURE="test"):
            run.return_value.stdout = b"ok"
            with self.assertRaises(paste.PasteError):
                paste.deliver(TARGET, TARGET)
            self.assertEqual(run.call_count, 1)
            self.assertEqual(run.call_args.args[0][:2], ["hyprctl", "eval"])

    def test_only_matching_dispatch_receipt_confirms_delivery(self):
        with patch.object(paste.socket, "socket") as sock, patch.object(paste, "run") as run, \
             patch.object(paste.secrets, "token_hex", return_value="abc"), \
             patch.dict(paste.os.environ, XDG_RUNTIME_DIR="/fixture", HYPRLAND_INSTANCE_SIGNATURE="test"):
            events = sock.return_value.__enter__.return_value
            events.recv.side_effect = [b"custom>>wrong\ncustom>>a", b"bc\n"]
            paste.deliver(TARGET, TARGET)
            self.assertEqual(events.recv.call_count, 2)
            self.assertEqual(run.call_count, 1)
            self.assertIn('window = "address:0x123", mods = "CTRL SHIFT", key = "v"', run.call_args.args[0][2])

    def test_browser_and_title_do_not_select_terminal_shortcut(self):
        keys = paste.paste_mods({"class": "zen", "title": "Terminal documentation"})
        self.assertEqual(keys, "CTRL")

    def test_reused_address_is_not_original_window(self):
        with patch.object(paste, "hypr", return_value=[dict(TARGET, stableId="b")]):
            with self.assertRaises(paste.PasteError):
                paste.find_target(TARGET)

    def test_missing_target_never_injects_keys(self):
        with patch.object(paste, "run") as run:
            with self.assertRaises(paste.PasteError):
                paste.find_target(None)
            run.assert_not_called()

    def test_invalid_entry_does_not_reach_commands(self):
        with patch.object(paste, "run") as run:
            with self.assertRaises(paste.PasteError):
                paste.paste("12;touch /tmp/bad", TARGET)
            run.assert_not_called()

    def test_decode_bytes_pass_unchanged_and_only_paste_keys_are_sent(self):
        data = b"hello\n$(never-a-shell)\x00\xff"
        def execute(argv, **kwargs):
            if argv == ["cliphist", "decode"]:
                self.assertEqual(kwargs["input"], b"123")
                kwargs["stdout"].write(data)
            else:
                self.assertEqual(argv, ["wl-copy"])
                self.assertEqual(kwargs["stdin"].read(), data)

        with patch.object(paste, "run", side_effect=execute) as run, patch.object(paste, "wait_for_target", return_value=TARGET), patch.object(paste, "deliver") as deliver:
            paste.paste("123", TARGET)
        deliver.assert_called_once_with(TARGET, TARGET)
        self.assertEqual(run.call_count, 2)

    def test_failed_decode_never_publishes_partial_data(self):
        def failed(argv, **kwargs):
            kwargs["stdout"].write(b"partial")
            raise paste.PasteError("decoder failed")

        with patch.object(paste, "run", side_effect=failed) as run, patch.object(paste, "deliver") as deliver:
            with self.assertRaises(paste.PasteError):
                paste.paste("123", TARGET)
            run.assert_called_once()
            self.assertTrue(run.call_args.kwargs["stdout"].closed)
            deliver.assert_not_called()

    def test_pinned_paste_uses_only_verified_bytes_and_propagates_failure(self):
        import os
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            store = pins.PinStore(root / "pins")
            data = (b"pinned\0content" * 30000) + b"\xff"
            identifier = store.pin(data)
            output = root / "output"
            copy = root / "wl-copy"
            copy.write_text('#!/bin/sh\ntest "$#" = 0 || exit 2\ncat > "$TEST_COPY"\n')
            copy.chmod(0o700)
            env = dict(PATH=folder + os.pathsep + os.environ["PATH"],
                       CLIPBOARD_PIN_ROOT=str(store.root), TEST_COPY=str(output))
            with patch.dict(os.environ, env), patch.object(paste, "wait_for_target", return_value=TARGET), \
                    patch.object(paste, "deliver") as deliver:
                paste.paste("pin:" + identifier, TARGET)
                self.assertEqual(output.read_bytes(), data)
                deliver.assert_called_once_with(TARGET, TARGET)
                output.unlink()
                Path(store.list()[0]["path"]).write_bytes(data[:-1] + b"x")
                with self.assertRaises(paste.PasteError):
                    paste.paste("pin:" + identifier, TARGET)
                self.assertFalse(output.exists())
                deliver.assert_called_once()

    def test_pin_uses_one_copy_process_and_never_delivers_on_failure(self):
        import os
        with tempfile.TemporaryDirectory() as folder:
            store = pins.PinStore(Path(folder) / "pins")
            identifier = store.pin(b"test pin")
            with patch.dict(os.environ, CLIPBOARD_PIN_ROOT=str(store.root)), \
                    patch.object(paste, "run", side_effect=paste.PasteError("copy failed")) as run, \
                    patch.object(paste, "deliver") as deliver:
                with self.assertRaises(paste.PasteError):
                    paste.paste("pin:" + identifier, TARGET)
                run.assert_called_once()
                self.assertEqual(run.call_args.args[0], ["wl-copy"])
                self.assertTrue(run.call_args.kwargs["stdin"].closed)
                deliver.assert_not_called()

    def test_closed_destination_leaves_copy_without_sending_keys(self):
        with patch.object(paste, "run") as run, patch.object(paste, "wait_for_target", side_effect=paste.PasteError("closed")):
            with self.assertRaises(paste.PasteError):
                paste.paste("123", TARGET)
        self.assertEqual([call.args[0][0] for call in run.call_args_list], ["cliphist", "wl-copy"])

    @unittest.skipUnless(shutil.which("cliphist"), "cliphist binary is required for the decode regression")
    def test_real_cliphist_decodes_selected_id_for_text_and_image(self):
        samples = (
            b"clipboard decode regression\nsecond line",
            base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aZ1sAAAAASUVORK5CYII="),
        )
        with tempfile.TemporaryDirectory() as directory:
            db = str(Path(directory) / "test.db")
            original_run = paste.run
            for sample in samples:
                with self.subTest(kind="image" if sample.startswith(b"\x89PNG") else "text"):
                    subprocess.run(["cliphist", "-db-path", db, "store"], input=sample, capture_output=True, check=True)
                    listing = subprocess.run(["cliphist", "-db-path", db, "list"], capture_output=True, check=True).stdout
                    entry_id = listing.splitlines()[0].split(b"\t", 1)[0].decode()
                    copied = []

                    def execute(argv, **kwargs):
                        if argv == ["cliphist", "decode"]:
                            return original_run(["cliphist", "-db-path", db, "decode"], **kwargs)
                        if argv == ["wl-copy"]:
                            copied.append(kwargs["stdin"].read())
                            return subprocess.CompletedProcess(argv, 0)
                        self.fail(f"Unexpected command: {argv[0]}")

                    with patch.object(paste, "run", side_effect=execute), \
                         patch.object(paste, "wait_for_target", return_value=TARGET), patch.object(paste, "deliver") as deliver:
                        paste.paste(entry_id, TARGET)
                    self.assertEqual(copied, [sample])
                    deliver.assert_called_once_with(TARGET, TARGET)

    def test_both_picker_layers_block_paste(self):
        for namespace in ("quickshell:overview", "quickshell:wStartMenu"):
            layers = {"screen": {"levels": {"2": [{"namespace": namespace}]}}}
            with patch.object(paste, "hypr", return_value=layers):
                self.assertTrue(paste.overview_visible())

    def test_focused_target_needs_no_client_list(self):
        calls = []
        def snapshot(command):
            calls.append(command)
            return {"activewindow": TARGET, "layers": {}}[command]
        with patch.object(paste, "hypr", side_effect=snapshot), patch.object(paste.time, "sleep"):
            self.assertEqual(paste.wait_for_target(TARGET), TARGET)
        self.assertEqual(calls, ["layers", "activewindow", "layers", "activewindow"])

    def test_unmapped_target_cannot_receive_paste(self):
        with patch.object(paste, "overview_visible", return_value=False), \
             patch.object(paste, "hypr", side_effect=[TARGET, dict(TARGET, mapped=False)]), \
             patch.object(paste.time, "sleep"):
            with self.assertRaises(paste.PasteError):
                paste.wait_for_target(TARGET)

    def test_focus_returns_after_picker(self):
        snapshots = [{}, [TARGET], TARGET, TARGET]
        with patch.object(paste, "overview_visible", return_value=False), \
             patch.object(paste, "hypr", side_effect=snapshots), patch.object(paste.time, "sleep"):
            self.assertEqual(paste.wait_for_target(TARGET), TARGET)

    def test_focus_switch_after_restore_aborts(self):
        with patch.object(paste, "overview_visible", return_value=False), \
             patch.object(paste, "find_target", return_value=TARGET), \
             patch.object(paste, "run"), patch.object(paste.time, "sleep"), \
             patch.object(paste, "hypr", side_effect=[TARGET, dict(TARGET, address="0x456")]):
            with self.assertRaises(paste.PasteError):
                paste.wait_for_target(TARGET)


class IntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.config = self.root / "config"
        self.backups = self.root / "backups"
        self.package = self.root / "package"
        self.package.mkdir()
        (self.package / "clipboard-paste.py").write_text("# helper\n")
        (self.package / "clipboard-integration.json").write_text(json.dumps([
            {"path": "quickshell/ii/one.qml", "before": "old one", "after": "new one"},
            {"path": "quickshell/ii/two.qml", "before": "old two", "after": "new two"},
        ]))
        for name, text in (("one.qml", "old one"), ("two.qml", "old two")):
            path = self.config / "quickshell/ii" / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        (self.config / "hypr/custom").mkdir(parents=True)
        self.custom_file = self.config / "hypr/custom/keybinds.lua"
        self.custom_file.write_text("keep this binding")
        self.addCleanup(patch.stopall)
        patch.object(custom, "HERE", self.package).start()

    def test_repeated_install_does_not_change_or_rebackup(self):
        custom.install(self.config, self.backups)
        count = len(list(self.backups.iterdir()))
        self.assertEqual(custom.plan(self.config), [])
        custom.install(self.config, self.backups)
        self.assertEqual(len(list(self.backups.iterdir())), count)
        self.assertEqual(self.custom_file.read_text(), "keep this binding")

    def test_clipboard_helpers_preserve_local_edits(self):
        (self.package / "clipboard-pins.py").write_text("# pins")
        custom.install(self.config, self.backups)
        for name in ("clipboard-pins.py", "clipboard-paste.py"):
            helper = self.config / "hypr/custom/scripts" / name
            original = helper.read_bytes()
            helper.write_bytes(original + b"# local")
            with self.assertRaises(custom.CompatibilityError):
                custom.plan(self.config)
            helper.write_bytes(original)

    def test_snapshot_helper_preserves_local_edits(self):
        (self.package / "hypr_snapshot.py").write_text("# snapshot")
        custom.install(self.config, self.backups)
        helper = self.config / "hypr/custom/scripts/hypr_snapshot.py"
        self.assertEqual(helper.read_text(), "# snapshot")
        self.assertEqual(custom.plan(self.config), [])
        helper.write_text("# personal edit")
        with self.assertRaises(custom.CompatibilityError):
            custom.plan(self.config)

    def test_upstream_change_stops_entire_install(self):
        (self.config / "quickshell/ii/two.qml").write_text("unrecognized upstream code")
        with self.assertRaises(custom.CompatibilityError):
            custom.install(self.config, self.backups)
        self.assertEqual((self.config / "quickshell/ii/one.qml").read_text(), "old one")
        self.assertFalse(self.backups.exists())

    def test_supported_previous_version_can_upgrade_but_unknown_edits_stop(self):
        edits = json.loads((self.package / "clipboard-integration.json").read_text())
        edits[0].update(exact=True, previous=["previous one"])
        (self.package / "clipboard-integration.json").write_text(json.dumps(edits))
        target = self.config / "quickshell/ii/one.qml"
        target.write_text("previous one")
        custom.install(self.config, self.backups)
        self.assertEqual(target.read_text(), "new one")
        self.assertEqual(custom.plan(self.config), [])
        target.write_text("previous one with personal edits")
        with self.assertRaises(custom.CompatibilityError):
            custom.plan(self.config)

    def test_write_failure_rolls_back_all_previous_edits(self):
        original = custom.write_atomic
        calls = 0

        def fail_second(path, content, mode=None):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise OSError("simulated write failure")
            original(path, content, mode)

        with patch.object(custom, "write_atomic", side_effect=fail_second):
            with self.assertRaises(OSError):
                custom.install(self.config, self.backups)
        self.assertEqual((self.config / "quickshell/ii/one.qml").read_text(), "old one")

    def test_restore_preserves_the_pre_restore_configuration(self):
        snapshot = custom.backup(self.config, self.backups)
        self.custom_file.write_text("newer binding")
        custom.restore(self.config, self.backups, snapshot)
        self.assertEqual(self.custom_file.read_text(), "keep this binding")
        others = [p for p in self.backups.iterdir() if p != snapshot]
        self.assertEqual(len(others), 1)
        self.assertEqual((others[0] / "hypr/custom/keybinds.lua").read_text(), "newer binding")


class PinTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "pins"
        self.store = pins.PinStore(self.root)

    def test_read_only_empty_list_does_not_create_storage(self):
        self.assertEqual(self.store.list(), [])
        self.assertFalse(self.root.exists())

    def test_text_survives_reopening_and_has_private_readable_file(self):
        data = "saved text\nwith unicode: café".encode()
        identifier = self.store.pin(data, "12\tsaved text")
        reopened = pins.PinStore(self.root)
        item = reopened.list()[0]
        self.assertEqual(reopened.read(identifier)[0], data)
        self.assertEqual(Path(item["path"]).suffix, ".txt")
        self.assertEqual(Path(item["path"]).read_bytes(), data)
        self.assertEqual(self.root.stat().st_mode & 0o777, 0o700)
        self.assertEqual(Path(item["path"]).stat().st_mode & 0o777, 0o600)

    def test_chunked_pin_validates_the_whole_utf8_stream(self):
        prefix = b"a" * (128 * 1024 - 1)
        for suffix, folder in [(b"\xc3\xa9", "text"), (b"\xc3", "files"), (b"ab\0", "files")]:
            with self.subTest(suffix=suffix):
                data = prefix + suffix
                identifier = self.store.pin(data)
                item = self.store.list()[0]
                self.assertEqual(Path(item["file"]).parent.name, folder)
                self.assertEqual(self.store.read(identifier)[0], data)
                self.assertEqual(item["bytes"], len(data))

    def test_decode_failure_does_not_publish_or_leave_partial_data(self):
        import os
        self.store.pin(b"original")
        original = self.store.list()
        decoder = Path(self.temp.name) / "cliphist"
        decoder.write_text("#!/bin/sh\nprintf partial\nexit 1\n")
        decoder.chmod(0o700)
        with patch.dict(os.environ, PATH=str(decoder.parent) + os.pathsep + os.environ["PATH"]):
            with self.assertRaises(pins.PinError):
                self.store.pin_history("12", "12\tpartial")
        self.assertEqual(self.store.list(), original)
        self.assertFalse(list(self.root.glob(".pin-*")))

    def test_repinning_same_content_deduplicates_and_tracks_history_references(self):
        identifier = self.store.pin(b"keep this", "1\tkeep this")
        again = self.store.pin(b"keep this", "2\tkeep this")
        self.assertEqual(identifier, again)
        self.assertEqual(len(self.store.list()), 1)
        self.assertEqual(self.store.list()[0]["sources"], ["1\tkeep this", "2\tkeep this"])

    def test_unpin_deletes_only_selected_pin(self):
        first = self.store.pin(b"one")
        second = self.store.pin(b"two")
        first_file = next(Path(p["path"]) for p in self.store.list() if p["id"] == first)
        self.store.unpin(first)
        self.assertFalse(first_file.exists())
        self.assertEqual(self.store.read(second)[0], b"two")
        self.store.unpin(first)
        self.assertEqual(len(self.store.list()), 1)

    def test_snapshot_releases_lock_and_is_independent_of_later_edits(self):
        data = b"saved contents" * 16000
        identifier = self.store.pin(data)
        path = Path(self.store.list()[0]["path"])
        with self.store.snapshot(identifier) as (stream, mime):
            with (self.root / ".lock").open("a") as lock:
                pins.fcntl.flock(lock, pins.fcntl.LOCK_EX | pins.fcntl.LOCK_NB)
            path.write_bytes(b"new contents")
            self.assertEqual(stream.read(), data)
            self.assertTrue(mime.startswith("text/"))
        self.assertTrue(stream.closed)

    def test_modified_file_is_not_silently_pasted(self):
        identifier = self.store.pin(b"original")
        Path(self.store.list()[0]["path"]).write_bytes(b"changed")
        with self.assertRaises(pins.PinError):
            self.store.read(identifier)

    def test_history_matching_handles_new_ids_without_hiding_preview_collisions(self):
        prefix = b"same visible prefix " * 6
        pinned = prefix + b"pinned ending"
        other = prefix + b"different ending"
        pin_id = self.store.pin(pinned, "1\tsame preview")
        samples = {"2": pinned, "3": other}
        matches = self.store.match_history(["2\tsame preview", "3\tsame preview"], samples.__getitem__)
        self.assertEqual(matches, {"2\tsame preview": pin_id})

    def test_streamed_match_needs_all_bytes_and_successful_exit(self):
        import os
        decoder = Path(self.temp.name) / "cliphist"
        decoder.write_text("#!/bin/sh\nread id\nhead -c 524289 /dev/zero\ntest \"$id\" = 2\n")
        decoder.chmod(0o700)
        pin_id = self.store.pin(bytes(524289), "1\timage")
        with patch.dict(os.environ, PATH=str(decoder.parent) + os.pathsep + os.environ["PATH"]):
            matches = self.store.match_history(["2\timage", "3\timage"])
        self.assertEqual(matches, {"2\timage": pin_id})

    def test_listing_still_checks_each_file_for_symlink_escape(self):
        self.store.pin(b"first")
        self.store.pin(b"second")
        file = Path(self.store.list()[-1]["path"])
        file.unlink()
        file.symlink_to(self.root.parent / "outside")
        with self.assertRaises(pins.PinError):
            self.store.list()

    def test_list_paths_are_not_saved_in_the_index(self):
        self.store.pin(b"hello")
        self.assertTrue(Path(self.store.list()[0]["path"]).is_file())
        self.assertNotIn("path", self.store.load()[0])

    def test_reused_history_id_is_not_mistaken_for_saved_content(self):
        self.store.pin(b"original complete content", "1\tsame preview")
        matches = self.store.match_history(["1\tsame preview"], lambda _: b"other complete content")
        self.assertEqual(matches, {})

    def test_match_history_empty_store_and_no_candidates_skip_decode(self):
        calls = []
        self.assertEqual(self.store.match_history(["1\talpha"], lambda i: calls.append(i) or b"x"), {})
        self.assertEqual(calls, [])
        self.store.pin(b"alpha", "1\talpha")
        self.assertEqual(self.store.match_history(["2\tbeta", "not-an-entry"], lambda i: calls.append(i) or b"x"), {})
        self.assertEqual(calls, [])

    def test_match_history_deduplicates_ids_and_parallel_handles_failures(self):
        import os
        log = Path(self.temp.name) / "decode.log"
        data_dir = Path(self.temp.name) / "store"
        data_dir.mkdir()
        bin_dir = Path(self.temp.name) / "bin"
        bin_dir.mkdir()
        pin1 = b"pin-one-payload"
        pin2 = b"pin-two-payload"
        id1 = self.store.pin(pin1, "1\tshared")
        id2 = self.store.pin(pin2, "2\tshared")
        (data_dir / "1").write_bytes(pin1)
        (data_dir / "2").write_bytes(pin2)
        (data_dir / "3").write_bytes(b"different-payload")
        # ID 4 intentionally missing to simulate cliphist eviction during refresh.
        cliphist = bin_dir / "cliphist"
        cliphist.write_text(f"""#!/usr/bin/env python3
import sys
from pathlib import Path
if sys.argv[1:] != ["decode"]:
    sys.exit(2)
ident = sys.stdin.read().strip()
with open({str(log)!r}, "a") as handle:
    handle.write(ident + "\\n")
target = Path({str(data_dir)!r}) / ident
if not target.exists():
    sys.exit(1)
sys.stdout.buffer.write(target.read_bytes())
""")
        cliphist.chmod(0o700)
        entries = ["1\tshared", "1\tshared", "2\tshared", "3\tshared", "4\tshared", "5\tunrelated"]
        with patch.dict(os.environ, PATH=str(bin_dir) + os.pathsep + os.environ["PATH"]):
            matches = self.store.match_history(entries)
            self.assertEqual(matches, {"1\tshared": id1, "2\tshared": id2})
            decoded = log.read_text().splitlines()
            self.assertEqual(sorted(decoded), ["1", "2", "3", "4"])
            # Mutate bytes behind ID 1 while keeping ID and preview identical.
            log.write_text("")
            (data_dir / "1").write_bytes(b"replaced-bytes-same-id")
            matches_after = self.store.match_history(entries)
            self.assertEqual(matches_after, {"2\tshared": id2})
            self.assertIn("1", log.read_text().splitlines())

    @unittest.skipUnless(shutil.which("cliphist"), "cliphist is required")
    def test_real_history_wipe_does_not_delete_pinned_image(self):
        data = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aZ1sAAAAASUVORK5CYII=")
        db = str(Path(self.temp.name) / "history.db")
        subprocess.run(["cliphist", "-db-path", db, "store"], input=data, capture_output=True, check=True)
        listing = subprocess.run(["cliphist", "-db-path", db, "list"], capture_output=True, check=True).stdout
        entry = listing.splitlines()[0]
        identifier = entry.split(b"\t")[0]
        decoded = subprocess.run(["cliphist", "-db-path", db, "decode"], input=identifier, capture_output=True, check=True).stdout
        original_run = subprocess.run
        def run(argv, **kwargs):
            if argv == ["cliphist", "decode"]:
                argv = ["cliphist", "-db-path", db, "decode"]
            return original_run(argv, **kwargs)

        with patch.object(subprocess, "run", side_effect=run):
            pin_id = self.store.pin_history(identifier.decode(), entry.decode())
        self.assertEqual(decoded, data)
        subprocess.run(["cliphist", "-db-path", db, "wipe"], capture_output=True, check=True)
        self.assertEqual(self.store.read(pin_id)[0], data)
        item = self.store.list()[0]
        self.assertEqual(item["mime"], "image/png")
        self.assertEqual(Path(item["path"]).suffix, ".png")


@unittest.skipUnless(shutil.which("qs"), "qs is required for QuickShell pin-match regression tests")
class PinMatchQmlTests(unittest.TestCase):
    @staticmethod
    def _extract_cliphist_sections():
        edits = json.loads((HERE / "clipboard-integration.json").read_text())
        service = next(item["after"] for item in edits if item["path"].endswith("/Cliphist.qml"))
        pin_block = service[
            service.index("    property var pinQueue: []"):
            service.index("    readonly property string pinsHelper:")
        ]
        refresh_block = service[
            service.index("    function refreshPins() {"):
            service.index("    function pinForEntry(")
        ]
        read_block = service[
            service.index("    Process {\n        id: readProc"):
            service.index("    IpcHandler {")
        ]
        return pin_block, refresh_block, read_block

    def _run_qml_case(self, mode, scenario_qml, helper_source=None):
        import os
        pin_block, refresh_block, read_block = self._extract_cliphist_sections()
        with tempfile.TemporaryDirectory(prefix=f"pinmatch-{mode}-") as folder:
            root = Path(folder)
            env_root = root / "env"
            shell_dir = root / "shell"
            for name in ("home", "run", "config", "cache", "data", "state"):
                d = env_root / name
                d.mkdir(parents=True, exist_ok=True)
                if name == "run":
                    os.chmod(d, 0o700)
            shell_dir.mkdir()
            inv_log = root / "invocations.log"
            helper = HERE / "clipboard-pins.py"
            if helper_source is not None:
                helper = root / "fake_pins.py"
                helper.write_text(helper_source)
                helper.chmod(0o700)
            (shell_dir / "GlobalStates.qml").write_text(
                "pragma Singleton\nimport QtQuick\nimport Quickshell\nSingleton { property bool screenLocked: false }\n"
            )
            (shell_dir / "qmldir").write_text("singleton GlobalStates 1.0 GlobalStates.qml\n")
            common = r'''import QtQuick
import Quickshell
import Quickshell.Io
import "."

ShellRoot {
    id: root
    property string cliphistBinary: Quickshell.env("CLIPHIST_BIN") || "cliphist"
    property int historyGeneration: 0
    property var entries: ["1\tshared", "2\thello"]
    property var picker: null
    property list<var> pinnedEntries: [{id: Quickshell.env("PIN_ID") || "pin1", preview: "shared", sources: ["1\tshared"]}]
    readonly property var pinPreviews: {
        const result = new Set();
        for (const pin of pinnedEntries) {
            for (const source of pin.sources ?? []) {
                const tab = source.indexOf("\t");
                if (tab >= 0) result.add(source.slice(tab + 1));
            }
        }
        return result;
    }
    property string pinsHelper: Quickshell.env("HELPER")
    property string invLog: Quickshell.env("INV_LOG")
    QtObject { id: pinMutation; property bool running: false; property bool finalized: true }
    QtObject { id: pinList; property bool running: false; property bool finalized: true }
    function startPinList() {}
    function refresh() {
        if (readProc.busy || readProc.running) { readProc.pending = true; return; }
        readProc.busy = true;
        readProc.gen = root.historyGeneration;
        readProc.running = true;
    }
    function openSession(pinsRequested = true) {
        root.picker = {owner: {}, pinsRequested: pinsRequested};
        if (pinsRequested) root.refreshPins();
    }
    function closeSession() {
        root.picker = null;
    }
'''
            (shell_dir / "shell.qml").write_text(
                common + pin_block + refresh_block + read_block + scenario_qml + "\n}\n"
            )
            env = {
                "PATH": f"{root / 'bin'}:/usr/bin:/bin",
                "HOME": str(env_root / "home"),
                "XDG_CONFIG_HOME": str(env_root / "config"),
                "XDG_CACHE_HOME": str(env_root / "cache"),
                "XDG_DATA_HOME": str(env_root / "data"),
                "XDG_STATE_HOME": str(env_root / "state"),
                "XDG_RUNTIME_DIR": str(env_root / "run"),
                "DBUS_SESSION_BUS_ADDRESS": "",
                "QT_QPA_PLATFORM": "offscreen",
                "HELPER": str(helper),
                "INV_LOG": str(inv_log),
                "TEST_ROOT": str(root),
            }
            proc = subprocess.run(
                ["qs", "-p", str(shell_dir)],
                env=env, text=True, capture_output=True, timeout=12
            )
            lines = [line for line in (proc.stdout + proc.stderr).splitlines() if "TEST_RESULT " in line]
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertEqual(len(lines), 1, proc.stdout + proc.stderr)
            payload = json.loads(lines[0].split("TEST_RESULT ", 1)[1])
            calls = inv_log.read_text().splitlines() if inv_log.exists() else []
            return payload, calls

    def test_closed_and_launcher_only_skip_matching_and_open_dedups_unrelated(self):
        helper = r'''#!/usr/bin/env python3
import json, os, sys
lines = sys.stdin.read().splitlines()
with open(os.environ["INV_LOG"], "a") as handle:
    handle.write(json.dumps(lines) + "\n")
print(json.dumps({line: "pin1" for line in lines if "\tshared" in line}))
'''
        scenario = r'''
    property int step: 0
    property int closedCalls: 0
    property int launcherCalls: 0
    Component.onCompleted: closedBurst.start()
    Timer {
        id: closedBurst; interval: 70; repeat: true
        onTriggered: {
            root.step++;
            root.entries = ["1\tshared", (10 + root.step) + "\tcopy" + root.step];
            if (root.step >= 4) { closedBurst.stop(); afterClosed.start(); }
        }
    }
    Timer {
        id: afterClosed; interval: 120
        onTriggered: {
            // App launcher opens without requesting clipboard pins.
            root.openSession(false);
            root.step = 0;
            launcherBurst.start();
        }
    }
    Timer {
        id: launcherBurst; interval: 70; repeat: true
        onTriggered: {
            root.step++;
            root.entries = ["1\tshared", (20 + root.step) + "\tapp" + root.step];
            if (root.step >= 3) { launcherBurst.stop(); openClipboard.start(); }
        }
    }
    Timer {
        id: openClipboard; interval: 120
        onTriggered: {
            // Switch to clipboard mode, then add unrelated copies.
            root.refreshPins();
            root.step = 0;
            openBurst.start();
        }
    }
    Timer {
        id: openBurst; interval: 140; repeat: true
        onTriggered: {
            root.step++;
            root.entries = ["1\tshared", (30 + root.step) + "\tunrelated" + root.step];
            if (root.step >= 4) { openBurst.stop(); done.start(); }
        }
    }
    Timer {
        id: done; interval: 180
        onTriggered: {
            console.log("TEST_RESULT " + JSON.stringify({
                pinnedHistory: root.pinnedHistory,
                dirty: root.pinMatchDirty
            }));
            Qt.quit();
        }
    }
    Timer { running: true; interval: 5000; onTriggered: Qt.quit() }
'''
        result, calls = self._run_qml_case("gating", scenario, helper_source=helper)
        self.assertEqual(len(calls), 1, f"Expected 1 helper call total, got {calls}")
        self.assertEqual(result["pinnedHistory"], {"1\tshared": "pin1"})
        self.assertFalse(result["dirty"])

    def test_stale_reply_race_discarded_and_fresh_match_accepted(self):
        helper = r'''#!/usr/bin/env python3
import json, os, sys, time
lines = sys.stdin.read().splitlines()
with open(os.environ["INV_LOG"], "a") as handle:
    handle.write(json.dumps(lines) + "\n")
time.sleep(0.18 if any(l.startswith("1\t") for l in lines) else 0.02)
print(json.dumps({line: "pin1" for line in lines if "\tshared" in line}))
'''
        scenario = r'''
    property int staleSeen: 0
    onPinnedHistoryChanged: {
        if (root.pinnedHistory["1\tshared"] && root.entries.indexOf("1\tshared") === -1)
            root.staleSeen++;
    }
    Component.onCompleted: {
        root.openSession(true);
        mutateMidFlight.start();
    }
    // Helper started at ~40ms and sleeps 180ms; mutate at 110ms while in flight.
    Timer {
        id: mutateMidFlight; interval: 110
        onTriggered: {
            root.entries = ["4\tshared", "5\tother"];
            done.start();
        }
    }
    Timer {
        id: done; interval: 360
        onTriggered: {
            console.log("TEST_RESULT " + JSON.stringify({
                staleSeen: root.staleSeen,
                pinnedHistory: root.pinnedHistory
            }));
            Qt.quit();
        }
    }
    Timer { running: true; interval: 5000; onTriggered: Qt.quit() }
'''
        result, calls = self._run_qml_case("race", scenario, helper_source=helper)
        self.assertEqual(result["staleSeen"], 0)
        self.assertEqual(result["pinnedHistory"], {"4\tshared": "pin1"})
        self.assertEqual(len(calls), 2)

    def test_cancel_and_rapid_reopen_discard_old_session_reply(self):
        helper = r'''#!/usr/bin/env python3
import json, os, sys, time
lines = sys.stdin.read().splitlines()
call_index = 0
if os.path.exists(os.environ["INV_LOG"]):
    call_index = len(open(os.environ["INV_LOG"]).read().splitlines())
with open(os.environ["INV_LOG"], "a") as handle:
    handle.write(f"{call_index}:" + json.dumps(lines) + "\n")
if call_index == 0:
    time.sleep(0.22)
    print(json.dumps({"1\tshared": "pin1"}))
else:
    time.sleep(0.02)
    print(json.dumps({"4\tshared": "pin1"}))
'''
        # Part A: cancel closes picker before slow reply returns; no rerun while closed.
        cancel_scenario = r'''
    property int acceptedWhileClosed: 0
    onPinnedHistoryChanged: {
        if (!root.picker && Object.keys(root.pinnedHistory).length)
            root.acceptedWhileClosed++;
    }
    Component.onCompleted: {
        root.openSession(true);
        cancelPicker.start();
    }
    Timer {
        id: cancelPicker; interval: 100
        onTriggered: {
            root.closeSession();
            // Trigger pending churn while closed.
            root.entries = ["4\tshared"];
            done.start();
        }
    }
    Timer {
        id: done; interval: 320
        onTriggered: {
            console.log("TEST_RESULT " + JSON.stringify({
                acceptedWhileClosed: root.acceptedWhileClosed,
                pinnedHistory: root.pinnedHistory,
                pending: root.pinMatchPending
            }));
            Qt.quit();
        }
    }
    Timer { running: true; interval: 5000; onTriggered: Qt.quit() }
'''
        cancel_res, cancel_calls = self._run_qml_case("cancel", cancel_scenario, helper_source=helper)
        self.assertEqual(cancel_res["acceptedWhileClosed"], 0)
        self.assertEqual(cancel_res["pinnedHistory"], {})
        self.assertFalse(cancel_res["pending"])
        self.assertEqual(len(cancel_calls), 1)

        # Part B: rapid close + reopen while session 1 helper is still running.
        reopen_scenario = r'''
    property int staleSeen: 0
    onPinnedHistoryChanged: {
        if (root.pinnedHistory["1\tshared"] && root.entries.indexOf("1\tshared") === -1)
            root.staleSeen++;
    }
    Component.onCompleted: {
        root.openSession(true);
        reopenPicker.start();
    }
    Timer {
        id: reopenPicker; interval: 100
        onTriggered: {
            root.closeSession();
            root.entries = ["4\tshared"];
            root.openSession(true);
            done.start();
        }
    }
    Timer {
        id: done; interval: 420
        onTriggered: {
            console.log("TEST_RESULT " + JSON.stringify({
                staleSeen: root.staleSeen,
                pinnedHistory: root.pinnedHistory
            }));
            Qt.quit();
        }
    }
    Timer { running: true; interval: 5000; onTriggered: Qt.quit() }
'''
        reopen_res, reopen_calls = self._run_qml_case("reopen-rapid", reopen_scenario, helper_source=helper)
        self.assertEqual(reopen_res["staleSeen"], 0)
        self.assertEqual(reopen_res["pinnedHistory"], {"4\tshared": "pin1"})
        self.assertEqual(len(reopen_calls), 2)

    def test_changed_bytes_same_id_and_preview_rejected_on_reopen_and_refresh(self):
        replaced_payload = b"tampered-bytes-same-id"
        scenario_reopen = r'''
    property var firstMatch: null
    Process { id: mutate; command: ["python3", Quickshell.env("MUTATE")] }
    Component.onCompleted: {
        root.entries = ["1\tshared"];
        root.openSession(true);
        afterFirst.start();
    }
    Timer {
        id: afterFirst; interval: 260
        onTriggered: {
            root.firstMatch = Object.assign({}, root.pinnedHistory);
            root.closeSession();
            mutate.running = true;
            reopen.start();
        }
    }
    Timer {
        id: reopen; interval: 150
        onTriggered: {
            root.openSession(true);
            done.start();
        }
    }
    Timer {
        id: done; interval: 280
        onTriggered: {
            console.log("TEST_RESULT " + JSON.stringify({
                firstMatch: root.firstMatch,
                secondMatch: root.pinnedHistory
            }));
            Qt.quit();
        }
    }
    Timer { running: true; interval: 5000; onTriggered: Qt.quit() }
'''
        self._assert_same_id_case(scenario_reopen, "same-id-reopen", replaced_payload)

        scenario_refresh = r'''
    property var firstMatch: null
    Process { id: mutate; command: ["python3", Quickshell.env("MUTATE")] }
    Component.onCompleted: {
        root.entries = ["1\tshared"];
        root.openSession(true);
        afterFirst.start();
    }
    Timer {
        id: afterFirst; interval: 260
        onTriggered: {
            root.firstMatch = Object.assign({}, root.pinnedHistory);
            mutate.running = true;
            triggerRefresh.start();
        }
    }
    Timer {
        id: triggerRefresh; interval: 120
        onTriggered: {
            // Same listing string ("1\tshared"), different bytes behind ID 1.
            root.refresh();
            done.start();
        }
    }
    Timer {
        id: done; interval: 320
        onTriggered: {
            console.log("TEST_RESULT " + JSON.stringify({
                firstMatch: root.firstMatch,
                secondMatch: root.pinnedHistory
            }));
            Qt.quit();
        }
    }
    Timer { running: true; interval: 5000; onTriggered: Qt.quit() }
'''
        self._assert_same_id_case(scenario_refresh, "same-id-refresh", replaced_payload)

    def _assert_same_id_case(self, scenario, mode, replaced_payload):
        import os
        pin_block, refresh_block, read_block = self._extract_cliphist_sections()
        with tempfile.TemporaryDirectory(prefix=f"pinmatch-{mode}-") as folder:
            root = Path(folder)
            env_root = root / "env"
            shell_dir = root / "shell"
            for name in ("home", "run", "config", "cache", "data", "state"):
                d = env_root / name
                d.mkdir(parents=True, exist_ok=True)
                if name == "run":
                    os.chmod(d, 0o700)
            shell_dir.mkdir()
            pin_root = root / "pins"
            store = pins.PinStore(pin_root)
            pin_payload = b"authentic-pinned-bytes"
            pin_id = store.pin(pin_payload, "1\tshared")
            data_dir = root / "store"
            data_dir.mkdir()
            (data_dir / "1").write_bytes(pin_payload)
            bin_dir = root / "bin"
            bin_dir.mkdir()
            cliphist = bin_dir / "cliphist"
            cliphist.write_text(f"""#!/usr/bin/env python3
import sys
from pathlib import Path
if sys.argv[1:] == ["list"]:
    sys.stdout.write("1\\tshared\\n")
elif sys.argv[1:] == ["decode"]:
    ident = sys.stdin.read().strip()
    sys.stdout.buffer.write((Path({str(data_dir)!r}) / ident).read_bytes())
else:
    sys.exit(2)
""")
            cliphist.chmod(0o700)
            mutator = root / "mutate.py"
            mutator.write_text(f"""#!/usr/bin/env python3
from pathlib import Path
Path({str(data_dir / '1')!r}).write_bytes({replaced_payload!r})
""")
            mutator.chmod(0o700)
            (shell_dir / "GlobalStates.qml").write_text(
                "pragma Singleton\nimport QtQuick\nimport Quickshell\nSingleton { property bool screenLocked: false }\n"
            )
            (shell_dir / "qmldir").write_text("singleton GlobalStates 1.0 GlobalStates.qml\n")
            common = r'''import QtQuick
import Quickshell
import Quickshell.Io
import "."

ShellRoot {
    id: root
    property string cliphistBinary: Quickshell.env("CLIPHIST_BIN")
    property int historyGeneration: 0
    property var entries: ["1\tshared"]
    property var picker: null
    property list<var> pinnedEntries: [{id: Quickshell.env("PIN_ID"), preview: "shared", sources: ["1\tshared"]}]
    readonly property var pinPreviews: {
        const result = new Set();
        for (const pin of pinnedEntries) {
            for (const source of pin.sources ?? []) {
                const tab = source.indexOf("\t");
                if (tab >= 0) result.add(source.slice(tab + 1));
            }
        }
        return result;
    }
    property string pinsHelper: Quickshell.env("HELPER")
    QtObject { id: pinMutation; property bool running: false; property bool finalized: true }
    QtObject { id: pinList; property bool running: false; property bool finalized: true }
    function startPinList() {}
    function refresh() {
        if (readProc.busy || readProc.running) { readProc.pending = true; return; }
        readProc.busy = true;
        readProc.gen = root.historyGeneration;
        readProc.running = true;
    }
    function openSession(pinsRequested = true) {
        root.picker = {owner: {}, pinsRequested: pinsRequested};
        if (pinsRequested) root.refreshPins();
    }
    function closeSession() {
        root.picker = null;
    }
'''
            (shell_dir / "shell.qml").write_text(common + pin_block + refresh_block + read_block + scenario + "\n}\n")
            env = {
                "PATH": f"{bin_dir}:/usr/bin:/bin",
                "HOME": str(env_root / "home"),
                "XDG_CONFIG_HOME": str(env_root / "config"),
                "XDG_CACHE_HOME": str(env_root / "cache"),
                "XDG_DATA_HOME": str(env_root / "data"),
                "XDG_STATE_HOME": str(env_root / "state"),
                "XDG_RUNTIME_DIR": str(env_root / "run"),
                "DBUS_SESSION_BUS_ADDRESS": "",
                "QT_QPA_PLATFORM": "offscreen",
                "HELPER": str(HERE / "clipboard-pins.py"),
                "CLIPHIST_BIN": str(cliphist),
                "CLIPBOARD_PIN_ROOT": str(pin_root),
                "PIN_ID": pin_id,
                "MUTATE": str(mutator),
            }
            proc = subprocess.run(["qs", "-p", str(shell_dir)], env=env, text=True, capture_output=True, timeout=12)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            line = next(l for l in (proc.stdout + proc.stderr).splitlines() if "TEST_RESULT " in l)
            result = json.loads(line.split("TEST_RESULT ", 1)[1])
            self.assertEqual(result["firstMatch"], {"1\tshared": pin_id})
            self.assertEqual(result["secondMatch"], {})

    def test_failed_helper_clears_stale_state_and_retries_on_reopen(self):
        helper = r'''#!/usr/bin/env python3
import json, os, sys
lines = sys.stdin.read().splitlines()
count = 0
if os.path.exists(os.environ["INV_LOG"]):
    count = len(open(os.environ["INV_LOG"]).read().splitlines())
with open(os.environ["INV_LOG"], "a") as handle:
    handle.write(f"{count}:" + json.dumps(lines) + "\n")
if count == 0:
    print(json.dumps({"1\tshared": "pin1"}))
elif count == 1:
    # Emit valid JSON but fail with non-zero exit code; must be rejected!
    print(json.dumps({"1\tshared": "pin1"}))
    sys.exit(1)
elif count == 2:
    # Exit 0 with non-object JSON; must be rejected!
    print("[]")
elif count == 3:
    # Exit 0 with malformed JSON; must be rejected!
    print("{broken")
else:
    print(json.dumps({"1\tshared": "pin1"}))
'''
        scenario = r'''
    property var steps: ({})
    Component.onCompleted: {
        root.openSession(true);
        step1.start();
    }
    Timer {
        id: step1; interval: 180
        onTriggered: {
            root.steps.ok1 = Object.assign({}, root.pinnedHistory);
            // Force a rerun that exits non-zero.
            root.invalidatePinMatch(true);
            step2.start();
        }
    }
    Timer {
        id: step2; interval: 180
        onTriggered: {
            root.steps.failExit = Object.assign({}, root.pinnedHistory);
            root.steps.dirtyAfterFail = root.pinMatchDirty;
            root.steps.keyAfterFail = root.lastPinMatchKey;
            // Reopen; helper returns "[]" (invalid shape).
            root.closeSession();
            root.openSession(true);
            step3.start();
        }
    }
    Timer {
        id: step3; interval: 180
        onTriggered: {
            root.steps.failShape = Object.assign({}, root.pinnedHistory);
            root.steps.dirtyAfterShape = root.pinMatchDirty;
            // Reopen; helper returns malformed JSON.
            root.closeSession();
            root.openSession(true);
            step4.start();
        }
    }
    Timer {
        id: step4; interval: 180
        onTriggered: {
            root.steps.failJson = Object.assign({}, root.pinnedHistory);
            root.steps.dirtyAfterJson = root.pinMatchDirty;
            // Reopen again; helper recovers.
            root.closeSession();
            root.openSession(true);
            done.start();
        }
    }
    Timer {
        id: done; interval: 180
        onTriggered: {
            root.steps.recovered = Object.assign({}, root.pinnedHistory);
            console.log("TEST_RESULT " + JSON.stringify(root.steps));
            Qt.quit();
        }
    }
    Timer { running: true; interval: 5000; onTriggered: Qt.quit() }
'''
        result, calls = self._run_qml_case("helper-failure", scenario, helper_source=helper)
        self.assertEqual(len(calls), 5)
        self.assertEqual(result["ok1"], {"1\tshared": "pin1"})
        self.assertEqual(result["failExit"], {})
        self.assertTrue(result["dirtyAfterFail"])
        self.assertEqual(result["keyAfterFail"], "")
        self.assertEqual(result["failShape"], {})
        self.assertTrue(result["dirtyAfterShape"])
        self.assertEqual(result["failJson"], {})
        self.assertTrue(result["dirtyAfterJson"])
        self.assertEqual(result["recovered"], {"1\tshared": "pin1"})


class IntegrationManifestTests(unittest.TestCase):
    def test_prior_hashes_and_customizations_are_preserved(self):
        import hashlib
        edits = {item["path"]: item for item in json.loads((HERE / "clipboard-integration.json").read_text())}
        expected_prior = {
            "quickshell/ii/services/Cliphist.qml": "fc02e6450addd88e39c7ab0dcea8680ef5e141ff5d7d7be3ebaf662ffbe1b2c1",
            "quickshell/ii/services/LauncherSearch.qml": "ddd2a4c90a1b",
            "quickshell/ii/modules/waffle/startMenu/WaffleStartMenu.qml": "bfc778fc903e",
        }
        for path, prefix in expected_prior.items():
            hashes = edits[path].get("previousHashes", [])
            self.assertTrue(any(h.startswith(prefix) for h in hashes), f"Missing prior hash {prefix} in {path}")
        overview = edits["quickshell/ii/modules/ii/overview/Overview.qml"]["after"]
        waffle = edits["quickshell/ii/modules/waffle/startMenu/WaffleStartMenu.qml"]["after"]
        self.assertNotIn("capturePasteTarget", overview)
        self.assertNotIn("onPasteTargetCaptured", overview)
        self.assertIn("Cliphist.beginPicker(overviewScope", overview)
        self.assertIn("Cliphist.closePicker(overviewScope)", overview)
        self.assertNotIn("capturePasteTarget", waffle)
        self.assertNotIn("onPasteTargetCaptured", waffle)
        # Preserve layout-specific unrelated customizations in Overview.qml and SearchItem.qml.
        search_item = edits["quickshell/ii/modules/ii/overview/SearchItem.qml"]["after"]
        if "spacing: -8" in overview:
            # End-4 layout
            self.assertIn('visible: (panelWindow.searchingText == "")', overview)
            self.assertTrue(edits["quickshell/ii/modules/ii/overview/Overview.qml"].get("previous"))
            self.assertTrue(
                any(h.startswith("958034a6bf52") for h in edits["quickshell/ii/modules/ii/overview/Overview.qml"].get("previousHashes", []))
            )
            self.assertNotIn("readonly property string outcome:", search_item)
        else:
            # dots-hyprland layout
            self.assertIn("spacing: -6", overview)
            self.assertIn("!searchWidget.browsingApps", overview)
            self.assertIn("readonly property string outcome:", search_item)
        # Verify exact hash format for all previousHashes entries.
        for path, item in edits.items():
            for h in item.get("previousHashes", []):
                self.assertEqual(len(h), 64, f"Invalid hash length in {path}: {h}")
                int(h, 16)
            self.assertNotEqual(hashlib.sha256(item["after"].encode()).hexdigest(), hashlib.sha256(item["before"].encode()).hexdigest())

    def test_manifest_upgrade_from_previous_hashes_and_rejects_unknown(self):
        import hashlib
        raw = json.loads((HERE / "clipboard-integration.json").read_text())
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            config = root / "config"
            backups = root / "backups"
            for item in raw:
                target = config / item["path"]
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(item["before"])
            # Upgrade from End-4 previous[0] if present.
            overview = next(i for i in raw if i["path"].endswith("/Overview.qml"))
            if overview.get("previous"):
                (config / overview["path"]).write_text(overview["previous"][0])
            custom.install(config, backups)
            self.assertEqual(custom.plan(config), [])
            # Unknown local edit must stop plan().
            cliphist = next(i for i in raw if i["path"].endswith("/Cliphist.qml"))
            (config / cliphist["path"]).write_text(cliphist["after"] + "\n// unknown edit\n")
            with self.assertRaises(custom.CompatibilityError):
                custom.plan(config)


@unittest.skipUnless(shutil.which("qs"), "qs is required for integrated QML clipboard session tests")
class CliphistSessionQmlTests(unittest.TestCase):
    @staticmethod
    def _stage_shell(root: Path, scenario_qml: str, *, include_overview=False, include_waffle=False,
                     cliphist_script=None, pins_script=None, extra_env=None, delay_collectors=False):
        import os
        edits = {item["path"]: item["after"] for item in json.loads((HERE / "clipboard-integration.json").read_text())}
        env_root = root / "env"
        shell_dir = root / "shell"
        bin_dir = root / "bin"
        for name in ("home", "run", "config", "cache", "data", "state"):
            d = env_root / name
            d.mkdir(parents=True, exist_ok=True)
            if name == "run":
                os.chmod(d, 0o700)
        bin_dir.mkdir(exist_ok=True)
        shell_dir.mkdir(exist_ok=True)
        scripts_dir = env_root / "config/hypr/custom/scripts"
        scripts_dir.mkdir(parents=True, exist_ok=True)
        if pins_script is None:
            shutil.copy2(HERE / "clipboard-pins.py", scripts_dir / "clipboard-pins.py")
        else:
            helper = scripts_dir / "clipboard-pins.py"
            helper.write_text(pins_script)
            helper.chmod(0o700)
        if cliphist_script is not None:
            ch = bin_dir / "cliphist"
            ch.write_text(cliphist_script)
            ch.chmod(0o700)
        notify = bin_dir / "notify-send"
        notify.write_text("#!/bin/sh\nexit 0\n")
        notify.chmod(0o700)

        def write(rel, content):
            p = shell_dir / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(content)

        def adapt_headless_window(src):
            # Replace only Wayland/PanelWindow display chrome so all QML session
            # logic (toggleClipboard, toggleEmojis, IPC, Connections, destruction)
            # runs verbatim under QT_QPA_PLATFORM=offscreen.
            src = src.replace("import Quickshell.Wayland\n", "")
            src = src.replace("import Quickshell.Hyprland\n", "")
            src = src.replace("import Qt.labs.synchronizer\n", "")
            src = src.replace("PanelWindow {", "Item {")
            src = src.replace("Region {", "Item { property var item;")
            src = src.replace("HyprlandFocusGrab {", "Item { signal cleared(); property bool active; property var windows;")
            src = re.sub(r"Item \{ signal cleared\(\); property bool active; property var windows;\n(\s+)id: focusGrab\n\s+active: true\n\s+windows: \[panelWindow\]",
                         r"Item { signal cleared()\n\1id: focusGrab\n\1property bool active: true\n\1property var windows: [panelWindow]", src)
            src = src.replace("WlrLayershell.namespace:", "property string _wlrNs:")
            src = src.replace("WlrLayershell.layer:", "property int _wlrLayer:")
            src = src.replace("WlrLayershell.keyboardFocus:", "property int _wlrKf:")
            src = src.replace("WlrLayer.Top", "0")
            src = src.replace("WlrKeyboardFocus.OnDemand", "1")
            src = src.replace("WlrKeyboardFocus.None", "0")
            src = src.replace("exclusiveZone: 0", "property int _ez: 0")
            src = src.replace('color: "transparent"', 'property string _color: "transparent"')
            src = src.replace("mask: ", "property var _mask: ")
            src = src.replace("Synchronizer on searchingText {\n                    property alias source: panelWindow.searchingText\n                }", "Binding { target: panelWindow; property: 'searchingText'; value: searchWidget.searchingText }")
            src = src.replace("readonly property HyprlandMonitor monitor: Hyprland.monitorFor(panelWindow.screen)", "readonly property var monitor: ({id: 1})")
            src = src.replace("property bool monitorIsFocused: (Hyprland.focusedMonitor?.id == monitor?.id)", "property bool monitorIsFocused: true")
            src = src.replace("anchors {\n            top: true\n            bottom: true\n            left: true\n            right: true\n        }", "property var _anchors: ({top: true, bottom: true, left: true, right: true})")
            src = src.replace("anchors {\n                bottom: Config.options.waffles.bar.bottom\n                top: !Config.options.waffles.bar.bottom\n                left: Config.options.waffles.bar.leftAlignApps\n            }", "property var _anchors: ({})")
            src = src.replace("property var screen", "property var screen: ({})")
            src = src.replace("screen: panelWindow.screen", "screen: ({})")
            src = src.replace("GlobalShortcut {", "QtObject {\n        signal pressed()\n        signal released()\n        property string name\n        property string description")
            # Ensure panelWindow has a dummy screen property
            src = src.replace('property string searchingText: ""', 'property string searchingText: ""\n        property var screen: ({})')
            # Wrap Scope with Item? Scope works natively in Quickshell headless.
            return src

        # Real integrated QML files from clipboard-integration.json
        service = edits["quickshell/ii/services/Cliphist.qml"]
        if delay_collectors:
            # Qt closes the child's pipe at process exit, even if a grandchild
            # inherited it. Delay the collector callback itself to exercise
            # exit-before-collector order without relying on orphaned writers.
            for owner in ("pinMatch", "readProc"):
                marker = "onStreamFinished: {\n                " + owner + ".stdoutDone = true;"
                assert marker in service
                service = service.replace(marker, "onStreamFinished: delayed" + owner + ".start()\n"
                                          "            function deliver() {\n                " + owner + ".stdoutDone = true;")
                service = service.replace("    id: root", "    id: root\n    Timer { id: delayed" + owner +
                                          "; interval: 240; onTriggered: " + owner + ".stdout.deliver() }", 1)
        write("services/Cliphist.qml", service)
        write("services/LauncherSearch.qml", edits["quickshell/ii/services/LauncherSearch.qml"])
        if include_overview:
            write("modules/ii/overview/Overview.qml", adapt_headless_window(edits["quickshell/ii/modules/ii/overview/Overview.qml"]))
        if include_waffle:
            write("modules/waffle/startMenu/WaffleStartMenu.qml", adapt_headless_window(edits["quickshell/ii/modules/waffle/startMenu/WaffleStartMenu.qml"]))

        # Minimal stubs for unrelated shell singletons/widgets
        write("GlobalStates.qml", """pragma Singleton
import QtQuick
import Quickshell
Singleton {
    property bool overviewOpen: false
    property bool searchOpen: false
    property bool screenLocked: false
    property bool superReleaseMightTrigger: false
}
""")
        write("qmldir", "module qs\nsingleton GlobalStates 1.0 GlobalStates.qml\n")
        write("services/qmldir", "module qs.services\nsingleton Cliphist 1.0 Cliphist.qml\nsingleton LauncherSearch 1.0 LauncherSearch.qml\nsingleton AppSearch 1.0 AppSearch.qml\nsingleton Emojis 1.0 Emojis.qml\nsingleton Network 1.0 Network.qml\nsingleton Translation 1.0 Translation.qml\n")
        write("services/AppSearch.qml", "pragma Singleton\nimport QtQuick\nimport Quickshell\nSingleton { signal listChanged(); function fuzzyQuery(q) { return []; } }\n")
        write("services/Emojis.qml", "pragma Singleton\nimport QtQuick\nimport Quickshell\nSingleton { function fuzzyQuery(q) { return []; } }\n")
        write("services/Network.qml", 'pragma Singleton\nimport QtQuick\nimport Quickshell\nSingleton { property string networkName: "" }\n')
        write("services/Translation.qml", "pragma Singleton\nimport QtQuick\nimport Quickshell\nSingleton { function tr(s) { return s; } }\n")
        write("modules/common/qmldir", "module qs.modules.common\nsingleton Config 1.0 Config.qml\nsingleton Directories 1.0 Directories.qml\n")
        write("modules/common/Config.qml", """pragma Singleton
import QtQuick
import Quickshell
Singleton {
    property var options: ({
        panelFamily: "ii",
        search: {
            sloppy: false,
            nonAppResultDelay: 1000,
            engineBaseUrl: "https://example.invalid/?q=",
            excludedSites: [],
            prefix: {
                action: "/", app: ">", clipboard: ";", emojis: ":",
                math: "=", shellCommand: "$", webSearch: "?",
                showDefaultActionsWithoutPrefix: false
            }
        },
        overview: { enable: true },
        workSafety: { enable: { clipboard: false }, triggerCondition: { networkNameKeywords: [], linkKeywords: [] } },
        hacks: { arbitraryRaceConditionDelay: 5000 },
        apps: { terminal: "xterm" },
        waffles: { bar: { bottom: false, leftAlignApps: false } },
        dock: { pinnedApps: [] },
        launcher: { pinnedApps: [] }
    })
}
""")
        write("modules/common/Directories.qml", f"""pragma Singleton
import QtQuick
import Quickshell
Singleton {{
    property string config: "file://{env_root / 'config'}"
    property string userActions: "file://{env_root / 'config/actions'}"
    property string wallpaperSwitchScriptPath: "/bin/false"
}}
""")
        (env_root / "config/actions").mkdir(parents=True, exist_ok=True)
        write("modules/common/functions/qmldir", "module qs.modules.common.functions\nsingleton FileUtils 1.0 FileUtils.qml\nsingleton Fuzzy 1.0 Fuzzy.qml\nsingleton Levendist 1.0 Levendist.qml\nsingleton StringUtils 1.0 StringUtils.qml\n")
        write("modules/common/functions/FileUtils.qml", 'pragma Singleton\nimport QtQuick\nimport Quickshell\nSingleton { function trimFileProtocol(s) { return String(s).replace(/^file:\\/\\//, ""); } }\n')
        write("modules/common/functions/Fuzzy.qml", 'pragma Singleton\nimport QtQuick\nimport Quickshell\nSingleton { function prepare(s) { return String(s); } function go(q, list, opts) { return list.filter(item => String(item[opts?.key || "name"] || "").toLowerCase().includes(String(q).toLowerCase())).map(obj => ({obj})); } }\n')
        write("modules/common/functions/Levendist.qml", "pragma Singleton\nimport QtQuick\nimport Quickshell\nSingleton { function computeTextMatchScore() { return 0; } }\n")
        write("modules/common/functions/StringUtils.qml", """pragma Singleton
import QtQuick
import Quickshell
Singleton {
    function cleanPrefix(s, p) { return s.startsWith(p) ? s.slice(p.length) : s; }
    function cleanCliphistEntry(s) { return s.replace(/^\\d+\\t/, ""); }
    function shellSingleQuoteEscape(s) { return String(s).replace(/'/g, "'\\\\''"); }
    function stringListContainsSubstring() { return false; }
}
""")
        write("modules/common/models/qmldir", "module qs.modules.common.models\nLauncherSearchResult 1.0 LauncherSearchResult.qml\n")
        write("modules/common/models/LauncherSearchResult.qml", """import QtQuick
QtObject {
    enum IconType { Material, System, Text }
    enum FontType { Normal, Monospace }
    property string key: ""
    property string name: ""
    property string verb: ""
    property string type: ""
    property string iconName: ""
    property int iconType: LauncherSearchResult.IconType.Material
    property int fontType: 0
    property var execute: function() {}
    property string comment: ""
    property bool runInTerminal: false
    property string genericName: ""
    property var keywords: []
    property var actions: []
}
""")
        write("modules/common/widgets/qmldir", "module qs.modules.common.widgets\nOverviewWidget 1.0 OverviewWidget.qml\nSearchWidget 1.0 SearchWidget.qml\nStartMenuContent 1.0 StartMenuContent.qml\nsingleton GlobalFocusGrab 1.0 GlobalFocusGrab.qml\n")
        write("modules/common/widgets/OverviewWidget.qml", "import QtQuick\nItem { property var screen }\n")
        write("modules/common/widgets/GlobalFocusGrab.qml", "pragma Singleton\nimport QtQuick\nimport Quickshell\nSingleton { signal dismissed(); function addDismissable(w) {} function dismiss() {} }\n")
        write("modules/common/widgets/SearchWidget.qml", """import QtQuick
import qs.services
Item {
    property string searchingText: LauncherSearch.query
    property bool browsingApps: false
    Connections {
        target: LauncherSearch
        function onQueryChanged() { searchingText = LauncherSearch.query; }
    }
    function disableExpandAnimation() {}
    function cancelSearch() { searchingText = ""; LauncherSearch.query = ""; }
    function setSearchingText(t) { searchingText = t; LauncherSearch.query = t; }
    function focusFirstItem() {}
}
""")
        write("modules/common/widgets/StartMenuContent.qml", "import QtQuick\nItem { signal closed(); function close() { closed(); } }\n")
        write("shell.qml", scenario_qml)

        env = {
            "PATH": f"{bin_dir}:/usr/bin:/bin",
            "HOME": str(env_root / "home"),
            "XDG_CONFIG_HOME": str(env_root / "config"),
            "XDG_CACHE_HOME": str(env_root / "cache"),
            "XDG_DATA_HOME": str(env_root / "data"),
            "XDG_STATE_HOME": str(env_root / "state"),
            "XDG_RUNTIME_DIR": str(env_root / "run"),
            "DBUS_SESSION_BUS_ADDRESS": "",
            "QT_QPA_PLATFORM": "offscreen",
            "HYPRLAND_INSTANCE_SIGNATURE": "synthetic-test",
            "TEST_ROOT": str(root),
        }
        if extra_env:
            env.update(extra_env)
        return shell_dir, env_root, env

    def _run_staged(self, mode, scenario_qml, **kwargs):
        with tempfile.TemporaryDirectory(prefix=f"cliphist-sess-{mode}-") as folder:
            root = Path(folder)
            shell_dir, env_root, env = self._stage_shell(root, scenario_qml, **kwargs)
            proc = subprocess.run(["qs", "-p", str(shell_dir)], env=env, text=True, capture_output=True, timeout=15)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            lines = [line for line in (proc.stdout + proc.stderr).splitlines() if "TEST_RESULT " in line]
            self.assertEqual(len(lines), 1, proc.stdout + proc.stderr)
            return json.loads(lines[0].split("TEST_RESULT ", 1)[1]), root

    def _run_staged_with_socket(self, mode, scenario_qml, **kwargs):
        import socket, threading
        with tempfile.TemporaryDirectory(prefix=f"cliphist-sock-{mode}-") as folder:
            root = Path(folder)
            shell_dir, env_root, env = self._stage_shell(root, scenario_qml, **kwargs)
            sock_dir = env_root / "run/hypr/synthetic-test"
            sock_dir.mkdir(parents=True, exist_ok=True)
            sock_path = sock_dir / ".socket.sock"
            stop = threading.Event()
            delay_box = [0.0]
            requests = []
            win = {"address": "0x123", "pid": 4242, "stableId": "abcd", "mapped": True}

            def serve():
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server:
                    server.bind(str(sock_path))
                    server.listen(8)
                    server.settimeout(0.05)
                    while not stop.is_set():
                        try:
                            conn, _ = server.accept()
                        except socket.timeout:
                            continue
                        except OSError:
                            break
                        with conn:
                            req = conn.recv(1024).decode(errors="replace")
                            requests.append(req)
                            if delay_box[0]:
                                stop.wait(delay_box[0])
                            try:
                                conn.sendall(json.dumps(win).encode())
                            except OSError:
                                pass

            thread = threading.Thread(target=serve, daemon=True)
            thread.start()
            try:
                proc = subprocess.run(["qs", "-p", str(shell_dir)], env=env, text=True, capture_output=True, timeout=15)
            finally:
                stop.set()
                thread.join(timeout=2)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            lines = [line for line in (proc.stdout + proc.stderr).splitlines() if "TEST_RESULT " in line]
            self.assertEqual(len(lines), 1, proc.stdout + proc.stderr)
            return json.loads(lines[0].split("TEST_RESULT ", 1)[1]), requests

    def test_refresh_re_verifies_bytes_when_unrelated_row_added(self):
        with tempfile.TemporaryDirectory(prefix="cliphist-reverify-") as folder:
            root = Path(folder)
            pin_root = root / "pins"
            store = pins.PinStore(pin_root)
            pin_payload = b"authentic-pinned-bytes"
            pin_id = store.pin(pin_payload, "1\tshared")
            state = root / "state.json"
            state.write_text(json.dumps({"rows": ["1\tshared"], "payloads": {"1": pin_payload.decode()}}))
            cliphist = """#!/usr/bin/env python3
import json, os, sys
state = json.loads(open(os.environ["STATE_FILE"]).read())
if sys.argv[1:] == ["list"]:
    sys.stdout.write("\\n".join(state["rows"]) + "\\n")
elif sys.argv[1:] == ["decode"]:
    ident = sys.stdin.read().strip()
    sys.stdout.write(state["payloads"][ident])
else:
    sys.exit(2)
"""
            mutator = root / "mutate.py"
            mutator.write_text("""#!/usr/bin/env python3
import json, os
path = os.environ["STATE_FILE"]
state = json.loads(open(path).read())
state["rows"] = ["1\\tshared", "2\\tunrelated"]
state["payloads"]["1"] = "replaced-bytes-same-id-and-preview"
open(path, "w").write(json.dumps(state))
""")
            mutator.chmod(0o700)
            scenario = """import QtQuick
import Quickshell
import Quickshell.Io
import qs
import qs.services

ShellRoot {
    id: root
    property var ownerObj: ({name: "owner"})
    property var firstMatch: null
    Process { id: mutate; command: ["python3", Quickshell.env("MUTATE")] }
    Component.onCompleted: {
        Cliphist.beginPicker(root.ownerObj, () => {});
        Cliphist.refresh();
        afterFirst.start();
    }
    Timer {
        id: afterFirst; interval: 320
        onTriggered: {
            root.firstMatch = Object.assign({}, Cliphist.pinnedHistory);
            mutate.running = true;
            doRefresh.start();
        }
    }
    Timer {
        id: doRefresh; interval: 100
        onTriggered: {
            Cliphist.refresh();
            done.start();
        }
    }
    Timer {
        id: done; interval: 380
        onTriggered: {
            console.log("TEST_RESULT " + JSON.stringify({
                firstMatch: root.firstMatch,
                entries: Cliphist.entries,
                secondMatch: Cliphist.pinnedHistory,
                lastKey: Cliphist.lastPinMatchKey
            }));
            Qt.quit();
        }
    }
    Timer { running: true; interval: 5000; onTriggered: Qt.quit() }
}
"""
            shell_dir, env_root, env = self._stage_shell(
                root, scenario, cliphist_script=cliphist,
                extra_env={"CLIPBOARD_PIN_ROOT": str(pin_root), "STATE_FILE": str(state), "MUTATE": str(mutator)},
            )
            proc = subprocess.run(["qs", "-p", str(shell_dir)], env=env, text=True, capture_output=True, timeout=15)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            line = next(l for l in (proc.stdout + proc.stderr).splitlines() if "TEST_RESULT " in l)
            result = json.loads(line.split("TEST_RESULT ", 1)[1])
            self.assertEqual(result["firstMatch"], {"1\tshared": pin_id})
            self.assertEqual(result["entries"], ["1\tshared", "2\tunrelated"])
            self.assertEqual(result["secondMatch"], {})

    def test_wipe_invalidates_pre_wipe_replies_and_stale_reads(self):
        with tempfile.TemporaryDirectory(prefix="cliphist-wipe-") as folder:
            root = Path(folder)
            counter = root / "list_count"
            counter.write_text("0")
            pin_root = root / "pins"
            store = pins.PinStore(pin_root)
            pin_id = store.pin(b"kept-pin", "1\tshared")
            cliphist = """#!/usr/bin/env python3
import os, sys, time
cmd = sys.argv[1:]
mode = os.environ["WIPE_MODE"]
if cmd == ["list"]:
    p = os.environ["LIST_COUNT"]
    n = int(open(p).read()) + 1
    open(p, "w").write(str(n))
    if n == 1:
        sys.stdout.write("1\\tshared\\n")
    elif n == 2:
        # Slow pre-wipe read that returns old history after wipe succeeded.
        time.sleep(0.30)
        sys.stdout.write("1\\tshared\\n")
    else:
        if mode == "fail":
            sys.exit(1)
        time.sleep(0.25)
        sys.stdout.write("")
elif cmd == ["decode"]:
    time.sleep(0.30 if os.environ.get("SLOW_DECODE") == "1" else 0.0)
    sys.stdout.write("kept-pin")
elif cmd == ["wipe"]:
    if mode == "wipe-fail":
        sys.exit(1)
    sys.exit(0)
else:
    sys.exit(2)
"""
            pins_helper = """#!/usr/bin/env python3
import json, os, sys, time
cmd = sys.argv[1]
if cmd == "list":
    print(json.dumps([{"id": os.environ["PIN_ID"], "preview": "shared", "sources": ["1\\tshared"]}]))
elif cmd == "match":
    lines = sys.stdin.read().splitlines()
    count_path = os.environ["MATCH_COUNT"]
    n = int(open(count_path).read()) + 1 if os.path.exists(count_path) else 1
    open(count_path, "w").write(str(n))
    if n == 2:
        time.sleep(0.32)
    print(json.dumps({line: os.environ["PIN_ID"] for line in lines if "\\tshared" in line}))
else:
    sys.exit(2)
"""
            scenario = """import QtQuick
import Quickshell
import qs
import qs.services

ShellRoot {
    id: root
    property var ownerObj: ({name: "owner"})
    property int clearedCount: 0
    property int staleEntriesAfterWipe: 0
    property int staleMatchAfterWipe: 0
    property bool wiped: false
    property var entriesAtClear: null
    property var matchAtClear: null
    Connections {
        target: Cliphist
        function onHistoryCleared() {
            root.clearedCount++;
            root.wiped = true;
            root.entriesAtClear = Cliphist.entries.slice();
            root.matchAtClear = Object.assign({}, Cliphist.pinnedHistory);
        }
        function onEntriesChanged() {
            if (root.wiped && Cliphist.entries.length > 0) root.staleEntriesAfterWipe++;
        }
        function onPinnedHistoryChanged() {
            if (root.wiped && Object.keys(Cliphist.pinnedHistory).length > 0) root.staleMatchAfterWipe++;
        }
    }
    Component.onCompleted: {
        Cliphist.beginPicker(root.ownerObj, () => {});
        Cliphist.refresh();
        startRaces.start();
    }
    Timer {
        id: startRaces; interval: 260
        onTriggered: {
            // Queue a slow pre-wipe read AND slow pre-wipe pin match, then wipe immediately.
            Cliphist.refresh();
            Cliphist.invalidatePinMatch(true);
            doWipe.start();
        }
    }
    Timer {
        id: doWipe; interval: 70
        onTriggered: {
            Cliphist.wipe();
            done.start();
        }
    }
    Timer {
        id: done; interval: 850
        onTriggered: {
            console.log("TEST_RESULT " + JSON.stringify({
                clearedCount: root.clearedCount,
                entriesAtClear: root.entriesAtClear,
                matchAtClear: root.matchAtClear,
                finalEntries: Cliphist.entries,
                finalMatch: Cliphist.pinnedHistory,
                pinCount: Cliphist.pinnedEntries.length,
                staleEntriesAfterWipe: root.staleEntriesAfterWipe,
                staleMatchAfterWipe: root.staleMatchAfterWipe
            }));
            Qt.quit();
        }
    }
    Timer { running: true; interval: 5000; onTriggered: Qt.quit() }
}
"""
            for mode in ("slow", "fail", "wipe-fail"):
                with self.subTest(mode=mode):
                    counter.write_text("0")
                    match_count = root / f"match_count_{mode}"
                    match_count.write_text("0")
                    shell_dir, _, env = self._stage_shell(
                        root / mode, scenario, cliphist_script=cliphist, pins_script=pins_helper,
                        extra_env={"WIPE_MODE": mode, "LIST_COUNT": str(counter), "MATCH_COUNT": str(match_count), "PIN_ID": pin_id},
                    )
                    proc = subprocess.run(["qs", "-p", str(shell_dir)], env=env, text=True, capture_output=True, timeout=15)
                    self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                    line = next(l for l in (proc.stdout + proc.stderr).splitlines() if "TEST_RESULT " in l)
                    res = json.loads(line.split("TEST_RESULT ", 1)[1])
                    if mode == "wipe-fail":
                        self.assertEqual(res["clearedCount"], 0)
                        self.assertEqual(res["finalEntries"], ["1\tshared"])
                    else:
                        self.assertEqual(res["clearedCount"], 1)
                        self.assertEqual(res["entriesAtClear"], [])
                        self.assertEqual(res["matchAtClear"], {})
                        self.assertEqual(res["finalEntries"], [])
                        self.assertEqual(res["finalMatch"], {})
                        self.assertEqual(res["pinCount"], 1)
                        self.assertEqual(res["staleEntriesAfterWipe"], 0)
                        self.assertEqual(res["staleMatchAfterWipe"], 0)

    def test_failed_pin_list_and_mutation_ignore_stdout_both_orders(self):
        # Test both real subprocess failures and deterministic exit/EOF orderings.
        pins_helper = """#!/usr/bin/env python3
import json, os, sys
cmd = sys.argv[1]
log = os.environ["PIN_LOG"]
with open(log, "a") as handle:
    handle.write(cmd + "\\n")
count = len(open(log).read().splitlines())
if cmd == "list":
    print(json.dumps([{"id": "badlist", "preview": "BAD_LIST", "sources": []}]), flush=True)
    sys.exit(1)
elif cmd == "pin":
    if count == 2:
        # First mutation emits valid JSON then exits non-zero.
        print(json.dumps([{"id": "badmut", "preview": "BAD_MUT", "sources": []}]), flush=True)
        sys.exit(1)
    # Second queued mutation succeeds.
    print(json.dumps([{"id": "goodmut", "preview": "GOOD_MUT", "sources": []}]), flush=True)
    sys.exit(0)
elif cmd == "match":
    print("{}")
"""
        scenario = """import QtQuick
import Quickshell
import qs
import qs.services

ShellRoot {
    id: root
    property var ownerObj: ({name: "owner"})
    property var seen: []
    Connections {
        target: Cliphist
        function onPinnedEntriesChanged() {
            root.seen.push(Cliphist.pinnedEntries.map(p => p.id));
        }
    }
    Component.onCompleted: {
        Cliphist.beginPicker(root.ownerObj, () => {});
        Cliphist.pin("1\\tone");
        Cliphist.pin("2\\ttwo");
        // Exercise both synthetic exit/EOF orders directly on finishPinProcess.
        orderChecks.start();
    }
    Timer {
        id: orderChecks; interval: 450
        onTriggered: {
            const before = Cliphist.pinnedEntries.map(p => p.id);
            const bad = JSON.stringify([{id: "poison", preview: "POISON", sources: []}]);
            // Case 1: EOF before exit(1)
            const p1 = {exited: false, exitCode: -1, stdoutDone: true, finalized: false, output: bad};
            Cliphist.finishPinProcess(p1, "p1");
            p1.exited = true; p1.exitCode = 1;
            Cliphist.finishPinProcess(p1, "p1");
            // Case 2: exit(1) before EOF
            const p2 = {exited: true, exitCode: 1, stdoutDone: false, finalized: false, output: ""};
            Cliphist.finishPinProcess(p2, "p2");
            p2.stdoutDone = true; p2.output = bad;
            Cliphist.finishPinProcess(p2, "p2");
            // Case 3: exit(0) before EOF must wait and then accept
            const p3 = {exited: true, exitCode: 0, stdoutDone: false, finalized: false, output: ""};
            Cliphist.finishPinProcess(p3, "p3");
            const mid = Cliphist.pinnedEntries.map(p => p.id);
            const okJson = JSON.stringify([{id: "accepted", preview: "OK", sources: []}]);
            p3.stdoutDone = true; p3.output = okJson;
            Cliphist.finishPinProcess(p3, "p3");
            console.log("TEST_RESULT " + JSON.stringify({
                seen: root.seen,
                before: before,
                mid: mid,
                after: Cliphist.pinnedEntries.map(p => p.id)
            }));
            Qt.quit();
        }
    }
    Timer { running: true; interval: 5000; onTriggered: Qt.quit() }
}
"""
        with tempfile.TemporaryDirectory(prefix="cliphist-pinfail-") as folder:
            root = Path(folder)
            log = root / "pin.log"
            shell_dir, _, env = self._stage_shell(root, scenario, pins_script=pins_helper, extra_env={"PIN_LOG": str(log)})
            proc = subprocess.run(["qs", "-p", str(shell_dir)], env=env, text=True, capture_output=True, timeout=15)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            line = next(l for l in (proc.stdout + proc.stderr).splitlines() if "TEST_RESULT " in l)
            res = json.loads(line.split("TEST_RESULT ", 1)[1])
            self.assertEqual(res["seen"], [["goodmut"], ["accepted"]])
            self.assertEqual(res["before"], ["goodmut"])
            self.assertEqual(res["mid"], ["goodmut"])
            self.assertEqual(res["after"], ["accepted"])

    def test_history_waits_for_output_and_exit_in_either_order(self):
        helper = r"""#!/usr/bin/env python3
import time
print("1\tfirst", flush=True)
time.sleep(.06)
print("2\tsecond", flush=True)
"""
        scenario = r"""import QtQuick
import Quickshell
import qs.services
ShellRoot {
    id: test
    property var replies: []
    property bool early: false
    Connections {
        target: Cliphist
        function onEntriesChanged() { test.replies.push(Cliphist.entries.slice()) }
    }
    Component.onCompleted: Cliphist.refresh()
    Timer { interval: 180; running:true; onTriggered: test.early = test.replies.length > 0 }
    Timer { interval: 650; running:true; onTriggered: {
        console.log("TEST_RESULT "+JSON.stringify([test.early,test.replies])); Qt.quit()
    } }
}"""
        for delayed in (False, True):
            early, replies = self._run_staged("history-eof", scenario, cliphist_script=helper,
                                               delay_collectors=delayed)[0]
            self.assertEqual(replies, [["1\tfirst", "2\tsecond"]])
            if delayed:
                self.assertFalse(early)

    def test_pin_match_and_reopen_wait_for_current_helpers(self):
        helper = r"""#!/usr/bin/env python3
import json, os, sys, time
from pathlib import Path
root = Path(os.environ["TEST_ROOT"])
if sys.argv[1] == "list":
    first = not (root / "listing").exists()
    (root / "listing").touch()
    if first:
        time.sleep(.28)
    print(json.dumps([{"id":"stale" if first else "fresh","sources":["1\ta","2\tb"]}]))
else:
    row = sys.stdin.read().strip()
    start = root / "first"
    if row == "1\ta":
        start.write_text(str(time.monotonic()))
        print("{}")
    else:
        elapsed = time.monotonic() - float(start.read_text())
        print(json.dumps({row: "fresh" if elapsed >= .24 else "overlap"}))
"""
        scenario = r"""import QtQuick
import Quickshell
import qs.services
ShellRoot {
    id: test
    property var seen: []
    Connections {
        target: Cliphist
        function onPinnedEntriesChanged() { test.seen.push(Cliphist.pinnedEntries[0]?.id) }
    }
    Component.onCompleted: {
        Cliphist.picker = {pinsRequested:false}
        Cliphist.refreshPins()
    }
    Timer { running:true; interval:80; onTriggered: {
        Cliphist.picker = {pinsRequested:false}
        Cliphist.refreshPins()
    } }
    Timer { running:true; interval:500; onTriggered: Cliphist.entries=["1\ta"] }
    Timer { running:true; interval:650; onTriggered: Cliphist.entries=["2\tb"] }
    Timer { running:true; interval:1450; onTriggered: {
        console.log("TEST_RESULT "+JSON.stringify([test.seen,Cliphist.pinnedHistory])); Qt.quit()
    } }
}"""
        result, _ = self._run_staged("pin-reopen", scenario, pins_script=helper, delay_collectors=True)
        self.assertEqual(result, [["fresh"], {"2\tb":"fresh"}])

    def test_delete_during_a_read_and_reused_entry_after_wipe(self):
        helper = r"""#!/usr/bin/env python3
import os, sys, time
from pathlib import Path
root = Path(os.environ["TEST_ROOT"])
if sys.argv[1] == "list":
    if not (root/"listing").exists():
        (root/"listing").touch()
        time.sleep(.22)
        print("1\tdelete")
    print("2\tkeep")
elif sys.argv[1] == "delete":
    row = sys.stdin.read().strip()
    with (root/"deletes").open("a") as log:
        print(row, file=log)
    time.sleep(.31)
"""
        scenario = r"""import QtQuick
import Quickshell
import qs.services
ShellRoot {
    id: test
    property int stale: 0
    property bool deleting: false
    Connections {
        target: Cliphist
        function onEntriesChanged() {
            if (test.deleting && Cliphist.entries.includes("1\tdelete")) test.stale++
        }
        function onHistoryCleared() { Cliphist.deleteEntry("3\treused") }
    }
    Component.onCompleted: {
        Cliphist.entries = ["1\tdelete","2\tkeep"]
        Cliphist.refresh()
    }
    Timer { running:true; interval:80; onTriggered: {
        Cliphist.deleteEntry("1\tdelete")
        test.deleting = true
        if (Cliphist.entries.includes("1\tdelete")) test.stale++
    } }
    Timer { running:true; interval:620; onTriggered: Cliphist.deleteEntry("3\treused") }
    Timer { running:true; interval:710; onTriggered: Cliphist.wipe() }
    Timer { running:true; interval:1550; onTriggered: {
        console.log("TEST_RESULT "+JSON.stringify([test.stale,Cliphist.entries])); Qt.quit()
    } }
}"""
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            shell, _, env = self._stage_shell(root, scenario, cliphist_script=helper)
            proc = subprocess.run(["qs", "-p", shell], env=env, text=True, capture_output=True, timeout=8)
            logs = proc.stdout + proc.stderr
            self.assertIn("TEST_RESULT ", logs)
            self.assertEqual(json.loads(logs.split("TEST_RESULT ")[1].splitlines()[0]), [0, ["2\tkeep"]])
            self.assertEqual((root/"deletes").read_text().splitlines(), ["1\tdelete","3\treused","3\treused"])

    def test_rapid_deletes_queued_exactly_once_and_cleared_on_wipe(self):
        cliphist = """#!/usr/bin/env python3
import json, os, sys, time
log = os.environ["DEL_LOG"]
if sys.argv[1:] == ["delete"]:
    line = sys.stdin.read().rstrip("\\n")
    time.sleep(0.08)
    with open(log, "a") as handle:
        handle.write(json.dumps(line) + "\\n")
elif sys.argv[1:] == ["list"]:
    with open(log, "a") as handle:
        handle.write(json.dumps("__LIST__") + "\\n")
elif sys.argv[1:] == ["wipe"]:
    with open(log, "a") as handle:
        handle.write(json.dumps("__WIPE__") + "\\n")
else:
    sys.exit(2)
"""
        scenario = """import QtQuick
import Quickshell
import qs.services

ShellRoot {
    id: root
    Component.onCompleted: {
        // Duplicates and special shell chars must run exactly once in FIFO order.
        Cliphist.deleteEntry("1\\talpha");
        Cliphist.deleteEntry("1\\talpha");
        Cliphist.deleteEntry("2\\tit's $(never-run)");
        Cliphist.deleteEntry("2\\tit's $(never-run)");
        Cliphist.deleteEntry("3\\tgamma");
        checkWipe.start();
    }
    Timer {
        id: checkWipe; interval: 480
        onTriggered: {
            // Queue two deletes then immediately wipe before the second starts.
            Cliphist.deleteEntry("4\\tfirst");
            Cliphist.deleteEntry("5\\tsecond");
            Cliphist.wipe();
            done.start();
        }
    }
    Timer {
        id: done; interval: 320
        onTriggered: {
            console.log("TEST_RESULT " + JSON.stringify({deleteQueue: Cliphist.deleteQueue}));
            Qt.quit();
        }
    }
    Timer { running: true; interval: 5000; onTriggered: Qt.quit() }
}
"""
        with tempfile.TemporaryDirectory(prefix="cliphist-del-") as folder:
            root = Path(folder)
            log = root / "del.log"
            shell_dir, _, env = self._stage_shell(root, scenario, cliphist_script=cliphist, extra_env={"DEL_LOG": str(log)})
            proc = subprocess.run(["qs", "-p", str(shell_dir)], env=env, text=True, capture_output=True, timeout=15)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            events = [json.loads(l) for l in log.read_text().splitlines()]
            self.assertEqual(events[:4], ["1\talpha", "2\tit's $(never-run)", "3\tgamma", "__LIST__"])
            self.assertIn("4\tfirst", events[4:])
            self.assertIn("__WIPE__", events[4:])
            self.assertNotIn("5\tsecond", events[4:])

    def test_calculator_only_skips_catalogs_for_plain_arithmetic(self):
        fast = ["2+3", "12 - 3 * 4 / 2", "0/0", "09+007",
                "2.5*3", "1/0.5", "0.1+0.2", "12.5 - 1 * 2.00 / 4"]
        full = ["-i", "-h", "--help", "-c", "atom(1;weight)", "planet(mars;mass)",
                "sin(30)", "2 cm to inch", "pi", "1+", "2+3*", "1password", "firefox",
                "mpv2", "42", "ans+1", "2^3", "-1+2", "2+(-1)", "1e3+2",
                "7%2", "2+3!", "2+3 cm", "2+3 to hex", "2+3\n4", "1+2//3",
                "2.5", ".5+1", "1.+2", "1+2.", "1.5+", "1.5+2.3.4", "1,5+2",
                "1.5e3+2", "sin(1.5)+2", "1.5+2 cm", "1.5+2 to hex", "v1.5+2"]
        scenario = """import QtQuick
import Quickshell
import qs
import qs.services
ShellRoot {
    id: root
    property var inputs: %s
    property int index: 0
    function advance() {
        if (index === inputs.length) {
            console.log("TEST_RESULT finished")
            Qt.quit()
        } else LauncherSearch.query = "=" + inputs[index++]
    }
    Component.onCompleted: {
        GlobalStates.overviewOpen = true
        Qt.callLater(advance)
    }
    Connections {
        target: LauncherSearch
        function onMathResultChanged() {
            if (LauncherSearch.mathResult === "ok") Qt.callLater(root.advance)
        }
    }
    Timer { running: true; interval: 6000; onTriggered: Qt.quit() }
}
""" % json.dumps(fast + full)
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            shell, _, env = self._stage_shell(root, scenario, cliphist_script="#!/bin/sh\nexit 0\n")
            cfg = shell / "modules/common/Config.qml"
            cfg.write_text(cfg.read_text().replace("nonAppResultDelay: 1000", "nonAppResultDelay: 5"))
            calc = root / "bin/qalc"
            calc.write_text("""#!/usr/bin/python3
import json, os, sys
with open(os.environ["TEST_ROOT"] + "/commands", "a") as log:
    print(json.dumps(sys.argv[1:]), file=log)
print("ok")
""")
            calc.chmod(0o700)
            result = subprocess.run(["qs", "-p", str(shell)], env=env, text=True,
                                    capture_output=True, timeout=10)
            log = result.stdout + result.stderr
            self.assertEqual(result.returncode, 0, log)
            self.assertIn("TEST_RESULT finished", log)
            commands = [json.loads(line) for line in (root / "commands").read_text().splitlines()]
            arithmetic_options = ["-t", "-nofunctions", "-nounits", "-nocurrencies", "--"]
            self.assertEqual(commands, [arithmetic_options + [expr] for expr in fast]
                             + [["-t", "--", expr] for expr in full])

    @unittest.skipUnless(shutil.which("qalc"), "qalc is required for expression checks")
    def test_calculator_negative_i_and_decimal_with_real_qalc(self):
        scenario = """import QtQuick
import Quickshell
import qs
import qs.services
import qs.modules.common
ShellRoot {
    id: root
    property var replies: []
    Component.onCompleted: {
        Config.options.search.nonAppResultDelay = 5
        GlobalStates.overviewOpen = true
        LauncherSearch.query = "=-i"
    }
    Connections {
        target: LauncherSearch
        function onMathResultChanged() {
            if (!LauncherSearch.mathResult) return
            root.replies.push(LauncherSearch.mathResult)
            if (root.replies.length === 1) {
                Qt.callLater(() => LauncherSearch.query = "=12.5+29.5")
            } else {
                console.log("TEST_RESULT " + JSON.stringify(root.replies))
                Qt.quit()
            }
        }
    }
    Timer { running: true; interval: 5000; onTriggered: Qt.quit() }
}
"""
        replies, _ = self._run_staged("negative-i", scenario, cliphist_script="#!/bin/sh\nexit 0\n")
        self.assertIn(replies[0], ("−i", "-i"))
        self.assertEqual(replies[1], "42")

    def test_calculator_edits_and_late_reply(self):
        scenario = r"""import QtQuick
import Quickshell
import qs
import qs.services
ShellRoot {
    id: root
    property int step: 0
    property var answers: []
    Connections {
        target: LauncherSearch
        function onMathResultChanged() {
            if (LauncherSearch.mathResult) root.answers.push(LauncherSearch.mathResult)
        }
    }
    Component.onCompleted: {
        GlobalStates.overviewOpen = true
        LauncherSearch.query = "1password"
        LauncherSearch.query = "=2+"
        LauncherSearch.query = "=2+3"
    }
    Timer {
        running: true; repeat: true; interval: 20
        onTriggered: {
            if (root.step === 0 && LauncherSearch.mathResult === "5") {
                root.step++
                LauncherSearch.query = "=late"
            } else if (root.step === 1 && LauncherSearch.activeCalculation) {
                root.step++
                LauncherSearch.query = ""
                finish.start()
            }
        }
    }
    Timer {
        id: finish; interval: 350
        onTriggered: {
            console.log("TEST_RESULT " + JSON.stringify([root.answers, LauncherSearch.mathResult,
                !LauncherSearch.activeCalculation, LauncherSearch.results.length]))
            Qt.quit()
        }
    }
    Timer { running: true; interval: 3000; onTriggered: Qt.quit() }
}
"""
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            shell, _, env = self._stage_shell(root, scenario, cliphist_script="#!/bin/sh\nexit 0\n")
            cfg = shell / "modules/common/Config.qml"
            cfg.write_text(cfg.read_text().replace("nonAppResultDelay: 1000", "nonAppResultDelay: 30"))
            calc = root / "bin/qalc"
            calc.write_text("""#!/bin/sh
case "$*" in
    '-t -nofunctions -nounits -nocurrencies -- 2+3') echo 5 ;;
    '-t -- late') sleep .15; echo stale ;;
    *) echo unexpected ;;
esac
""")
            calc.chmod(0o700)
            result = subprocess.run(["qs", "-p", str(shell)], env=env, text=True,
                                    capture_output=True, timeout=8)
            log = result.stdout + result.stderr
            self.assertEqual(result.returncode, 0, log)
            self.assertIn('TEST_RESULT [["5"],"",true,0]', log)

    def test_app_queries_clear_preloaded_and_pending_pin_state_once(self):
        scenario = r"""import QtQuick
import Quickshell
import qs.services
ShellRoot {
    id: root
    QtObject { id: session; property bool pinsRequested: false }
    Component.onCompleted: {
        Cliphist.picker = session
        LauncherSearch.query = "a"
        // A direct picker can request pins before its capture changes the query.
        session.pinsRequested = true
        Cliphist.lastPinMatchKey = "synthetic"
        Cliphist.pinnedHistory = {"1\tfixture":"pin1"}
        Cliphist.pinMatchPending = true
        const start = Cliphist.pinMatchGeneration
        LauncherSearch.query = "ap"
        const cleared = !session.pinsRequested && !Cliphist.lastPinMatchKey &&
            !Cliphist.pinMatchPending && !Object.keys(Cliphist.pinnedHistory).length
        LauncherSearch.query = "app"
        LauncherSearch.query = ""
        const afterClear = Cliphist.pinMatchGeneration - start
        Cliphist.pinListPending = true
        LauncherSearch.query = "b"
        const afterPending = Cliphist.pinMatchGeneration - start
        const cancelled = !Cliphist.pinListPending
        Cliphist.picker = null
        console.log("TEST_RESULT " + JSON.stringify([cleared, afterClear, afterPending, cancelled]))
        Qt.callLater(Qt.quit)
    }
}"""
        result, _ = self._run_staged("app-cleanup", scenario, cliphist_script="#!/bin/sh\nexit 0\n")
        self.assertEqual(result, [True, 1, 2, True])

    def test_overview_and_waffle_clipboard_mode_and_lock_reopen(self):
        cliphist = """#!/usr/bin/env python3
import sys
if sys.argv[1:] == ["list"]:
    sys.stdout.write("1\\tshared\\n2\\tother\\n")
elif sys.argv[1:] == ["decode"]:
    sys.stdout.write("pin-bytes")
else:
    sys.exit(2)
"""
        pins_helper = """#!/usr/bin/env python3
import json, os, sys
cmd = sys.argv[1]
if cmd == "list":
    print(json.dumps([{"id": "pin1", "preview": "shared", "sources": ["1\\tshared"]}]))
elif cmd == "match":
    lines = sys.stdin.read().splitlines()
    with open(os.environ["MATCH_LOG"], "a") as handle:
        handle.write(json.dumps(lines) + "\\n")
    print(json.dumps({line: "pin1" for line in lines if "\\tshared" in line}))
else:
    sys.exit(2)
"""
        # 1. Real staged Overview.qml + Cliphist.qml + LauncherSearch.qml
        overview_scenario = """import QtQuick
import Quickshell
import qs
import qs.services
import "modules/ii/overview"

ShellRoot {
    id: root
    property var out: ({})
    Overview { id: ov }
    Component.onCompleted: {
        ov.toggleClipboard();
        step1.start();
    }
    Timer {
        id: step1; interval: 260
        onTriggered: {
            root.out.open1 = {
                overviewOpen: GlobalStates.overviewOpen,
                hasPicker: !!Cliphist.picker,
                ownerMatches: Cliphist.picker?.owner === ov,
                pinMatchActive: Cliphist.pinMatchActive(),
                query: LauncherSearch.query,
                pinnedHistory: Object.assign({}, Cliphist.pinnedHistory)
            };
            // Exit clipboard mode while keeping the SAME Overview owner open.
            LauncherSearch.query = "firefox";
            Cliphist.entries = ["1\\tshared", "3\\twhile-app-search"];
            step2.start();
        }
    }
    Timer {
        id: step2; interval: 220
        onTriggered: {
            root.out.afterExit = {
                overviewOpen: GlobalStates.overviewOpen,
                ownerMatches: Cliphist.picker?.owner === ov,
                pinMatchActive: Cliphist.pinMatchActive(),
                pinnedHistory: Object.assign({}, Cliphist.pinnedHistory)
            };
            // Re-enter clipboard mode on unchanged owner.
            ov.toggleClipboard();
            step3.start();
        }
    }
    Timer {
        id: step3; interval: 240
        onTriggered: {
            root.out.reenter = {
                ownerMatches: Cliphist.picker?.owner === ov,
                pinMatchActive: Cliphist.pinMatchActive(),
                pinnedHistory: Object.assign({}, Cliphist.pinnedHistory)
            };
            // Lock screen must close picker and block reopening while locked.
            GlobalStates.screenLocked = true;
            ov.toggleClipboard();
            root.out.whileLocked = {
                hasPicker: !!Cliphist.picker,
                pinMatchActive: Cliphist.pinMatchActive(),
                pinnedHistory: Object.assign({}, Cliphist.pinnedHistory)
            };
            // Unlock and reopen cleanly.
            GlobalStates.screenLocked = false;
            GlobalStates.overviewOpen = false;
            ov.toggleClipboard();
            done.start();
        }
    }
    Timer {
        id: done; interval: 280
        onTriggered: {
            root.out.afterUnlockReopen = {
                overviewOpen: GlobalStates.overviewOpen,
                ownerMatches: Cliphist.picker?.owner === ov,
                pinMatchActive: Cliphist.pinMatchActive(),
                pinnedHistory: Object.assign({}, Cliphist.pinnedHistory)
            };
            console.log("TEST_RESULT " + JSON.stringify(root.out));
            Qt.quit();
        }
    }
    Timer { running: true; interval: 6000; onTriggered: Qt.quit() }
}
"""
        with tempfile.TemporaryDirectory(prefix="cliphist-ov-") as folder:
            match_log = Path(folder) / "match.log"
            match_log.write_text("")
            res, reqs = self._run_staged_with_socket(
                "overview", overview_scenario,
                include_overview=True, cliphist_script=cliphist, pins_script=pins_helper,
                extra_env={"MATCH_LOG": str(match_log)},
            )
            self.assertTrue(res["open1"]["overviewOpen"])
            self.assertTrue(res["open1"]["ownerMatches"])
            self.assertTrue(res["open1"]["pinMatchActive"])
            self.assertEqual(res["open1"]["query"], ";")
            # Exit clipboard mode keeps owner, clears active match, does not match on churn.
            self.assertTrue(res["afterExit"]["overviewOpen"])
            self.assertTrue(res["afterExit"]["ownerMatches"])
            self.assertFalse(res["afterExit"]["pinMatchActive"])
            self.assertEqual(res["afterExit"]["pinnedHistory"], {})
            # Re-enter on unchanged owner activates matching again.
            self.assertTrue(res["reenter"]["ownerMatches"])
            self.assertTrue(res["reenter"]["pinMatchActive"])
            # Lock closes and blocks reopening.
            self.assertFalse(res["whileLocked"]["hasPicker"])
            self.assertFalse(res["whileLocked"]["pinMatchActive"])
            self.assertEqual(res["whileLocked"]["pinnedHistory"], {})
            # Unlock + reopen works cleanly.
            self.assertTrue(res["afterUnlockReopen"]["overviewOpen"])
            self.assertTrue(res["afterUnlockReopen"]["ownerMatches"])
            self.assertTrue(res["afterUnlockReopen"]["pinMatchActive"])
            self.assertGreaterEqual(len(reqs), 2)
            match_calls = [json.loads(l) for l in match_log.read_text().splitlines() if l.strip()]
            self.assertFalse(any("3\twhile-app-search" in c and not any("1\tshared" == x for x in c) for c in match_calls))

        # 2. Real staged WaffleStartMenu.qml + Cliphist.qml + LauncherSearch.qml
        waffle_scenario = """import QtQuick
import Quickshell
import qs
import qs.services
import "modules/waffle/startMenu"

ShellRoot {
    id: root
    property var out: ({})
    WaffleStartMenu { id: menu }
    Component.onCompleted: {
        LauncherSearch.query = "previous";
        menu.toggleClipboard();
        step1.start();
    }
    Timer {
        id: step1; interval: 260
        onTriggered: {
            root.out.open1 = {
                searchOpen: GlobalStates.searchOpen,
                ownerMatches: Cliphist.picker?.owner === menu,
                pinMatchActive: Cliphist.pinMatchActive(),
                query: LauncherSearch.query
            };
            LauncherSearch.query = "calc";
            step2.start();
        }
    }
    Timer {
        id: step2; interval: 180
        onTriggered: {
            root.out.afterExit = {
                ownerMatches: Cliphist.picker?.owner === menu,
                pinMatchActive: Cliphist.pinMatchActive(),
                pinnedHistory: Object.assign({}, Cliphist.pinnedHistory)
            };
            GlobalStates.screenLocked = true;
            menu.toggleClipboard();
            root.out.whileLocked = {
                hasPicker: !!Cliphist.picker,
                pinMatchActive: Cliphist.pinMatchActive()
            };
            GlobalStates.screenLocked = false;
            GlobalStates.searchOpen = false;
            menu.toggleClipboard();
            done.start();
        }
    }
    Timer {
        id: done; interval: 260
        onTriggered: {
            root.out.afterUnlock = {
                searchOpen: GlobalStates.searchOpen,
                ownerMatches: Cliphist.picker?.owner === menu,
                pinMatchActive: Cliphist.pinMatchActive(),
                query: LauncherSearch.query
            };
            console.log("TEST_RESULT " + JSON.stringify(root.out));
            Qt.quit();
        }
    }
    Timer { running: true; interval: 6000; onTriggered: Qt.quit() }
}
"""
        with tempfile.TemporaryDirectory(prefix="cliphist-waffle-") as folder:
            waffle_match_log = Path(folder) / "match.log"
            waffle_match_log.write_text("")
            waffle_res, waffle_reqs = self._run_staged_with_socket(
                "waffle", waffle_scenario,
                include_waffle=True, cliphist_script=cliphist, pins_script=pins_helper,
                extra_env={"MATCH_LOG": str(waffle_match_log)},
            )
        self.assertTrue(waffle_res["open1"]["searchOpen"])
        self.assertTrue(waffle_res["open1"]["ownerMatches"])
        self.assertTrue(waffle_res["open1"]["pinMatchActive"])
        self.assertEqual(waffle_res["open1"]["query"], ";")
        self.assertTrue(waffle_res["afterExit"]["ownerMatches"])
        self.assertFalse(waffle_res["afterExit"]["pinMatchActive"])
        self.assertEqual(waffle_res["afterExit"]["pinnedHistory"], {})
        self.assertFalse(waffle_res["whileLocked"]["hasPicker"])
        self.assertFalse(waffle_res["whileLocked"]["pinMatchActive"])
        self.assertTrue(waffle_res["afterUnlock"]["searchOpen"])
        self.assertTrue(waffle_res["afterUnlock"]["ownerMatches"])
        self.assertTrue(waffle_res["afterUnlock"]["pinMatchActive"])
        self.assertEqual(waffle_res["afterUnlock"]["query"], ";")
        self.assertGreaterEqual(len(waffle_reqs), 2)


if __name__ == "__main__":
    unittest.main()
