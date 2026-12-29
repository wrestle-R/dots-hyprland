"""Exercise the lock helper without touching a graphical session."""
from pathlib import Path
import os
import subprocess
import tempfile
import unittest


class LockSession(unittest.TestCase):
    def run_helper(self, mode, *args):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = root / 'illogical-impulse/config.json'
            config.parent.mkdir()
            if mode == 'external':
                config.write_text('{"lock":{"useHyprlock":true}}')
            for cmd, body in {
                'qs': '''case "$*" in
  "-c ii ipc call lock activate")
    [ "$MODE" != missing ] || [ -f started ];;
  "-c ii ipc call slumber status")
    case "$MODE" in
      orphan|external) echo '{"secure":false}';;
      invalid) echo '{"secure":"true"}';;
      *) echo '{"secure":true}';;
    esac;;
  "-c ii list --json") echo '[{"pid":1234}]';;
  *) exit 2;;
esac''',
                'hyprctl': '''case "$*" in
  "-j locked")
    case "$MODE" in
      shutdown) exit 1;;
      unlocked) echo '{"locked":false}';;
      *) echo '{"locked":true}';;
    esac;;
  dispatch*'qs -n -c ii'*) touch started;;
  dispatch*'--watch 1234'*) exit 0;;
  *) exit 2;;
esac''',
                'pidwait': 'exit 0',
                'pgrep': '[ "$MODE" = external ]',
                'notify-send': 'touch notified',
                'sleep': 'exit 0',
            }.items():
                path = root / cmd
                path.write_text('#!/bin/sh\necho "' + cmd + ' $*" >>calls\n' + body + '\n')
                path.chmod(0o755)
            env = dict(os.environ, MODE=mode, PATH=directory+':/usr/bin',
                       XDG_RUNTIME_DIR=directory, XDG_CONFIG_HOME=directory, HOME=directory)
            run = subprocess.run(['bash', Path(__file__).with_name('lock-session.sh').resolve(), *args],
                                 env=env, cwd=root, timeout=8)
            return run.returncode, (root/'calls').read_text(), (root/'notified').exists()

    def test_native_lock(self):
        code, calls, warned = self.run_helper('ready')
        self.assertEqual((code, warned), (0, False))
        self.assertNotIn('qs -n', calls)
        self.assertIn('--watch 1234', calls)

    def test_missing_shell_is_started_by_compositor(self):
        code, calls, warned = self.run_helper('missing')
        self.assertEqual((code, warned), (0, False))
        self.assertIn('hyprctl dispatch hl.dsp.exec_cmd(', calls)
        self.assertEqual(calls.count('qs -n -c ii'), 1)
        self.assertEqual(calls.count('ipc call lock activate'), 2)

    def test_external_locker(self):
        code, calls, warned = self.run_helper('external')
        self.assertEqual((code, warned), (0, False))
        self.assertNotIn('--watch', calls)

    def test_require_both_confirmations(self):
        for mode in ('unlocked', 'orphan', 'invalid'):
            with self.subTest(mode=mode):
                code, calls, warned = self.run_helper(mode)
                self.assertEqual((code, warned), (1, True))
                self.assertNotIn('--watch', calls)

    def test_recover_once_after_exit_while_locked(self):
        code, calls, warned = self.run_helper('missing', '--watch', '1234')
        self.assertEqual((code, warned), (0, False))
        self.assertIn('pidwait', calls)
        self.assertIn('qs -n -c ii', calls)
        self.assertNotIn('--watch', calls)

    def test_ignore_exit_after_unlock_or_logout(self):
        for mode in ('unlocked', 'shutdown'):
            with self.subTest(mode=mode):
                code, calls, warned = self.run_helper(mode, '--watch', '1234')
                self.assertEqual((code, warned), (0, False))
                self.assertNotIn('lock activate', calls)
                self.assertNotIn('dispatch', calls)


if __name__ == '__main__':
    unittest.main()
