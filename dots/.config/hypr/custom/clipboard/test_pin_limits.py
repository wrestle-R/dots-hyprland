import errno
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch


HERE = Path(__file__).resolve().parent
PINS_PATH = HERE / "clipboard-pins.py"


def load_pins():
    spec = importlib.util.spec_from_file_location("clipboard_pins_limits", PINS_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


pins = load_pins()


def pid_alive(pid):
    stat_path = Path(f"/proc/{pid}/stat")
    try:
        content = stat_path.read_text()
    except OSError:
        return False
    # Process state follows the closing ')' of comm.
    rparen = content.rfind(")")
    if rparen == -1:
        return True
    state = content[rparen + 2:rparen + 3]
    return state != ""


def wait_pids_gone(pids, timeout=1.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if all(not pid_alive(pid) for pid in pids):
            return True
        time.sleep(0.02)
    return all(not pid_alive(pid) for pid in pids)


def make_script(directory, name, body):
    path = directory / name
    path.write_text("#!/usr/bin/env python3\n" + body)
    path.chmod(0o700)
    return path


class PinLimitsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.root = self.base / "pins"
        self.bin_dir = self.base / "bin"
        self.bin_dir.mkdir()
        self.store = pins.PinStore(self.root)

    def _path_env(self):
        return f"{self.bin_dir}{os.pathsep}/usr/bin{os.pathsep}/bin"

    def _record_path(self, name="pids.log"):
        return self.base / name

    def test_invalid_and_oversized_history_ids_never_spawn(self):
        log = self._record_path("spawn.log")
        make_script(
            self.bin_dir,
            "cliphist",
            f"open({str(log)!r}, 'a').write('spawned\\n')\n",
        )
        pin_id = self.store.pin(b"payload", "1\tshared")
        bad_ids = [
            "",
            "-1",
            "+1",
            "1a",
            "12 3",
            "12\n",
            "1" * 21,
            "9" * 200000,
            "\u0661\u0662",  # Arabic-Indic digits
            None,
            123,
        ]
        with patch.dict(os.environ, PATH=self._path_env()):
            for ident in bad_ids:
                with self.subTest(ident_type=type(ident).__name__, length=len(ident) if isinstance(ident, str) else None):
                    self.assertIsNone(pins.history_digest(ident))
                    with self.assertRaises(pins.PinError):
                        self.store.pin_history(ident, "1\tshared")
            entries = [f"{ident}\tshared" for ident in bad_ids if isinstance(ident, str)]
            self.assertEqual(self.store.match_history(entries), {})
        self.assertFalse(log.exists(), "Invalid history IDs must not spawn cliphist")

        # Legitimate uint64 max (20 digits) is still accepted.
        valid_20 = "18446744073709551615"
        make_script(
            self.bin_dir,
            "cliphist",
            "import sys\n"
            "ident = sys.stdin.read()\n"
            f"if ident == {valid_20!r}:\n"
            "    sys.stdout.buffer.write(b'payload')\n"
            "else:\n"
            "    sys.exit(1)\n",
        )
        with patch.dict(os.environ, PATH=self._path_env()):
            self.assertEqual(
                self.store.match_history([f"{valid_20}\tshared"]),
                {f"{valid_20}\tshared": pin_id},
            )

    def test_200_same_preview_fast_ids_bound_decoder_spawns(self):
        log = self._record_path("decode.log")
        target_payload = b"the-real-pinned-bytes"
        pin_id = self.store.pin(target_payload, "1\tsame")
        make_script(
            self.bin_dir,
            "cliphist",
            "import sys\n"
            "ident = sys.stdin.read()\n"
            f"with open({str(log)!r}, 'a') as f:\n"
            "    f.write(ident + '\\n')\n"
            "if ident in ('2', '150'):\n"
            f"    sys.stdout.buffer.write({target_payload!r})\n"
            "else:\n"
            "    sys.stdout.buffer.write(b'other-' + ident.encode())\n",
        )
        entries = [f"{i}\tsame" for i in range(1, 201)]
        # Duplicate of an early ID must still be matched without spawning again.
        entries.append("2\tsame")
        with patch.dict(os.environ, PATH=self._path_env()):
            matches = self.store.match_history(entries)
        spawned = log.read_text().splitlines()
        self.assertLessEqual(len(spawned), pins.MAX_MATCH_CANDIDATES)
        self.assertEqual(len(spawned), len(set(spawned)))
        self.assertIn("2\tsame", matches)
        self.assertEqual(matches["2\tsame"], pin_id)
        # ID 150 is past MAX_MATCH_CANDIDATES and remains unverified/unmatched.
        self.assertNotIn("150\tsame", matches)

    def test_200_same_preview_stalled_ids_bound_time_spawns_and_leak_nothing(self):
        pid_log = self._record_path("stalled_pids.log")
        self.store.pin(b"payload", "1\tsame")
        # Ignore stdin completely and stall forever after recording PID.
        make_script(
            self.bin_dir,
            "cliphist",
            "import os, time\n"
            f"with open({str(pid_log)!r}, 'a') as f:\n"
            "    f.write(f'{os.getpid()}\\n')\n"
            "    f.flush()\n"
            "time.sleep(60)\n",
        )
        entries = [f"{i}\tsame" for i in range(1, 201)]
        start = time.monotonic()
        with patch.dict(os.environ, PATH=self._path_env()):
            matches = self.store.match_history(entries)
        elapsed = time.monotonic() - start
        pids = [int(line) for line in pid_log.read_text().splitlines() if line.strip()]
        self.assertEqual(matches, {})
        self.assertGreater(len(pids), 0)
        self.assertLessEqual(len(pids), pins.MAX_MATCH_CANDIDATES)
        self.assertLess(len(pids), 20, f"Too many stalled decoders spawned: {len(pids)}")
        self.assertLess(elapsed, pins.MATCH_TOTAL_TIMEOUT + pins.CLEANUP_TIMEOUT + 1.5)
        self.assertTrue(wait_pids_gone(pids), f"Leaked PIDs: {[p for p in pids if pid_alive(p)]}")

    def test_stalled_grandchild_and_exit_hang_are_cleaned_up(self):
        pid_log = self._record_path("tree_pids.log")
        grandchild = make_script(
            self.base,
            "grandchild.py",
            "import os, time\n"
            f"with open({str(pid_log)!r}, 'a') as f:\n"
            "    f.write(f'{os.getpid()}\\n')\n"
            "    f.flush()\n"
            "time.sleep(60)\n",
        )
        # Mode 1: parent spawns grandchild inheriting stdout, then exits.
        # Mode 2: parent closes stdout then sleeps forever.
        # Mode 3: parent closes stdin immediately and exits non-zero.
        make_script(
            self.bin_dir,
            "cliphist",
            "import os, subprocess, sys, time\n"
            "ident = sys.stdin.read()\n"
            f"with open({str(pid_log)!r}, 'a') as f:\n"
            "    f.write(f'{os.getpid()}\\n')\n"
            "    f.flush()\n"
            "if ident == '1':\n"
            f"    subprocess.Popen([sys.executable, {str(grandchild)!r}])\n"
            "    sys.stdout.buffer.write(b'partial')\n"
            "    sys.stdout.flush()\n"
            "    sys.exit(0)\n"
            "elif ident == '2':\n"
            "    os.close(1)\n"
            "    time.sleep(60)\n"
            "elif ident == '3':\n"
            "    os.close(0)\n"
            "    sys.exit(1)\n",
        )
        for ident in ("1", "2"):
            with self.subTest(mode=ident), patch.dict(os.environ, PATH=self._path_env()):
                start = time.monotonic()
                with self.assertRaises(subprocess.TimeoutExpired):
                    pins.history_digest(ident, timeout=0.25, cleanup_timeout=0.5)
                self.assertLess(time.monotonic() - start, 1.5)
        pids = [int(line) for line in pid_log.read_text().splitlines() if line.strip()]
        self.assertGreaterEqual(len(pids), 3)
        self.assertTrue(wait_pids_gone(pids), f"Leaked process group members: {[p for p in pids if pid_alive(p)]}")

        # Early stdin close (BrokenPipeError) returns None without leaking.
        with patch.dict(os.environ, PATH=self._path_env()):
            self.assertIsNone(pins.history_digest("3", timeout=0.5))

    def test_mixed_stalled_and_valid_candidates_still_match_valid_one(self):
        pid_log = self._record_path("mixed_pids.log")
        data = b"verified-bytes"
        pin_id = self.store.pin(data, "1\tshared")
        make_script(
            self.bin_dir,
            "cliphist",
            "import os, sys, time\n"
            "ident = sys.stdin.read()\n"
            f"with open({str(pid_log)!r}, 'a') as f:\n"
            "    f.write(f'{os.getpid()}\\n')\n"
            "    f.flush()\n"
            "if ident == '2':\n"
            f"    sys.stdout.buffer.write({data!r})\n"
            "else:\n"
            "    time.sleep(60)\n",
        )
        with patch.dict(os.environ, PATH=self._path_env()):
            matches = self.store.match_history(["1\tshared", "2\tshared", "3\tshared"])
        pids = [int(line) for line in pid_log.read_text().splitlines() if line.strip()]
        self.assertEqual(matches, {"2\tshared": pin_id})
        self.assertTrue(wait_pids_gone(pids))

    def test_runaway_stream_is_bounded_and_unmatched(self):
        pid_log = self._record_path("runaway_pids.log")
        self.store.pin(b"\x00" * 1024, "1\tzero")
        make_script(
            self.bin_dir,
            "cliphist",
            "import os, sys\n"
            "sys.stdin.read()\n"
            f"with open({str(pid_log)!r}, 'a') as f:\n"
            "    f.write(f'{os.getpid()}\\n')\n"
            "    f.flush()\n"
            "chunk = b'\\x00' * 65536\n"
            "while True:\n"
            "    try:\n"
            "        sys.stdout.buffer.write(chunk)\n"
            "    except BrokenPipeError:\n"
            "        break\n",
        )
        with patch.dict(os.environ, PATH=self._path_env()):
            self.assertIsNone(pins.history_digest("1", timeout=2.0, max_bytes=256 * 1024))
            # Direct match_history enforces MAX_DECODE_BYTES too.
            self.assertEqual(self.store.match_history(["1\tzero"]), {})
        pids = [int(line) for line in pid_log.read_text().splitlines() if line.strip()]
        self.assertTrue(wait_pids_gone(pids))

    def test_full_byte_verification_preserved_for_large_item(self):
        payload = (b"prefix-" * 80000) + b"TAIL_GOOD"
        wrong = (b"prefix-" * 80000) + b"TAIL_BAD!"
        pin_id = self.store.pin(payload, "1\tlarge")
        good_file = self.base / "good.bin"
        wrong_file = self.base / "wrong.bin"
        good_file.write_bytes(payload)
        wrong_file.write_bytes(wrong)
        make_script(
            self.bin_dir,
            "cliphist",
            "import sys\n"
            "from pathlib import Path\n"
            "ident = sys.stdin.read()\n"
            f"if ident == '1': sys.stdout.buffer.write(Path({str(good_file)!r}).read_bytes())\n"
            f"elif ident == '2': sys.stdout.buffer.write(Path({str(wrong_file)!r}).read_bytes())\n"
            f"elif ident == '3': sys.stdout.buffer.write(Path({str(good_file)!r}).read_bytes()); sys.exit(1)\n",
        )
        with patch.dict(os.environ, PATH=self._path_env()):
            matches = self.store.match_history(["1\tlarge", "2\tlarge", "3\tlarge"])
        self.assertEqual(matches, {"1\tlarge": pin_id})

    def test_missing_and_invalid_mime_and_malformed_sources_preserve_existing_entries(self):
        data = b"legacy saved bytes"
        digest = hashlib.sha256(data).hexdigest()
        text_dir = self.root / "text"
        text_dir.mkdir(parents=True, mode=0o700)
        rel = f"text/{digest}.txt"
        (self.root / rel).write_bytes(data)

        cases = [
            {"id": digest, "file": rel},  # missing mime & sources
            {"id": digest, "file": rel, "mime": None, "sources": "not-a-list"},
            {"id": digest, "file": rel, "mime": "image/png\n--evil", "sources": [123, None, "no-tab", "7\tvalid"]},
            {"id": digest, "file": rel, "mime": "-badflag", "sources": ["8\t" + "x" * 20000]},
            {"id": digest, "file": rel, "mime": "a" * 500, "sources": []},
        ]
        for entry in cases:
            with self.subTest(entry_keys=sorted(entry.keys()), mime=repr(entry.get("mime"))[:30]):
                (self.root / "index.json").write_text(json.dumps({"version": 1, "items": [entry]}))
                listed = self.store.list()
                self.assertEqual(len(listed), 1)
                self.assertEqual(listed[0]["id"], digest)
                content, mime = self.store.read(digest)
                self.assertEqual(content, data)
                self.assertEqual(mime, pins.DEFAULT_MIME)
                if entry.get("sources") == [123, None, "no-tab", "7\tvalid"]:
                    self.assertEqual(
                        self.store.match_history(["7\tvalid"], lambda _: data),
                        {"7\tvalid": digest},
                    )
                else:
                    self.assertEqual(self.store.match_history(["7\tvalid"], lambda _: data), {})

        # Re-pinning existing entry with missing/bad sources still works cleanly.
        (self.root / "index.json").write_text(json.dumps({"version": 1, "items": [{"id": digest, "file": rel}]}))
        self.assertEqual(self.store.pin(data, "9\tnew"), digest)
        self.assertEqual(self.store.load()[0]["sources"], ["9\tnew"])

        # CLI copy with missing mime uses safe fallback MIME instead of crashing.
        copied_args = self.base / "wl-copy-args.json"
        copied_data = self.base / "wl-copy-data.bin"
        make_script(
            self.bin_dir,
            "wl-copy",
            "import json, sys\n"
            f"open({str(copied_args)!r}, 'w').write(json.dumps(sys.argv[1:]))\n"
            f"open({str(copied_data)!r}, 'wb').write(sys.stdin.buffer.read())\n",
        )
        (self.root / "index.json").write_text(json.dumps({"version": 1, "items": [{"id": digest, "file": rel}]}))
        env = dict(os.environ, PATH=self._path_env(), CLIPBOARD_PIN_ROOT=str(self.root))
        proc = subprocess.run(
            [sys.executable, "-IS", str(PINS_PATH), "copy", digest],
            env=env, capture_output=True, text=True, timeout=5,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(json.loads(copied_args.read_text()), ["--type", pins.DEFAULT_MIME])
        self.assertEqual(copied_data.read_bytes(), data)

    def test_oversized_and_malformed_index_rejected_without_touching_file(self):
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        index = self.root / "index.json"
        digest = "a" * 64
        bad_payloads = [
            b" " * (pins.MAX_INDEX_BYTES + 1),
            b'{"version": true, "items": []}',
            b'[]',
            b'{"version": 1, "items": {}}',
            json.dumps({"version": 1, "items": [{"id": 123, "file": f"text/{digest}.txt"}]}).encode(),
            json.dumps({"version": 1, "items": [{"id": digest, "file": 123}]}).encode(),
            json.dumps({"version": 1, "items": [{"id": digest, "file": f"text/{digest}.txt\0x"}]}).encode(),
            b"[" * 2000 + b"]" * 2000,
        ]
        for payload in bad_payloads:
            with self.subTest(size=len(payload), prefix=payload[:32]):
                index.write_bytes(payload)
                with self.assertRaises(pins.PinError):
                    self.store.list()
                self.assertEqual(index.read_bytes(), payload)

        # FIFO as index.json must not block.
        index.unlink()
        os.mkfifo(index)
        start = time.monotonic()
        with self.assertRaises(pins.PinError):
            self.store.list()
        self.assertLess(time.monotonic() - start, 1.0)

    def test_cli_oversized_stdin_for_match_and_pin_rejected_cleanly(self):
        notify_log = self._record_path("notify.log")
        make_script(
            self.bin_dir,
            "notify-send",
            f"open({str(notify_log)!r}, 'a').write('called\\n')\n",
        )
        env = dict(os.environ, PATH=self._path_env(), CLIPBOARD_PIN_ROOT=str(self.root))
        match_proc = subprocess.run(
            [sys.executable, "-IS", str(PINS_PATH), "match"],
            input="1\t" + "x" * (pins.MAX_MATCH_INPUT_CHARS + 16),
            env=env, capture_output=True, text=True, timeout=5,
        )
        self.assertEqual(match_proc.returncode, 1)
        self.assertIn("too large", match_proc.stderr.lower())
        self.assertFalse(notify_log.exists(), "match failure must not spawn notify-send")

        pin_proc = subprocess.run(
            [sys.executable, "-IS", str(PINS_PATH), "pin", "123"],
            input="123\t" + "x" * (pins.MAX_SOURCE_ENTRY_CHARS + 16),
            env=env, capture_output=True, text=True, timeout=5,
        )
        self.assertEqual(pin_proc.returncode, 1)
        self.assertIn("too large", pin_proc.stderr.lower())

    def test_file_mime_fallback_on_bad_file_output(self):
        make_script(self.bin_dir, "file", "print('not a valid mime\\nextra')\n")
        with patch.dict(os.environ, PATH=self._path_env()):
            digest = self.store.pin(b"\x89\x00\xff\xfe", "1\tbin")
        item = self.store.list()[0]
        self.assertEqual(item["id"], digest)
        self.assertEqual(item["mime"], pins.DEFAULT_MIME)

    def test_low_normal_workload_matches_only_preview_candidates(self):
        log = self._record_path("normal.log")
        alpha = b"alpha pinned text"
        beta = b"beta pinned text"
        id_alpha = self.store.pin(alpha, "1\talpha")
        id_beta = self.store.pin(beta, "2\tbeta")
        make_script(
            self.bin_dir,
            "cliphist",
            "import sys\n"
            "ident = sys.stdin.read()\n"
            f"with open({str(log)!r}, 'a') as f:\n"
            "    f.write(ident + '\\n')\n"
            f"data = {{'10': {alpha!r}, '11': {beta!r}, '12': b'different'}}\n"
            "if ident not in data:\n"
            "    sys.exit(1)\n"
            "sys.stdout.buffer.write(data[ident])\n",
        )
        entries = ["10\talpha", "11\tbeta", "12\talpha", "13\tunrelated", "14\tother"]
        start = time.monotonic()
        with patch.dict(os.environ, PATH=self._path_env()):
            matches = self.store.match_history(entries)
        self.assertLess(time.monotonic() - start, 1.0)
        self.assertEqual(matches, {"10\talpha": id_alpha, "11\tbeta": id_beta})
        self.assertEqual(sorted(log.read_text().splitlines()), ["10", "11", "12"])

    def test_total_decode_byte_budget_leaves_excess_unmatched(self):
        self.store.pin(b"a" * 16, "1\tshared")
        calls = []

        def fake_decode(ident):
            calls.append(ident)
            return b"z" * 100

        with patch.object(pins, "MAX_TOTAL_DECODE_BYTES", 250):
            matches = self.store.match_history(
                [f"{i}\tshared" for i in range(1, 6)],
                decode=fake_decode,
            )
        self.assertEqual(matches, {})
        # Stops once cumulative bytes would exceed 250 (2 items decoded = 200; 3rd exceeds).
        self.assertEqual(calls, ["1", "2", "3"])

    def _write_legacy_compact_index(self, items, *, trailing_newline=False):
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        raw = json.dumps({"version": 1, "items": items}, ensure_ascii=False, separators=(",", ":"))
        if trailing_newline:
            raw += "\n"
        data = raw.encode("utf-8")
        (self.root / "index.json").write_bytes(data)
        return data

    def _make_text_item(self, content, sources=None):
        digest = hashlib.sha256(content).hexdigest()
        text_dir = self.root / "text"
        text_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        rel = f"text/{digest}.txt"
        (self.root / rel).write_bytes(content)
        return {
            "id": digest,
            "file": rel,
            "mime": "text/plain;charset=utf-8",
            "preview": "item",
            "bytes": len(content),
            "created_at": "2026-01-01T00:00:00+00:00",
            "sources": list(sources or []),
        }

    def test_index_cap_validates_exact_encoded_bytes_including_escaping_before_mutation(self):
        # Use a real 4 MiB near-limit index and a source with control chars that
        # expand 6x when JSON-escaped (\x01 -> \u0001).
        older = self.store.pin(b"older pin must survive", "1\tolder")
        index_path = self.root / "index.json"
        items = self.store.load()
        # Size the fixture in encoded bytes without repeatedly serializing the index.
        for i in range(270):
            items.append(self._make_text_item(f"pad-{i}".encode(), [f"{i + 10}\t" + "p" * 15000]))
        encoded = json.dumps({"version": 1, "items": items}, ensure_ascii=False,
                             separators=(",", ":")).encode("utf-8")
        padding = pins.MAX_INDEX_BYTES - len(encoded) - 10
        self.assertGreater(padding, 0)
        items[0]["sources"].extend(["x" * min(15000, padding - offset)
                                    for offset in range(0, padding, 15000)])
        # Each additional source also contributes two quotes and a comma.
        items[0]["sources"][-1] = items[0]["sources"][-1][:-3 * (len(items[0]["sources"]) - 1)]
        raw_before = self._write_legacy_compact_index(items)
        self.assertLessEqual(len(raw_before), pins.MAX_INDEX_BYTES)
        # Pretty-printing this index already exceeds MAX_INDEX_BYTES.
        pretty_len = len((json.dumps({"version": 1, "items": items}, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
        self.assertGreater(pretty_len, pins.MAX_INDEX_BYTES)

        # Control-char escaping pushes the new pin well past MAX_INDEX_BYTES even though
        # len(source_entry) <= MAX_ENTRY_CHARS.
        escaped_source = "999\t" + ("\x01" * (pins.MAX_ENTRY_CHARS - 4))
        self.assertEqual(len(escaped_source), pins.MAX_ENTRY_CHARS)
        new_data = b"brand new payload blocked by index cap"
        new_digest = hashlib.sha256(new_data).hexdigest()
        new_path = self.root / "text" / f"{new_digest}.txt"

        with self.assertRaises(pins.PinError):
            self.store.pin(new_data, escaped_source)
        self.assertEqual(index_path.read_bytes(), raw_before)
        self.assertFalse(new_path.exists(), "Oversized index must fail before placing payload")
        self.assertFalse(list(self.root.glob(".pin-*")))
        self.assertEqual(self.store.read(older)[0], b"older pin must survive")

        # Re-pinning an existing item with an escaping source that overflows index also fails cleanly.
        with self.assertRaises(pins.PinError):
            self.store.pin(b"older pin must survive", escaped_source)
        self.assertEqual(index_path.read_bytes(), raw_before)
        self.assertEqual(self.store.read(older)[0], b"older pin must survive")

        # Unpinning a small item from the near-limit compact legacy JSON stays readable
        # via compact fallback (even though pretty-printed JSON would exceed 4 MiB).
        victim = items[-1]["id"]
        self.store.unpin(victim)
        self.assertLessEqual(index_path.stat().st_size, pins.MAX_INDEX_BYTES)
        remaining_ids = {item["id"] for item in self.store.list()}
        self.assertIn(older, remaining_ids)
        self.assertNotIn(victim, remaining_ids)
        self.assertEqual(self.store.read(older)[0], b"older pin must survive")

    def test_encode_index_exact_boundary_and_no_trailing_newline_fallback(self):
        item = self._make_text_item(b"boundary", ["1\t" + "x" * 100])
        compact = json.dumps({"version": 1, "items": [item]}, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        # Exact fit without trailing newline is allowed; 1 byte smaller limit rejects.
        with patch.object(pins, "MAX_INDEX_BYTES", len(compact)):
            self.assertEqual(pins._encode_index([item]), compact)
            # Re-pinning the existing item with the same source succeeds and stays readable.
            self._write_legacy_compact_index([item], trailing_newline=False)
            self.assertEqual(self.store.pin(b"boundary", "1\t" + "x" * 100), item["id"])
            self.assertEqual(self.store.read(item["id"])[0], b"boundary")
        with patch.object(pins, "MAX_INDEX_BYTES", len(compact) - 1):
            with self.assertRaises(pins.PinError):
                pins._encode_index([item])

        # Exact fit with compact + newline chooses compact + newline.
        with patch.object(pins, "MAX_INDEX_BYTES", len(compact) + 1):
            self.assertEqual(pins._encode_index([item]), compact + b"\n")

    def test_near_limit_legacy_utf8_and_unpin_shrink_stay_readable(self):
        older = self._make_text_item(b"keep-me", ["1\tkeep"])
        # Multi-byte UTF-8 chars expand 3 bytes per char in UTF-8.
        big_utf8 = "2\t" + ("\u2603" * 200)
        victim = self._make_text_item(b"drop-me", [big_utf8])
        items = [older, victim]
        compact = self._write_legacy_compact_index(items, trailing_newline=False)
        pretty = (json.dumps({"version": 1, "items": items}, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        self.assertGreater(len(pretty), len(compact))
        # Set limit so original pretty overflows, but compact fits exact.
        with patch.object(pins, "MAX_INDEX_BYTES", len(compact)):
            self.assertEqual(len(self.store.list()), 2)
            self.store.unpin(victim["id"])
            self.assertEqual([item["id"] for item in self.store.list()], [older["id"]])
            self.assertEqual(self.store.read(older["id"])[0], b"keep-me")

    def test_failed_save_after_replace_leaves_no_orphan_and_preserves_preexisting_or_committed(self):
        older_data = b"older pin data"
        older_id = self.store.pin(older_data, "1\tolder")
        index_path = self.root / "index.json"
        original_index = index_path.read_bytes()

        # Case 1: New pin, disk full (ENOSPC) inside atomic_write -> no orphan payload, no temp files.
        new_data = b"new orphan candidate"
        new_id = hashlib.sha256(new_data).hexdigest()
        new_file = self.root / "text" / f"{new_id}.txt"
        real_save = self.store.save

        def fail_enospc(_items):
            raise OSError(errno.ENOSPC, "No space left on device")

        with patch.object(self.store, "save", side_effect=fail_enospc):
            with self.assertRaises(OSError):
                self.store.pin(new_data, "2\tnew")
        self.assertFalse(new_file.exists(), "New unreferenced payload must be rolled back on save failure")
        self.assertFalse(list(self.root.glob(".pin-*")))
        self.assertEqual(index_path.read_bytes(), original_index)
        self.assertEqual(self.store.read(older_id)[0], older_data)

        # Case 2: New pin on brand-new store where category directory did not exist yet.
        empty_root = self.base / "empty_pins"
        empty_store = pins.PinStore(empty_root)
        with patch.object(empty_store, "save", side_effect=fail_enospc):
            with self.assertRaises(OSError):
                empty_store.pin(b"first pin fails", "1\tfirst")
        self.assertFalse((empty_root / "text").exists(), "Empty newly-created category dir should be removed")
        self.assertFalse(list(empty_root.glob(".pin-*")))

        # Case 3: New pin where save() commits index.json THEN raises -> committed payload MUST remain.
        committed_data = b"committed before post-save error"
        committed_id = hashlib.sha256(committed_data).hexdigest()
        committed_file = self.root / "text" / f"{committed_id}.txt"

        def commit_then_fail(items):
            real_save(items)
            raise OSError(errno.EIO, "post-commit error")

        with patch.object(self.store, "save", side_effect=commit_then_fail):
            with self.assertRaises(OSError):
                self.store.pin(committed_data, "3\tcommitted")
        self.assertTrue(committed_file.exists(), "Committed payload must never be unlinked")
        self.assertEqual(self.store.read(committed_id)[0], committed_data)
        self.assertEqual(self.store.read(older_id)[0], older_data)

        # Case 4: New pin where target path ALREADY existed on disk before pin() -> never unlinked.
        pre_data = b"preexisting file payload"
        pre_id = hashlib.sha256(pre_data).hexdigest()
        pre_file = self.root / "text" / f"{pre_id}.txt"
        pre_file.write_bytes(pre_data)
        index_before_pre = index_path.read_bytes()
        with patch.object(self.store, "save", side_effect=fail_enospc):
            with self.assertRaises(OSError):
                self.store.pin(pre_data, "4\tpre")
        self.assertTrue(pre_file.exists(), "Preexisting payload must never be unlinked")
        self.assertEqual(index_path.read_bytes(), index_before_pre)
        pre_file.unlink()

        # Case 5: Re-pin of existing committed pin (both intact and missing/repaired) -> never unlinked.
        older_file = self.root / "text" / f"{older_id}.txt"
        index_before_repin = index_path.read_bytes()
        with patch.object(self.store, "save", side_effect=fail_enospc):
            with self.assertRaises(OSError):
                self.store.pin(older_data, "5\trepin")
        self.assertTrue(older_file.exists(), "Existing committed payload must never be unlinked")
        self.assertEqual(older_file.read_bytes(), older_data)
        self.assertEqual(index_path.read_bytes(), index_before_repin)

        older_file.unlink()
        with patch.object(self.store, "save", side_effect=fail_enospc):
            with self.assertRaises(OSError):
                self.store.pin(older_data, "6\trepair")
        self.assertTrue(older_file.exists(), "Repaired committed payload must never be unlinked")
        self.assertEqual(older_file.read_bytes(), older_data)

        # Case 6: Unpin save failure preserves both index entry and payload.
        with patch.object(self.store, "save", side_effect=fail_enospc):
            with self.assertRaises(OSError):
                self.store.unpin(older_id)
        self.assertTrue(older_file.exists())
        self.assertEqual(self.store.read(older_id)[0], older_data)

        # Case 7: atomic_write fsync failure cleans up temp file and preserves target.
        with patch.object(os, "fsync", side_effect=OSError(errno.ENOSPC, "No space left on device")):
            with self.assertRaises(OSError):
                pins.atomic_write(index_path, b"partial")
        self.assertFalse(list(self.root.glob(".pin-*")))
        self.assertEqual(index_path.read_bytes(), index_before_repin)

    def test_consistent_16384_source_limit_on_new_pin_and_repin(self):
        exact = "1\t" + ("a" * (pins.MAX_ENTRY_CHARS - 2))
        over = "2\t" + ("b" * (pins.MAX_ENTRY_CHARS - 1))
        self.assertEqual(len(exact), pins.MAX_ENTRY_CHARS)
        self.assertEqual(len(over), pins.MAX_ENTRY_CHARS + 1)

        # New pin via store.pin: exact is kept, oversized is omitted without losing content.
        id_exact = self.store.pin(b"exact content", exact)
        id_over = self.store.pin(b"oversized meta content", over)
        items = {item["id"]: item for item in self.store.load()}
        self.assertEqual(items[id_exact]["sources"], [exact])
        self.assertEqual(items[id_over]["sources"], [])
        self.assertEqual(self.store.read(id_over)[0], b"oversized meta content")

        # Re-pin with oversized source omits it while preserving existing valid sources & content.
        self.assertEqual(self.store.pin(b"exact content", over), id_exact)
        items = {item["id"]: item for item in self.store.load()}
        self.assertEqual(items[id_exact]["sources"], [exact])

        # Re-pin with exact-limit source adds it on an existing pin.
        exact_repin = "3\t" + ("c" * (pins.MAX_ENTRY_CHARS - 2))
        self.assertEqual(self.store.pin(b"oversized meta content", exact_repin), id_over)
        items = {item["id"]: item for item in self.store.load()}
        self.assertEqual(items[id_over]["sources"], [exact_repin])

        # Re-pin prunes legacy oversized/invalid sources while retaining valid ones.
        legacy_data = b"legacy oversized source"
        legacy_item = self._make_text_item(legacy_data, [over, "not-valid-none", 42, "4\tkeep"])
        legacy_item["sources"] = [over, 42, "4\tkeep"]
        self._write_legacy_compact_index([legacy_item])
        self.assertEqual(self.store.pin(legacy_data, over), legacy_item["id"])
        self.assertEqual(self.store.load()[0]["sources"], ["4\tkeep"])

        # pin_history also omits 16385..65536 char metadata without losing valid content.
        make_script(
            self.bin_dir,
            "cliphist",
            "import sys\n"
            "ident = sys.stdin.read()\n"
            "sys.stdout.buffer.write(b'history-' + ident.encode())\n",
        )
        with patch.dict(os.environ, PATH=self._path_env()):
            h_over_id = self.store.pin_history("10", "10\t" + ("z" * 20000))
            h_exact_src = "11\t" + ("y" * (pins.MAX_ENTRY_CHARS - 3))
            h_exact_id = self.store.pin_history("11", h_exact_src)
        items = {item["id"]: item for item in self.store.load()}
        self.assertEqual(items[h_over_id]["sources"], [])
        self.assertEqual(self.store.read(h_over_id)[0], b"history-10")
        self.assertEqual(items[h_exact_id]["sources"], [h_exact_src])

    def _wait_pid_count(self, pid_log, minimum, timeout=2.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if pid_log.exists():
                pids = [int(line) for line in pid_log.read_text().splitlines() if line.strip()]
                if len(pids) >= minimum:
                    return pids
            time.sleep(0.01)
        if not pid_log.exists():
            return []
        return [int(line) for line in pid_log.read_text().splitlines() if line.strip()]

    def _test_sigterm_match_cleanup(self, entry_count, expected_min_pids):
        pid_log = self._record_path(f"sigterm_{entry_count}_pids.log")
        self.store.pin(b"payload", "1\tsame")
        grandchild = make_script(
            self.base,
            f"sigterm_gc_{entry_count}.py",
            "import os, time\n"
            f"with open({str(pid_log)!r}, 'a') as f:\n"
            "    f.write(f'{os.getpid()}\\n')\n"
            "    f.flush()\n"
            "time.sleep(60)\n",
        )
        make_script(
            self.bin_dir,
            "cliphist",
            "import os, subprocess, sys, time\n"
            f"with open({str(pid_log)!r}, 'a') as f:\n"
            "    f.write(f'{os.getpid()}\\n')\n"
            "    f.flush()\n"
            f"subprocess.Popen([sys.executable, {str(grandchild)!r}])\n"
            "time.sleep(60)\n",
        )
        env = dict(os.environ, PATH=self._path_env(), CLIPBOARD_PIN_ROOT=str(self.root))
        proc = subprocess.Popen(
            [sys.executable, "-IS", str(PINS_PATH), "match"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=env,
        )
        proc.stdin.write("\n".join(f"{i}\tsame" for i in range(1, entry_count + 1)) + "\n")
        proc.stdin.close()
        proc.stdin = None
        started_pids = self._wait_pid_count(pid_log, expected_min_pids, timeout=2.0)
        self.assertGreaterEqual(len(started_pids), expected_min_pids, "Decoders did not start in time")
        start = time.monotonic()
        proc.terminate()
        stdout, stderr = proc.communicate(timeout=2.0)
        elapsed = time.monotonic() - start
        all_pids = [int(line) for line in pid_log.read_text().splitlines() if line.strip()]
        self.assertEqual(proc.returncode, 128 + signal.SIGTERM, f"stderr={stderr!r}")
        self.assertEqual(stdout, "", "Cancelled match must not print partial/empty JSON")
        self.assertLess(elapsed, 1.5, f"SIGTERM cleanup too slow: {elapsed:.3f}s")
        self.assertTrue(wait_pids_gone(all_pids), f"Leaked PIDs after SIGTERM: {[p for p in all_pids if pid_alive(p)]}")
        if entry_count > pins.MAX_MATCH_WORKERS:
            # Each spawned decoder logs 2 PIDs (decoder + grandchild).
            self.assertLess(len(all_pids), entry_count * 2, "Remaining candidates should not be submitted after cancel")

    def test_sigterm_during_single_worker_match_cleans_up_process_group(self):
        self._test_sigterm_match_cleanup(entry_count=1, expected_min_pids=2)

    def test_sigterm_during_multi_worker_match_cleans_up_and_skips_submissions(self):
        self._test_sigterm_match_cleanup(entry_count=12, expected_min_pids=4)

    def test_precancelled_and_tracker_race_never_spawn_or_leak(self):
        log = self._record_path("cancel_race.log")
        self.store.pin(b"payload", "1\tsame")
        make_script(
            self.bin_dir,
            "cliphist",
            "import os, time\n"
            f"with open({str(log)!r}, 'a') as f:\n"
            "    f.write(f'{os.getpid()}\\n')\n"
            "    f.flush()\n"
            "time.sleep(60)\n",
        )
        # Pre-cancelled _CancelSignal and threading.Event never spawn cliphist.
        sig = pins._CancelSignal()
        try:
            sig.set()
            with patch.dict(os.environ, PATH=self._path_env()):
                self.assertEqual(self.store.match_history(["1\tsame", "2\tsame"], cancel=sig), {})
        finally:
            sig.close()
        ev = threading.Event()
        ev.set()
        with patch.dict(os.environ, PATH=self._path_env()):
            self.assertEqual(self.store.match_history(["1\tsame", "2\tsame"], cancel=ev), {})
        self.assertFalse(log.exists(), "Pre-cancelled match must not spawn cliphist")

        # Race where kill_all() runs before tracker.add() still kills the newly spawned process group.
        tracker = pins._ProcessTracker()
        tracker.kill_all()
        # A child can die before it writes its PID. Record it at launch.
        processes = []
        spawn = subprocess.Popen

        def record_spawn(*args, **kwargs):
            child = spawn(*args, **kwargs)
            processes.append(child)
            return child

        with patch.dict(os.environ, PATH=self._path_env()), patch.object(subprocess, "Popen", record_spawn):
            start = time.monotonic()
            self.assertIsNone(pins.history_digest("1", timeout=5.0, tracker=tracker))
            self.assertLess(time.monotonic() - start, 1.0)
        self.assertTrue(all(child.poll() is not None for child in processes))
        self.assertTrue(wait_pids_gone([child.pid for child in processes]))


if __name__ == "__main__":
    unittest.main()
