"""Drive actual watch loops with a fake clock and no desktop services."""
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import unittest
from unittest.mock import patch


def load(filename):
    spec = importlib.util.spec_from_file_location("watcher", Path(__file__).with_name(filename))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class EndOfSamples(Exception):
    pass


class Watchers(unittest.TestCase):
    def run_loop(self, module, run, method, samples):
        output = io.StringIO()
        with (patch.object(module, method, side_effect=samples) as query,
              patch.object(module.time, "sleep", side_effect=[None]*(len(samples)-1)+[EndOfSamples]),
              patch.object(module.time, "monotonic", side_effect=range(len(samples))),
              patch("sys.argv", ["test", "watch"]), contextlib.redirect_stdout(output),
              self.assertRaises(EndOfSamples)):
            run()
        self.assertEqual(query.call_count, len(samples))
        return [json.loads(line) for line in output.getvalue().splitlines()]

    def test_player_progress_and_recovery(self):
        player = load("spotify-sidebar.py")
        states = [{"ok": True, "position_ms": n} for n in (5, 5, 6, 6, 5)]
        self.assertEqual(self.run_loop(player, player.watch, "state", states), states[::2])

    def test_swap_disconnect_and_recovery(self):
        swap = load("internet-swap-sidebar.py")
        samples = [{"enabled": True}, {"enabled": True}, OSError(), OSError(), {"enabled": True}]
        rows = self.run_loop(swap, swap.main, "request", samples)
        self.assertEqual([r["ok"] for r in rows], [True, False, True])

    def test_idle_and_active_rates(self):
        speed = load("hyprtrack-summary.py")
        samples = [{"wifi": (1, rx, 0)} for rx in (0, 0, 0, 10, 20, 20)]
        rows = self.run_loop(speed, speed.watch_speed, "network_counters", samples)
        self.assertEqual([r["rxBytesPerSecond"] for r in rows], [None, 0, 10, 0])
