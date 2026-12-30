from concurrent.futures import Future
import fcntl
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import textwrap
from threading import Event, Thread
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import ocr


def lock_file(runtime_dir):
    return Path(runtime_dir) / f"rdp-screen-ocr-{os.getuid()}.lock"


def preload_lock_file(runtime_dir):
    return Path(runtime_dir) / f"rdp-screen-ocr-{os.getuid()}.preload.lock"


def close_and_collect(proc, timeout=5):
    """Close stdin (if open), drain stdout/stderr, and wait for exit."""
    if proc.stdin is not None:
        if not proc.stdin.closed:
            proc.stdin.close()
        # Python 3.12 Popen.communicate() flushes self.stdin even after close().
        proc.stdin = None
    return proc.communicate(timeout=timeout)


def cleanup_process(proc, timeout=5):
    """Ensure a test subprocess has terminated and all pipes are closed."""
    if proc is None:
        return
    if proc.stdin is not None and not proc.stdin.closed:
        proc.stdin.close()
    if proc.poll() is None:
        proc.kill()
        try:
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            pass
    for stream in (proc.stdout, proc.stderr):
        if stream is not None and not stream.closed:
            stream.close()


def read_events(log_path):
    if not log_path.exists():
        return []
    return [json.loads(line) for line in log_path.read_text().splitlines()]


def wait_for(predicate, timeout=5, message="condition timed out"):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.01)
    raise AssertionError(message)


