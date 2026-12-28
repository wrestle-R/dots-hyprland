"""Simulate native lock requests without locking the user's session."""
from pathlib import Path
import os
import subprocess
import tempfile
import unittest

class LockSession(unittest.TestCase):
    def check_request(self, mode):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for cmd, body in {
                'qs': '''echo "$*" >>calls
if [ "$1" = "-n" ]; then touch started; exit 0; fi
[ "$*" = "-c ii ipc call lock activate" ] || exit 2
[ "$MODE" != "missing" ] || [ -f started ]''',
                'hyprctl': '''[ "$MODE" = "failure" ] && echo '{"locked":false}' || echo '{"locked":true}' ''',
                'notify-send': 'touch notified',
                'sleep': 'exit 0',
            }.items():
                path = root/cmd
                path.write_text('#!/bin/sh\n'+body+'\n')
                path.chmod(0o755)
            env = dict(os.environ, MODE=mode, PATH=directory+':/usr/bin')
            run = subprocess.run(['bash', Path(__file__).with_name('lock-session.sh').resolve()],
                                 env=env,cwd=root,timeout=8)
            self.assertEqual(run.returncode, int(mode=='failure'))
            self.assertEqual((root/'notified').exists(),mode=='failure')
            calls = (root/'calls').read_text().splitlines()
            self.assertEqual(calls.count('-n -d -c ii'),int(mode=='missing'))
            self.assertEqual(calls.count('-c ii ipc call lock activate'),2 if mode=='missing' else 1)

    def test_lock(self):
        for mode in ['ready','missing','failure']:
            with self.subTest(mode=mode):
                self.check_request(mode)
