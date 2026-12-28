"""Lid transitions with fake sensor events and an ordinary pipe as inhibitor."""
import contextlib
import io
import json
import os
from pathlib import Path
import select
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import slumber_backend as backend


class LidWatcher(unittest.TestCase):
    def test_switch_wakeup_state_changes_and_disconnect(self):
        event, writer = os.pipe()
        observer, inhibitor = os.pipe()
        self.addCleanup(os.close, writer)
        self.addCleanup(os.close, observer)
        os.write(writer, b"switch")
        output = io.StringIO()
        with (
            patch.object(backend, "lid_paths", return_value=["sensor"]),
            patch.object(backend, "lid_events", return_value=event),
            patch.object(backend, "lid_closed", side_effect=[False, True, True, False, OSError("gone")]),
            patch.object(backend.select, "select", side_effect=[([event], [], []), ([], [], []), OSError()]),
            patch.object(backend.time, "sleep") as sleep,
            contextlib.redirect_stdout(output),
            self.assertRaisesRegex(OSError, "gone"),
        ):
            backend.monitor_lid(inhibitor)
        self.assertEqual([json.loads(line)["closed"] for line in output.getvalue().splitlines()],
                         [False, True, False])
        sleep.assert_called_once_with(0.5)
        self.assertEqual(os.read(observer, 1), b"")
        with self.assertRaises(OSError):
            os.fstat(event)

    def test_no_dedicated_switch_keeps_half_second_fallback(self):
        observer, inhibitor = os.pipe()
        self.addCleanup(os.close, observer)
        with (
            patch.object(backend, "lid_paths", return_value=["one", "two"]),
            patch.object(backend, "lid_events") as switch,
            patch.object(backend, "lid_closed", side_effect=[False, OSError("gone")]),
            patch.object(backend.time, "sleep") as sleep,
            contextlib.redirect_stdout(io.StringIO()),
            self.assertRaises(OSError),
        ):
            backend.monitor_lid(inhibitor)
        switch.assert_not_called()
        sleep.assert_called_once_with(0.5)

    def test_exec_keeps_inhibitor_until_watcher_stops(self):
        # Exercise the real exec boundary without talking to logind or hardware.
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "state").write_text("state: closed")
            script = root / "watch.py"
            script.write_text(f"""import sys
sys.path.insert(0, {str(Path(backend.__file__).parent)!r})
import slumber_backend as backend
backend.__file__ = __file__
backend.lid_paths = lambda: ['state']
backend.lid_events = lambda: None
if sys.argv[1] == 'watch-lid':
    from unittest.mock import MagicMock
    gi = sys.modules['gi'] = MagicMock()
    sys.modules['gi.repository'] = gi.repository
    result, fds = MagicMock(), MagicMock()
    fds.get.return_value = int(sys.argv.pop())
    gi.repository.Gio.bus_get_sync.return_value.call_with_unix_fd_list_sync.return_value = result, fds
backend.main()
""")
            observer, inhibitor = os.pipe()
            self.addCleanup(os.close, observer)
            with subprocess.Popen([sys.executable, script, "watch-lid", str(inhibitor)],
                                  cwd=root, pass_fds=(inhibitor,), stdout=subprocess.PIPE) as proc:
                os.close(inhibitor)
                try:
                    self.assertTrue(select.select([proc.stdout], [], [], 5)[0])
                    self.assertEqual(json.loads(proc.stdout.readline()), {"ready": True, "closed": True})
                    self.assertFalse(select.select([observer], [], [], 0)[0])
                    self.assertIn(b"--monitor-inhibited-lid", Path(f"/proc/{proc.pid}/cmdline").read_bytes())
                finally:
                    proc.terminate()
                    proc.wait(timeout=5)
            self.assertEqual(os.read(observer, 1), b"")