def hold_lock(runtime_dir, path=None):
    """Hold an exclusive flock in a child process and wait until stdin closes."""
    path = lock_file(runtime_dir) if path is None else path
    proc = subprocess.Popen(
        [
            sys.executable,
            "-c",
            (
                "import fcntl, sys; "
                f"f = open({str(path)!r}, 'a'); "
                "fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB); "
                "sys.stdout.write('locked\\n'); sys.stdout.flush(); "
                "sys.stdin.read()"
            ),
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    ready = proc.stdout.readline()
    if ready != "locked\n":
        err = proc.stderr.read()
        proc.kill()
        proc.wait()
        raise RuntimeError(f"failed to acquire test lock: {ready!r} {err!r}")
    return proc


def release_lock(proc):
    if proc.stdin and not proc.stdin.closed:
        proc.stdin.close()
    if proc.stdout and not proc.stdout.closed:
        proc.stdout.close()
    if proc.stderr and not proc.stderr.closed:
        proc.stderr.close()
    proc.wait(timeout=5)


def fake_rapid_ocr(text="hello", on_load=None):
    class FakeBoxes:
        def tolist(self):
            return [[[0, 0], [40, 0], [40, 12], [0, 12]]]

    class FakeOCR:
        def __init__(self):
            self.det_loaded = False
            self.rec_loaded = False

        def _load_det_model(self):
            self.det_loaded = True
            if on_load is not None:
                on_load("det")

        def _load_rec_model(self):
            self.rec_loaded = True
            if on_load is not None:
                on_load("rec")

        def __call__(self, array, use_cls=False):
            return SimpleNamespace(
                boxes=FakeBoxes(),
                txts=[text],
                scores=[0.99],
            )

    return FakeOCR()


def make_synthetic_png(path):
    from PIL import Image

    image = Image.new("RGB", (64, 24), (255, 255, 255))
    image.save(path, format="PNG")


class PreloadTests(unittest.TestCase):
    def test_cancel_does_not_copy_or_notify(self):
        with tempfile.TemporaryDirectory() as runtime_dir, \
             patch.dict(os.environ, {"XDG_RUNTIME_DIR": runtime_dir}), \
             patch.object(sys, "argv", ["ocr", "--wait-for-image"]), \
             patch.object(sys, "stdin", io.StringIO("")), \
             patch.object(ocr, "preload", side_effect=RuntimeError("no model")), \
             patch.object(ocr, "notify") as notify, patch.object(ocr.subprocess, "run") as run:
            self.assertEqual(ocr.main(), 0)
            run.assert_not_called()
            notify.assert_not_called()

    def test_private_pipe_crop_and_cleanup(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "test ' capture.png"
            path.write_bytes(b"sample")
            request = json.dumps([str(path), 1, 2, 3, 4])
            with patch.dict(os.environ, {"XDG_RUNTIME_DIR": directory}), \
                 patch.object(sys, "argv", ["ocr", "--wait-for-image", "--delete-input"]), \
                 patch.object(sys, "stdin", io.StringIO(request)), \
                 patch.object(ocr, "preload", return_value="ready") as load, \
                 patch.object(ocr, "extract", return_value={"text": "hello"}) as extract, \
                 patch.object(ocr, "notify"), patch.object(ocr.subprocess, "run") as run:
                self.assertEqual(ocr.main(), 0)
                self.assertEqual(extract.call_args.args[:2], (path, [1, 2, 3, 4]))
                self.assertEqual(extract.call_args.args[2].result(), "ready")
                load.assert_called_once()
                run.assert_called_once()
                self.assertFalse(path.exists())

    def test_bad_input(self):
        for data in [[], ["a", 1, 2, 3, True], [None, 1, 2, 3, 4], ["a", 0, "0", 1, 1]]:
            with self.assertRaises(ValueError):
                ocr.selection_request(io.StringIO(json.dumps(data)))

    def test_bad_selection_request_cancels_preload_cleanly(self):
        events = []

        def fake_preload(cancel, ready, lock_path=None):
            ready.wait(5)
            events.append(("cancelled", cancel.is_set()))
            return None

        with tempfile.TemporaryDirectory() as runtime_dir, \
             patch.dict(os.environ, {"XDG_RUNTIME_DIR": runtime_dir}), \
             patch.object(sys, "argv", ["ocr", "--wait-for-image"]), \
             patch.object(sys, "stdin", io.StringIO(json.dumps(["a", 0, "bad", 1, 1]))), \
             patch.object(ocr, "preload", side_effect=fake_preload), \
             patch.object(ocr, "engine") as engine, \
             patch.object(ocr, "notify") as notify, \
             patch.object(ocr.subprocess, "run") as run:
            self.assertEqual(ocr.main(), 1)
            self.assertEqual(events, [("cancelled", True)])
            engine.assert_not_called()
            run.assert_not_called()
            notify.assert_called_once()

    def test_lock_busy_tracks_real_flock_lifecycle(self):
        with tempfile.TemporaryDirectory() as runtime_dir:
            path = lock_file(runtime_dir)
            self.assertFalse(ocr.lock_busy(path))
            path.touch()
            self.assertFalse(ocr.lock_busy(path))
            holder = hold_lock(runtime_dir)
            try:
                self.assertTrue(ocr.lock_busy(path))
            finally:
                release_lock(holder)
            self.assertFalse(ocr.lock_busy(path))

    def test_lock_busy_returns_false_on_proc_locks_error(self):
        with tempfile.TemporaryDirectory() as runtime_dir:
            path = lock_file(runtime_dir)
            path.touch()
            with patch("builtins.open", side_effect=OSError("unreadable")):
                self.assertFalse(ocr.lock_busy(path))

    def test_competing_select_skips_preload_and_preserves_clipboard(self):
        with tempfile.TemporaryDirectory() as runtime_dir:
            holder = hold_lock(runtime_dir)
            try:
                with patch.dict(os.environ, {"XDG_RUNTIME_DIR": runtime_dir}), \
                     patch.object(sys, "argv", ["ocr", "--select"]), \
                     patch.object(ocr, "preload") as load, \
                     patch.object(ocr, "engine") as engine, \
                     patch.object(ocr, "selected_capture") as capture, \
                     patch.object(ocr, "notify") as notify, \
                     patch.object(ocr.subprocess, "run") as run:
                    self.assertEqual(ocr.main(), 1)
                    load.assert_not_called()
                    engine.assert_not_called()
                    capture.assert_not_called()
                    run.assert_not_called()
                    notify.assert_called_once()
                    self.assertIn("Another OCR capture", notify.call_args.args[1])
            finally:
                release_lock(holder)

    def test_competing_wait_for_image_cancelled_skips_preload(self):
        with tempfile.TemporaryDirectory() as runtime_dir:
            holder = hold_lock(runtime_dir)
            try:
                with patch.dict(os.environ, {"XDG_RUNTIME_DIR": runtime_dir}), \
                     patch.object(sys, "argv", ["ocr", "--wait-for-image"]), \
                     patch.object(sys, "stdin", io.StringIO("")), \
                     patch.object(ocr, "preload") as load, \
                     patch.object(ocr, "engine") as engine, \
                     patch.object(ocr, "notify") as notify, \
                     patch.object(ocr.subprocess, "run") as run:
                    self.assertEqual(ocr.main(), 0)
                    load.assert_not_called()
                    engine.assert_not_called()
                    notify.assert_not_called()
                    run.assert_not_called()
            finally:
                release_lock(holder)

    def test_competing_wait_for_image_request_fails_without_model_and_cleans_input(self):
        with tempfile.TemporaryDirectory() as runtime_dir:
            capture = Path(runtime_dir) / "capture.png"
            capture.write_bytes(b"synthetic")
            holder = hold_lock(runtime_dir)
            try:
                request = json.dumps([str(capture), 0, 0, 10, 10])
                with patch.dict(os.environ, {"XDG_RUNTIME_DIR": runtime_dir}), \
                     patch.object(sys, "argv", ["ocr", "--wait-for-image", "--delete-input"]), \
                     patch.object(sys, "stdin", io.StringIO(request)), \
                     patch.object(ocr, "preload") as load, \
                     patch.object(ocr, "engine") as engine, \
                     patch.object(ocr, "extract") as extract, \
                     patch.object(ocr, "notify") as notify, \
                     patch.object(ocr.subprocess, "run") as run:
                    self.assertEqual(ocr.main(), 1)
                    load.assert_not_called()
                    engine.assert_not_called()
                    extract.assert_not_called()
                    run.assert_not_called()
                    notify.assert_called_once()
                    self.assertFalse(capture.exists())
            finally:
                release_lock(holder)

    def test_competing_image_fails_without_model_and_cleans_input(self):
        with tempfile.TemporaryDirectory() as runtime_dir:
            capture = Path(runtime_dir) / "capture.png"
            capture.write_bytes(b"synthetic")
            holder = hold_lock(runtime_dir)
            try:
                with patch.dict(os.environ, {"XDG_RUNTIME_DIR": runtime_dir}), \
                     patch.object(sys, "argv", ["ocr", "--image", str(capture), "--delete-input"]), \
                     patch.object(ocr, "engine") as engine, \
                     patch.object(ocr, "notify") as notify, \
                     patch.object(ocr.subprocess, "run") as run:
                    self.assertEqual(ocr.main(), 1)
                    engine.assert_not_called()
                    run.assert_not_called()
                    notify.assert_called_once()
                    self.assertFalse(capture.exists())
            finally:
                release_lock(holder)

    def test_preload_skips_when_lock_acquired_during_delay(self):
        with tempfile.TemporaryDirectory() as runtime_dir:
            path = lock_file(runtime_dir)
            path.touch()
            cancel = Event()
            ready = Event()
            holders = []

            def acquire_soon():
                time.sleep(0.05)
                holders.append(hold_lock(runtime_dir))

            worker = Thread(target=acquire_soon)
            worker.start()
            try:
                with patch.object(ocr, "engine") as engine:
                    self.assertIsNone(ocr.preload(cancel, ready, path))
                    engine.assert_not_called()
            finally:
                worker.join(timeout=5)
                for proc in holders:
                    release_lock(proc)

    def test_load_models_stops_if_lock_becomes_busy_mid_load(self):
        with tempfile.TemporaryDirectory() as runtime_dir:
            path = lock_file(runtime_dir)
            path.touch()
            cancel = Event()
            ready = Event()
            holders = []

            def engine_then_lock():
                holders.append(hold_lock(runtime_dir))
                return fake_rapid_ocr()

            try:
                with patch.object(ocr, "engine", side_effect=engine_then_lock) as engine:
                    result = ocr.load_models(cancel, ready, path)
                    self.assertIsNone(result)
                    engine.assert_called_once()
            finally:
                for proc in holders:
                    release_lock(proc)

        with tempfile.TemporaryDirectory() as runtime_dir:
            path = lock_file(runtime_dir)
            path.touch()
            cancel = Event()
            ready = Event()
            holders = []
            loaded = []

            def on_load(stage):
                loaded.append(stage)
                if stage == "det":
                    holders.append(hold_lock(runtime_dir))

            model = fake_rapid_ocr(on_load=on_load)
            try:
                with patch.object(ocr, "engine", return_value=model):
                    result = ocr.load_models(cancel, ready, path)
                    self.assertIsNone(result)
                    self.assertEqual(loaded, ["det"])
            finally:
                for proc in holders:
                    release_lock(proc)

    def test_load_models_ignores_lock_once_ready_is_set(self):
        with tempfile.TemporaryDirectory() as runtime_dir:
            holder = hold_lock(runtime_dir)
            try:
                path = lock_file(runtime_dir)
                cancel = Event()
                ready = Event()
                ready.set()
                model = fake_rapid_ocr()
                with patch.object(ocr, "engine", return_value=model):
                    self.assertIs(ocr.load_models(cancel, ready, path), model)
                    self.assertTrue(model.det_loaded)
                    self.assertTrue(model.rec_loaded)
            finally:
                release_lock(holder)

    def test_extract_falls_back_to_engine_when_prepared_is_none(self):
        with tempfile.TemporaryDirectory() as directory:
            capture = Path(directory) / "sample.png"
            make_synthetic_png(capture)
            prepared = Future()
            prepared.set_result(None)
            model = fake_rapid_ocr("fallback text")
            with patch.object(ocr, "prepare", return_value=(object(), {"inverted_dark": False})), \
                 patch.object(ocr, "ink_edges", return_value=[(0.0, 40.0)]), \
                 patch.object(ocr, "engine", return_value=model) as engine:
                result = ocr.extract(capture, None, prepared)
                engine.assert_called_once()
                self.assertEqual(result["text"], "fallback text\n")

    def test_preload_failure_propagates_without_retry_and_cleans_up(self):
        with tempfile.TemporaryDirectory() as runtime_dir:
            capture = Path(runtime_dir) / "sample.png"
            make_synthetic_png(capture)
            request = json.dumps([str(capture), 0, 0, 64, 24])
            with patch.dict(os.environ, {"XDG_RUNTIME_DIR": runtime_dir}), \
                 patch.object(sys, "argv", ["ocr", "--wait-for-image", "--delete-input"]), \
                 patch.object(sys, "stdin", io.StringIO(request)), \
                 patch.object(ocr, "prepare", return_value=(object(), {"inverted_dark": False})), \
                 patch.object(ocr, "preload", side_effect=RuntimeError("model corrupt")) as load, \
                 patch.object(ocr, "engine") as engine, \
                 patch.object(ocr, "notify") as notify, \
                 patch.object(ocr.subprocess, "run") as run:
                self.assertEqual(ocr.main(), 1)
                load.assert_called_once()
                engine.assert_not_called()
                run.assert_not_called()
                notify.assert_called_once()
                self.assertIn("model corrupt", notify.call_args.args[1])
                self.assertFalse(capture.exists())

    def test_finally_signals_cancel_and_ready_before_clean_input(self):
        observed = {}

        def fake_preload(cancel, ready, lock_path=None):
            observed["cancel"] = cancel
            observed["ready"] = ready
            ready.wait(5)
            return None

        def fake_clean(path, expected):
            observed["cancel_before_clean"] = observed["cancel"].is_set()
            observed["ready_before_clean"] = observed["ready"].is_set()

        with tempfile.TemporaryDirectory() as runtime_dir:
            capture = Path(runtime_dir) / "sample.png"
            capture.write_bytes(b"synthetic")
            request = json.dumps([str(capture), 0, 0, 10, 10])
            with patch.dict(os.environ, {"XDG_RUNTIME_DIR": runtime_dir}), \
                 patch.object(sys, "argv", ["ocr", "--wait-for-image", "--delete-input"]), \
                 patch.object(sys, "stdin", io.StringIO(request)), \
                 patch.object(ocr, "preload", side_effect=fake_preload), \
                 patch.object(ocr, "extract", side_effect=RuntimeError("boom")), \
                 patch.object(ocr, "clean_input", side_effect=fake_clean), \
                 patch.object(ocr, "notify"), \
                 patch.object(ocr.subprocess, "run"):
                self.assertEqual(ocr.main(), 1)
                self.assertTrue(observed["cancel_before_clean"])
                self.assertTrue(observed["ready_before_clean"])

    def test_concurrent_subprocesses_avoid_redundant_model_startup(self):
        with tempfile.TemporaryDirectory() as runtime_dir:
            log_path = Path(runtime_dir) / "events.jsonl"
            holder_ready = Path(runtime_dir) / "holder.ready"
            holder_release = Path(runtime_dir) / "holder.release"
            holder_img = Path(runtime_dir) / "holder.png"
            competing_img = Path(runtime_dir) / "competing.png"
            make_synthetic_png(holder_img)
            make_synthetic_png(competing_img)

            runner = textwrap.dedent(
                f"""
                import json, os, sys, time
                from pathlib import Path
                from types import SimpleNamespace
                sys.path.insert(0, {str(Path(__file__).resolve().parent)!r})
                import ocr

                log_path = Path({str(log_path)!r})
                role = os.environ["TEST_ROLE"]

                def record(event, **extra):
                    with log_path.open("a") as f:
                        f.write(json.dumps({{"role": role, "pid": os.getpid(), "event": event, **extra}}) + "\\n")

                class Boxes:
                    def tolist(self):
                        return [[[0, 0], [40, 0], [40, 12], [0, 12]]]

                class FakeModel:
                    def _load_det_model(self):
                        record("det_load")
                    def _load_rec_model(self):
                        record("rec_load")
                    def __call__(self, array, use_cls=False):
                        if role == "holder":
                            Path({str(holder_ready)!r}).write_text("ready")
                            while not Path({str(holder_release)!r}).exists():
                                time.sleep(0.01)
                        return SimpleNamespace(boxes=Boxes(), txts=[f"ok-{{role}}"], scores=[0.99])

                ocr.engine = lambda: (record("engine_start"), FakeModel())[1]
                ocr.prepare = lambda image, crop=None: (object(), {{"inverted_dark": False}})
                ocr.ink_edges = lambda array, boxes: [(0.0, 40.0)]
                ocr.notify = lambda title, msg: record("notify", title=title, msg=msg)
                ocr.selected_capture = lambda: (record("selected_capture"), None)[1]

                orig_run = ocr.subprocess.run
                def fake_run(cmd, *args, **kwargs):
                    record("subprocess_run", cmd=cmd[0] if cmd else "")
                    return SimpleNamespace(returncode=0, stdout="", stderr="")
                ocr.subprocess.run = fake_run

                raise SystemExit(ocr.main())
                """
            )

            def spawn(role, argv, stdin_mode=subprocess.DEVNULL):
                env = os.environ.copy()
                env["XDG_RUNTIME_DIR"] = runtime_dir
                env["TEST_ROLE"] = role
                return subprocess.Popen(
                    [sys.executable, "-c", runner, *argv],
                    stdin=stdin_mode,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    env=env,
                )

            holder = spawn("holder", ["--image", str(holder_img), "--stdout", "--delete-input"])
            waiter = selector = imager = None
            try:
                wait_for(
                    lambda: holder_ready.exists() or holder.poll() is not None,
                    message="holder did not reach fake model in time",
                )
                if holder.poll() is not None:
                    raise AssertionError(f"holder exited early: {holder.stderr.read()}")

                # Keep the competing selector open past the 0.25s preload delay before cancelling.
                waiter = spawn("waiter_cancel", ["--wait-for-image"], stdin_mode=subprocess.PIPE)
                selector = spawn("competing_select", ["--select"])
                imager = spawn("competing_image", ["--image", str(competing_img), "--delete-input"])
                time.sleep(0.35)
                close_and_collect(waiter)
                close_and_collect(selector)
                close_and_collect(imager)
                self.assertEqual(waiter.returncode, 0)
                self.assertEqual(selector.returncode, 1)
                self.assertEqual(imager.returncode, 1)
            finally:
                for proc in (waiter, selector, imager):
                    cleanup_process(proc)
                holder_release.write_text("go")
                try:
                    holder_out, holder_err = close_and_collect(holder)
                finally:
                    cleanup_process(holder)

            self.assertEqual(holder.returncode, 0, holder_err)
            self.assertEqual(holder_out, "ok-holder\n")
            self.assertFalse(holder_img.exists())
            self.assertFalse(competing_img.exists())
            self.assertFalse(ocr.lock_busy(lock_file(runtime_dir)))

            events = read_events(log_path)
            engine_starts = [e for e in events if e["event"] == "engine_start"]
            self.assertEqual([e["role"] for e in engine_starts], ["holder"])
            self.assertEqual([e for e in events if e["role"] == "waiter_cancel"], [])
            self.assertFalse(any(e["event"] == "selected_capture" for e in events))
            self.assertFalse(any(e["event"] == "subprocess_run" for e in events))

            # A waiter started while busy should avoid preload while locked and
            # still succeed via engine() fallback once the lock clears.
            fallback_img = Path(runtime_dir) / "fallback.png"
            make_synthetic_png(fallback_img)
            fallback_holder = hold_lock(runtime_dir)
            late_waiter = None
            try:
                late_waiter = spawn(
                    "late_waiter",
                    ["--wait-for-image", "--stdout", "--delete-input"],
                    stdin_mode=subprocess.PIPE,
                )
                time.sleep(0.35)
                locked_events = read_events(log_path)
                self.assertFalse(any(e["role"] == "late_waiter" for e in locked_events))
            except BaseException:
                cleanup_process(late_waiter)
                raise
            finally:
                release_lock(fallback_holder)
            try:
                late_waiter.stdin.write(json.dumps([str(fallback_img), 0, 0, 64, 24]) + "\n")
                late_out, late_err = close_and_collect(late_waiter)
            finally:
                cleanup_process(late_waiter)
            self.assertEqual(late_waiter.returncode, 0, late_err)
            self.assertEqual(late_out, "ok-late_waiter\n")
            self.assertFalse(fallback_img.exists())
            all_events = read_events(log_path)
            self.assertEqual(
                [e["role"] for e in all_events if e["event"] == "engine_start"],
                ["holder", "late_waiter"],
            )

    def _spawn_waiter_runner(self, runtime_dir, log_path, extra_code=""):
        runner = textwrap.dedent(
            f"""
            import json, os, sys, time
            from pathlib import Path
            from types import SimpleNamespace
            sys.path.insert(0, {str(Path(__file__).resolve().parent)!r})
            import ocr

            log_path = Path({str(log_path)!r})
            role = os.environ["TEST_ROLE"]

            def record(event, **extra):
                with log_path.open("a") as f:
                    f.write(json.dumps({{"role": role, "pid": os.getpid(), "event": event, **extra}}) + "\\n")

            class Boxes:
                def tolist(self):
                    return [[[0, 0], [40, 0], [40, 12], [0, 12]]]

            class FakeModel:
                def _load_det_model(self):
                    record("det_load")
                def _load_rec_model(self):
                    record("rec_load")
                def __call__(self, array, use_cls=False):
                    record("infer")
                    return SimpleNamespace(boxes=Boxes(), txts=[f"ok-{{role}}"], scores=[0.99])

            orig_preload = ocr.preload
            def wrapped_preload(*args, **kwargs):
                record("preload_enter")
                result = orig_preload(*args, **kwargs)
                record("preload_done", loaded=result is not None)
                return result

            ocr.preload = wrapped_preload
            ocr.engine = lambda: (record("engine_start"), FakeModel())[1]
            ocr.prepare = lambda image, crop=None: (object(), {{"inverted_dark": False}})
            ocr.ink_edges = lambda array, boxes: [(0.0, 40.0)]
            ocr.notify = lambda title, msg: record("notify", title=title, msg=msg)
            ocr.subprocess.run = lambda cmd, *a, **kw: (record("subprocess_run"), SimpleNamespace(returncode=0, stdout="", stderr=""))[1]
            {extra_code}
            raise SystemExit(ocr.main())
            """
        )

        def spawn(role, argv, stdin_mode=subprocess.PIPE):
            env = os.environ.copy()
            env["XDG_RUNTIME_DIR"] = runtime_dir
            env["TEST_ROLE"] = role
            return subprocess.Popen(
                [sys.executable, "-c", runner, *argv],
                stdin=stdin_mode,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                env=env,
            )

        return spawn

    def test_lock_busy_ignore_pid(self):
        with tempfile.TemporaryDirectory() as runtime_dir:
            path = lock_file(runtime_dir)
            with path.open("a") as guard:
                fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
                self.assertTrue(ocr.lock_busy(path))
                self.assertFalse(ocr.lock_busy(path, ignore_pid=os.getpid()))
            holder = hold_lock(runtime_dir)
            try:
                self.assertTrue(ocr.lock_busy(path))
                self.assertTrue(ocr.lock_busy(path, ignore_pid=os.getpid()))
            finally:
                release_lock(holder)

    def test_load_models_ignores_own_flock_before_ready_set(self):
        # 1. Own flock held before load_models() starts.
        with tempfile.TemporaryDirectory() as runtime_dir:
            path = lock_file(runtime_dir)
            cancel = Event()
            ready = Event()
            model = fake_rapid_ocr()
            with path.open("a") as guard:
                fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
                with patch.object(ocr, "engine", return_value=model) as engine:
                    self.assertIs(ocr.load_models(cancel, ready, path), model)
                    engine.assert_called_once()
                    self.assertTrue(model.det_loaded)
                    self.assertTrue(model.rec_loaded)

        # 2. Own flock acquired mid-load (inside engine() and after det load).
        for stage in ("engine", "det"):
            with self.subTest(stage=stage), tempfile.TemporaryDirectory() as runtime_dir:
                path = lock_file(runtime_dir)
                cancel = Event()
                ready = Event()
                guard = path.open("a")
                try:
                    def on_load(current):
                        if stage == "det" and current == "det":
                            fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)

                    model = fake_rapid_ocr(on_load=on_load)

                    def fake_engine():
                        if stage == "engine":
                            fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        return model

                    with patch.object(ocr, "engine", side_effect=fake_engine) as engine:
                        self.assertIs(ocr.load_models(cancel, ready, path), model)
                        engine.assert_called_once()
                        self.assertTrue(model.det_loaded)
                        self.assertTrue(model.rec_loaded)
                finally:
                    guard.close()

    def test_main_does_not_self_cancel_between_flock_and_ready_set(self):
        """Hold main() right after flock() succeeds, before ready.set(), and run load_models()."""
        with tempfile.TemporaryDirectory() as runtime_dir:
            capture = Path(runtime_dir) / "capture.png"
            make_synthetic_png(capture)
            request = json.dumps([str(capture), 0, 0, 64, 24]) + "\n"
            lock_path = lock_file(runtime_dir)
            preload_entered = Event()
            lock_acquired = Event()
            preload_finished = Event()
            orig_flock = fcntl.flock
            model = fake_rapid_ocr("no self cancel")
            preload_results = []
            engine_calls = []

            def fake_engine():
                engine_calls.append("engine")
                return model

            def fake_preload(cancel, ready, watched_lock=None):
                preload_entered.set()
                if not lock_acquired.wait(5):
                    raise AssertionError("main did not acquire flock in time")
                self.assertFalse(ready.is_set())
                result = ocr.load_models(cancel, ready, watched_lock)
                preload_results.append(result)
                preload_finished.set()
                return result

            def gated_flock(fd, op):
                orig_flock(fd, op)
                if Path(os.readlink(f"/proc/self/fd/{fd.fileno()}")) == lock_path:
                    lock_acquired.set()
                    if not preload_finished.wait(5):
                        raise AssertionError("preload did not finish in flock->ready window")

            with patch.dict(os.environ, {"XDG_RUNTIME_DIR": runtime_dir}), \
                 patch.object(sys, "argv", ["ocr", "--wait-for-image", "--stdout", "--delete-input"]), \
                 patch.object(sys, "stdin", io.StringIO(request)), \
                 patch.object(ocr.fcntl, "flock", side_effect=gated_flock), \
                 patch.object(ocr, "preload", side_effect=fake_preload), \
                 patch.object(ocr, "engine", side_effect=fake_engine), \
                 patch.object(ocr, "prepare", return_value=(object(), {"inverted_dark": False})), \
                 patch.object(ocr, "ink_edges", return_value=[(0.0, 40.0)]), \
                 patch.object(sys, "stdout", new_callable=io.StringIO) as stdout:
                self.assertEqual(ocr.main(), 0)
                self.assertEqual(stdout.getvalue(), "no self cancel\n")

            self.assertTrue(preload_entered.is_set())
            self.assertEqual(preload_results, [model])
            self.assertEqual(engine_calls, ["engine"])
            self.assertFalse(capture.exists())
            self.assertFalse(ocr.lock_busy(lock_path))
            self.assertFalse(ocr.lock_busy(preload_lock_file(runtime_dir)))

    def test_acquire_preload_guard_is_nonblocking_and_cleans_up(self):
        with tempfile.TemporaryDirectory() as runtime_dir:
            guard_path = preload_lock_file(runtime_dir)
            first = ocr.acquire_preload_guard(guard_path)
            self.assertIsNotNone(first)
            try:
                self.assertIsNone(ocr.acquire_preload_guard(guard_path))
            finally:
                first.close()
            self.assertFalse(ocr.lock_busy(guard_path))

            opened = []
            orig_open = Path.open

            def tracking_open(self, *args, **kwargs):
                handle = orig_open(self, *args, **kwargs)
                if self == guard_path:
                    opened.append(handle)
                return handle

            with patch.object(Path, "open", tracking_open), \
                 patch.object(ocr.fcntl, "flock", side_effect=RuntimeError("interrupted")):
                with self.assertRaises(RuntimeError):
                    ocr.acquire_preload_guard(guard_path)
            self.assertEqual(len(opened), 1)
            self.assertTrue(opened[0].closed)

    def test_simultaneous_wait_for_image_deduplicates_preload(self):
        with tempfile.TemporaryDirectory() as runtime_dir:
            log_path = Path(runtime_dir) / "events.jsonl"
            spawn = self._spawn_waiter_runner(runtime_dir, log_path)
            waiter_a = waiter_b = None
            try:
                waiter_a = spawn("waiter_a", ["--wait-for-image"])
                waiter_b = spawn("waiter_b", ["--wait-for-image"])
                wait_for(
                    lambda: any(e["event"] == "preload_done" for e in read_events(log_path)),
                    message="neither waiter finished preloading",
                )
                time.sleep(0.35)
                close_and_collect(waiter_a)
                close_and_collect(waiter_b)
                self.assertEqual(waiter_a.returncode, 0)
                self.assertEqual(waiter_b.returncode, 0)
            finally:
                cleanup_process(waiter_a)
                cleanup_process(waiter_b)

            events = read_events(log_path)
            self.assertEqual(len([e for e in events if e["event"] == "preload_enter"]), 1)
            self.assertEqual(len([e for e in events if e["event"] == "engine_start"]), 1)
            self.assertEqual(len([e for e in events if e["event"] == "det_load"]), 1)
            self.assertEqual(len([e for e in events if e["event"] == "rec_load"]), 1)
            self.assertFalse(any(e["event"] in ("notify", "subprocess_run", "infer") for e in events))
            self.assertFalse(ocr.lock_busy(preload_lock_file(runtime_dir)))
            self.assertFalse(ocr.lock_busy(lock_file(runtime_dir)))

    def test_staggered_fast_load_deduplicates_and_non_owner_succeeds(self):
        with tempfile.TemporaryDirectory() as runtime_dir:
            log_path = Path(runtime_dir) / "events.jsonl"
            img_b = Path(runtime_dir) / "b.png"
            make_synthetic_png(img_b)
            spawn = self._spawn_waiter_runner(runtime_dir, log_path)
            waiter_a = waiter_b = None
            try:
                waiter_a = spawn("waiter_a", ["--wait-for-image"])
                wait_for(
                    lambda: any(
                        e["role"] == "waiter_a" and e["event"] == "preload_done" and e["loaded"]
                        for e in read_events(log_path)
                    ),
                    message="waiter_a did not finish fast preload",
                )
                # Start waiter_b AFTER waiter_a already finished loading and is still waiting on stdin.
                waiter_b = spawn("waiter_b", ["--wait-for-image", "--stdout", "--delete-input"])
                time.sleep(0.35)
                mid_events = read_events(log_path)
                self.assertFalse(any(e["role"] == "waiter_b" for e in mid_events))

                # Deliver a valid selection to non-owner waiter_b while waiter_a still waits.
                waiter_b.stdin.write(json.dumps([str(img_b), 0, 0, 64, 24]) + "\n")
                out_b, err_b = close_and_collect(waiter_b)
                self.assertEqual(waiter_b.returncode, 0, err_b)
                self.assertEqual(out_b, "ok-waiter_b\n")
                self.assertFalse(img_b.exists())

                # Now cancel owner waiter_a.
                close_and_collect(waiter_a)
                self.assertEqual(waiter_a.returncode, 0)
            finally:
                cleanup_process(waiter_a)
                cleanup_process(waiter_b)

            events = read_events(log_path)
            self.assertEqual([e["role"] for e in events if e["event"] == "preload_enter"], ["waiter_a"])
            self.assertEqual([e["role"] for e in events if e["event"] == "engine_start"], ["waiter_a", "waiter_b"])
            self.assertEqual([e["role"] for e in events if e["event"] == "infer"], ["waiter_b"])
            self.assertFalse(any(e["event"] in ("notify", "subprocess_run") for e in events))
            self.assertFalse(ocr.lock_busy(preload_lock_file(runtime_dir)))
            self.assertFalse(ocr.lock_busy(lock_file(runtime_dir)))

    def test_simultaneous_wait_for_image_owner_wins_after_non_owner_cancels(self):
        with tempfile.TemporaryDirectory() as runtime_dir:
            log_path = Path(runtime_dir) / "events.jsonl"
            img_a = Path(runtime_dir) / "a.png"
            make_synthetic_png(img_a)
            spawn = self._spawn_waiter_runner(runtime_dir, log_path)
            waiter_a = waiter_b = None
            try:
                waiter_a = spawn("waiter_a", ["--wait-for-image", "--stdout", "--delete-input"])
                wait_for(
                    lambda: any(
                        e["role"] == "waiter_a" and e["event"] == "preload_done" and e["loaded"]
                        for e in read_events(log_path)
                    ),
                    message="waiter_a did not finish preloading",
                )
                waiter_b = spawn("waiter_b", ["--wait-for-image"])
                time.sleep(0.35)
                close_and_collect(waiter_b)
                self.assertEqual(waiter_b.returncode, 0)

                waiter_a.stdin.write(json.dumps([str(img_a), 0, 0, 64, 24]) + "\n")
                out_a, err_a = close_and_collect(waiter_a)
                self.assertEqual(waiter_a.returncode, 0, err_a)
                self.assertEqual(out_a, "ok-waiter_a\n")
                self.assertFalse(img_a.exists())
            finally:
                cleanup_process(waiter_a)
                cleanup_process(waiter_b)

            events = read_events(log_path)
            self.assertEqual([e["role"] for e in events if e["event"] == "preload_enter"], ["waiter_a"])
            self.assertEqual([e["role"] for e in events if e["event"] == "engine_start"], ["waiter_a"])
            self.assertEqual([e["role"] for e in events if e["event"] == "infer"], ["waiter_a"])
            self.assertFalse(ocr.lock_busy(preload_lock_file(runtime_dir)))
            self.assertFalse(ocr.lock_busy(lock_file(runtime_dir)))

    def test_preload_guard_busy_never_blocks_cancel_or_valid_selection(self):
        with tempfile.TemporaryDirectory() as runtime_dir:
            log_path = Path(runtime_dir) / "events.jsonl"
            img = Path(runtime_dir) / "ok.png"
            make_synthetic_png(img)
            spawn = self._spawn_waiter_runner(runtime_dir, log_path)
            holder = hold_lock(runtime_dir, preload_lock_file(runtime_dir))
            cancelled = waiter = None
            try:
                cancelled = spawn("cancelled", ["--wait-for-image"])
                waiter = spawn("valid", ["--wait-for-image", "--stdout", "--delete-input"])
                time.sleep(0.35)
                self.assertEqual(read_events(log_path), [])

                close_and_collect(cancelled)
                self.assertEqual(cancelled.returncode, 0)

                waiter.stdin.write(json.dumps([str(img), 0, 0, 64, 24]) + "\n")
                out, err = close_and_collect(waiter)
                self.assertEqual(waiter.returncode, 0, err)
                self.assertEqual(out, "ok-valid\n")
                self.assertFalse(img.exists())
            finally:
                cleanup_process(cancelled)
                cleanup_process(waiter)
                release_lock(holder)

            events = read_events(log_path)
            self.assertEqual([e["event"] for e in events if e["event"] == "preload_enter"], [])
            self.assertEqual([e["role"] for e in events if e["event"] == "engine_start"], ["valid"])

    def test_preload_guard_released_after_failure_and_bad_request(self):
        with tempfile.TemporaryDirectory() as runtime_dir:
            capture = Path(runtime_dir) / "sample.png"
            make_synthetic_png(capture)
            request = json.dumps([str(capture), 0, 0, 64, 24])
            with patch.dict(os.environ, {"XDG_RUNTIME_DIR": runtime_dir}), \
                 patch.object(sys, "argv", ["ocr", "--wait-for-image", "--delete-input"]), \
                 patch.object(sys, "stdin", io.StringIO(request)), \
                 patch.object(ocr, "prepare", return_value=(object(), {"inverted_dark": False})), \
                 patch.object(ocr, "preload", side_effect=RuntimeError("model corrupt")), \
                 patch.object(ocr, "notify"), \
                 patch.object(ocr.subprocess, "run"):
                self.assertEqual(ocr.main(), 1)
            self.assertFalse(ocr.lock_busy(preload_lock_file(runtime_dir)))

            with patch.dict(os.environ, {"XDG_RUNTIME_DIR": runtime_dir}), \
                 patch.object(sys, "argv", ["ocr", "--wait-for-image"]), \
                 patch.object(sys, "stdin", io.StringIO("not json")), \
                 patch.object(ocr, "preload", return_value=None), \
                 patch.object(ocr, "notify"), \
                 patch.object(ocr.subprocess, "run"):
                self.assertEqual(ocr.main(), 1)
            self.assertFalse(ocr.lock_busy(preload_lock_file(runtime_dir)))

            # Next waiter can acquire the guard and preload normally.
            log_path = Path(runtime_dir) / "events.jsonl"
            spawn = self._spawn_waiter_runner(runtime_dir, log_path)
            after = None
            try:
                after = spawn("after_failure", ["--wait-for-image"])
                wait_for(
                    lambda: any(
                        e["role"] == "after_failure" and e["event"] == "preload_done" and e["loaded"]
                        for e in read_events(log_path)
                    ),
                    message="subsequent waiter could not preload after cleanup",
                )
                close_and_collect(after)
                self.assertEqual(after.returncode, 0)
            finally:
                cleanup_process(after)
            self.assertFalse(ocr.lock_busy(preload_lock_file(runtime_dir)))

    def test_direct_select_wakes_preload_promptly_on_valid_selection(self):
        with tempfile.TemporaryDirectory() as runtime_dir:
            observed = {}
            orig_preload = ocr.preload
            model = fake_rapid_ocr("fast select")

            def tracked_preload(cancel=None, ready=None, lock_path=None):
                observed["ready"] = ready
                observed["cancel"] = cancel
                observed["lock_path"] = lock_path
                observed["preload_enter"] = time.perf_counter()
                result = orig_preload(cancel, ready, lock_path)
                observed["preload_done"] = time.perf_counter()
                return result

            def fake_capture():
                time.sleep(0.03)
                observed["ready_during_capture"] = observed["ready"].is_set()
                tmp = tempfile.TemporaryDirectory(prefix="synth-", dir=runtime_dir)
                path = Path(tmp.name) / "capture.png"
                make_synthetic_png(path)
                observed["capture_done"] = time.perf_counter()
                return tmp, path

            def fake_engine():
                observed["engine_start"] = time.perf_counter()
                observed["ready_at_engine"] = observed["ready"].is_set()
                observed["cancel_at_engine"] = observed["cancel"].is_set()
                return model

            with patch.dict(os.environ, {"XDG_RUNTIME_DIR": runtime_dir}), \
                 patch.object(sys, "argv", ["ocr", "--select", "--stdout"]), \
                 patch.object(sys, "stdout", new_callable=io.StringIO) as stdout, \
                 patch.object(ocr, "preload", side_effect=tracked_preload), \
                 patch.object(ocr, "selected_capture", side_effect=fake_capture), \
                 patch.object(ocr, "engine", side_effect=fake_engine), \
                 patch.object(ocr, "prepare", return_value=(object(), {"inverted_dark": False})), \
                 patch.object(ocr, "ink_edges", return_value=[(0.0, 40.0)]):
                self.assertEqual(ocr.main(), 0)
                self.assertEqual(stdout.getvalue(), "fast select\n")

            self.assertIsNone(observed["lock_path"])
            self.assertFalse(observed["ready_during_capture"])
            self.assertTrue(observed["ready_at_engine"])
            self.assertFalse(observed["cancel_at_engine"])
            wait_after_capture = observed["engine_start"] - observed["capture_done"]
            self.assertLess(wait_after_capture, 0.15)
            self.assertFalse(ocr.lock_busy(lock_file(runtime_dir)))

    def test_direct_select_cancel_keeps_debounce_and_skips_model(self):
        with tempfile.TemporaryDirectory() as runtime_dir:
            observed = {}
            orig_preload = ocr.preload

            def tracked_preload(cancel=None, ready=None, lock_path=None):
                observed["ready"] = ready
                observed["cancel"] = cancel
                result = orig_preload(cancel, ready, lock_path)
                observed["result"] = result
                return result

            def fake_capture():
                # Ensure preload stays debounced while selection is still open.
                time.sleep(0.04)
                observed["ready_before_cancel"] = observed["ready"].is_set()
                observed["cancel_before_cancel"] = observed["cancel"].is_set()
                observed["cancel_at"] = time.perf_counter()
                return None

            with patch.dict(os.environ, {"XDG_RUNTIME_DIR": runtime_dir}), \
                 patch.object(sys, "argv", ["ocr", "--select"]), \
                 patch.object(ocr, "preload", side_effect=tracked_preload), \
                 patch.object(ocr, "selected_capture", side_effect=fake_capture), \
                 patch.object(ocr, "engine") as engine, \
                 patch.object(ocr, "notify") as notify, \
                 patch.object(ocr.subprocess, "run") as run:
                self.assertEqual(ocr.main(), 0)
                engine.assert_not_called()
                notify.assert_not_called()
                run.assert_not_called()

            elapsed = time.perf_counter() - observed["cancel_at"]
            self.assertFalse(observed["ready_before_cancel"])
            self.assertFalse(observed["cancel_before_cancel"])
            self.assertTrue(observed["cancel"].is_set())
            self.assertTrue(observed["ready"].is_set())
            self.assertIsNone(observed["result"])
            self.assertLess(elapsed, 0.15)

    def test_direct_select_is_independent_of_preload_lock(self):
        with tempfile.TemporaryDirectory() as runtime_dir:
            holder = hold_lock(runtime_dir, preload_lock_file(runtime_dir))
            observed = {}
            model = fake_rapid_ocr("independent")
            try:
                def fake_capture():
                    time.sleep(0.01)
                    tmp = tempfile.TemporaryDirectory(prefix="synth-", dir=runtime_dir)
                    path = Path(tmp.name) / "capture.png"
                    make_synthetic_png(path)
                    observed["capture_done"] = time.perf_counter()
                    return tmp, path

                def fake_engine():
                    observed["engine_start"] = time.perf_counter()
                    return model

                with patch.dict(os.environ, {"XDG_RUNTIME_DIR": runtime_dir}), \
                     patch.object(sys, "argv", ["ocr", "--select", "--stdout"]), \
                     patch.object(sys, "stdout", new_callable=io.StringIO) as stdout, \
                     patch.object(ocr, "selected_capture", side_effect=fake_capture), \
                     patch.object(ocr, "engine", side_effect=fake_engine), \
                     patch.object(ocr, "prepare", return_value=(object(), {"inverted_dark": False})), \
                     patch.object(ocr, "ink_edges", return_value=[(0.0, 40.0)]):
                    self.assertEqual(ocr.main(), 0)
                    self.assertEqual(stdout.getvalue(), "independent\n")

                self.assertLess(observed["engine_start"] - observed["capture_done"], 0.15)
                self.assertTrue(ocr.lock_busy(preload_lock_file(runtime_dir)))
            finally:
                release_lock(holder)


class AssetVersionTests(unittest.TestCase):
    HERE = Path(__file__).resolve().parent
    PREVIOUS_WORKERS = (
        "0eec9fac5dc1990f4f6ccb1680cfff996285d1c371e34b54c4ac03024dd558ed",
        "1d927b8704483d40b05180bb49c7dd26478be72c4903129d4c18406b182c801f",
    )

    def _populate_config_root(self, root, ocr_bytes):
        for item in json.loads((self.HERE / "integration.json").read_text()):
            path = root / item["path"]
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(item["before"])
        for rel, asset in json.loads((self.HERE / "assets.json").read_text()).items():
            path = root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(ocr_bytes if rel == "hypr/custom/ocr/ocr.py" else (self.HERE / asset).read_bytes())

    def test_asset_versions_records_exact_sha256_entries(self):
        versions = json.loads((self.HERE / "asset-versions.json").read_text())
        ocr_hashes = versions["hypr/custom/ocr/ocr.py"]
        for expected in self.PREVIOUS_WORKERS:
            self.assertIn(expected, ocr_hashes)
        self.assertEqual(len(ocr_hashes), len(set(ocr_hashes)))
        for entries in versions.values():
            for digest in entries:
                self.assertEqual(len(digest), 64)
                self.assertTrue(all(ch in "0123456789abcdef" for ch in digest))

    def test_asset_upgrade_restore_and_reject_unknown_edit(self):
        import customizations

        # Use a distinct, approved predecessor even in a source archive or nested checkout.
        previous = b"# earlier OCR worker\n"
        with tempfile.TemporaryDirectory() as directory:
            package = Path(directory) / "package"
            package.mkdir()
            assets = json.loads((self.HERE / "assets.json").read_text())
            for name in ("assets.json", "integration.json", *assets.values()):
                (package / name).write_bytes((self.HERE / name).read_bytes())
            versions = {"hypr/custom/ocr/ocr.py": [hashlib.sha256(previous).hexdigest()]}
            (package / "asset-versions.json").write_text(json.dumps(versions))
            self.enterContext(patch.object(customizations, "HERE", package))

            root = Path(directory) / "config"
            backups = Path(directory) / "backups"
            self._populate_config_root(root, previous)

            saved = customizations.install(root, backups)
            self.assertEqual(customizations.plan(root), [])
            installed = root / "hypr/custom/ocr/ocr.py"
            self.assertEqual(installed.read_bytes(), (self.HERE / "ocr.py").read_bytes())

            # Refuse restore if edited after install.
            edited = installed.read_bytes() + b"\n# local edit\n"
            installed.write_bytes(edited)
            with self.assertRaisesRegex(RuntimeError, "Edited after install"):
                customizations.restore(root, saved)
            self.assertEqual(installed.read_bytes(), edited)

            # Reject unknown edit during upgrade planning and install.
            with self.assertRaisesRegex(RuntimeError, "Changed custom asset"):
                customizations.plan(root)
            with self.assertRaisesRegex(RuntimeError, "Changed custom asset"):
                customizations.install(root, backups)

            # Clean restore back to the original recorded bytes works.
            installed.write_bytes((self.HERE / "ocr.py").read_bytes())
            customizations.restore(root, saved)
            self.assertEqual(installed.read_bytes(), previous)
