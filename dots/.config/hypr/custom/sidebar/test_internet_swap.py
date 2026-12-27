"""Exercise the sidebar bridge with private local sockets and a fake launcher."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import unittest

BRIDGE = Path(__file__).with_name("internet-swap-sidebar.py")


class BridgeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.env = dict(os.environ, HOME=tmp.name, XDG_RUNTIME_DIR=tmp.name,
                        TMPDIR=tmp.name, USER="test")

    def exchange(self, command, reply, fallback=False):
        runtime = self.root
        if fallback:
            self.env.pop("XDG_RUNTIME_DIR")
            runtime /= "internet-swap-test"
        directory = runtime / "internet-swap"
        directory.mkdir(parents=True)
        with socket.socket(socket.AF_UNIX) as server:
            server.settimeout(4)
            server.bind(str(directory / "socket"))
            server.listen()
            with subprocess.Popen([sys.executable, BRIDGE, command], env=self.env,
                                  stdout=subprocess.PIPE, text=True) as proc:
                try:
                    with server.accept()[0] as client:
                        client.settimeout(4)
                        expected = "status" if command == "watch" else command
                        with client.makefile("rb") as stream:
                            self.assertEqual(stream.readline(), (expected + "\n").encode())
                        client.sendall((json.dumps(reply) + "\n").encode())
                    return json.loads(proc.stdout.readline())
                finally:
                    if command == "watch":
                        proc.terminate()

    def test_watch_reports_status(self):
        state = {"enabled": True, "current": "test", "networks": [{"name": "Café"}]}
        self.assertEqual(self.exchange("watch", state), dict(state, ok=True))

    def test_fallback_runtime(self):
        self.assertEqual(self.exchange("disable", {"ok": True}, True), {"ok": True})

    def test_malformed_status(self):
        self.assertFalse(self.exchange("watch", [])["ok"])

    def test_error(self):
        self.assertEqual(self.exchange("enable", {"error": "busy"}), {"ok": False, "message": "busy"})

    def test_open_desktop(self):
        app = self.root / ".local/bin/internet-swap.AppImage"
        app.parent.mkdir(parents=True)
        app.write_text("#!/bin/sh\nexit 0\n")
        app.chmod(0o755)
        result = subprocess.check_output([sys.executable, BRIDGE, "open"], env=self.env, timeout=4)
        self.assertEqual(json.loads(result), {"ok": True})


if __name__ == "__main__":
    unittest.main()
