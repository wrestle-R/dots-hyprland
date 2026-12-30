import hashlib
import importlib.util
from pathlib import Path
import sqlite3
import tempfile
import unittest


HERE = Path(__file__).resolve().parent


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


summary = load("sidebar_summary", HERE / "hyprtrack-summary.py")
installer = load("sidebar_installer", HERE / "customizations.py")


class SummaryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.database = Path(self.temp.name) / "activity.db"
        self.connection = sqlite3.connect(self.database)
        self.addCleanup(self.connection.close)
        self.connection.execute("CREATE TABLE activity_samples (sampled_at TEXT, ended_at TEXT, last_seen_at TEXT)")
        self.now = summary.parse_timestamp("2026-10-26T12:00:00+05:30")

    def add(self, start, end=None, seen=None):
        self.connection.execute("INSERT INTO activity_samples VALUES (?, ?, ?)", (start, end, seen))
        self.connection.commit()

    def result(self):
        return summary.summarize(self.database, self.now)

    def test_overnight_session_is_split_at_ist_midnight(self):
        self.add("2026-10-25T23:45:00+05:30", "2026-10-26T00:30:00+05:30")
        result = self.result()
        self.assertEqual(result["todayMinutes"], 30)
        self.assertEqual(result["days"][-2]["minutes"], 15)
        self.assertEqual(result["averageMinutes"], 22.5)

    def test_open_session_stops_at_last_checkpoint(self):
        self.add("2026-10-26T09:00:00+05:30", seen="2026-10-26T09:15:00+05:30")
        result = self.result()
        self.assertEqual(result["todayMinutes"], 15)
        self.assertTrue(result["quiet"])

    def test_closed_session_uses_end_in_preference_to_checkpoint(self):
        self.add("2026-10-26T09:00:00+05:30", "2026-10-26T10:00:00+05:30", "2026-10-26T09:15:00+05:30")
        self.assertEqual(self.result()["todayMinutes"], 60)

    def test_future_checkpoint_capped_at_now(self):
        self.add("2026-10-26T11:45:00+05:30", seen="2026-10-26T13:00:00+05:30")
        self.assertEqual(self.result()["todayMinutes"], 15)

    def test_offset_equivalent_timestamp_uses_ist_day(self):
        self.add("2026-10-25T18:15:00Z", "2026-10-25T19:00:00Z")
        self.assertEqual(self.result()["todayMinutes"], 30)
        self.assertEqual(self.result()["days"][-2]["minutes"], 15)

    def test_mixed_offsets_preserve_fractional_checkpoints_and_today(self):
        self.add("2026-10-25T23:59:30.500+05:30", "2026-10-25T18:30:30.500Z")
        self.add("2026-10-25T18:30:30.500Z", seen="2026-10-26T00:16:30.500+05:45")
        result = self.result()
        self.assertEqual(result["days"][-2]["minutes"], 0.49)
        self.assertEqual(result["todayMinutes"], 1.51)
        self.assertEqual(result["latestAt"], "2026-10-26T00:01:30.500000+05:30")

    def test_out_of_order_intervals_use_local_days_and_clip_at_now(self):
        self.now = summary.parse_timestamp("2026-11-02T00:01:00+05:30")
        # The US clock repeats 01:00, but these instants are 30 minutes apart.
        self.add("2026-11-01T01:45:00-04:00", "2026-11-01T01:15:00-05:00")
        self.add("2026-11-01T18:29:30Z", "2026-11-01T18:35:00Z")
        self.add("2026-10-27T23:45:00+05:30", "2026-10-28T00:00:00+05:30")
        days = self.result()["days"]
        self.assertEqual([day["minutes"] for day in days], [15, 0, 0, 0, 0, 30.5, 1])
        self.assertEqual([day["date"] for day in days[-2:]], ["2026-11-01", "2026-11-02"])

    def test_missing_offset_remains_an_error(self):
        self.add("2026-10-26T01:59:00.000", "2026-10-26T07:30:30.000+05:30")
        with self.assertRaisesRegex(ValueError, "no timezone"):
            self.result()

    def test_range_crossing_start_is_clipped(self):
        self.add("2026-10-19T23:00:00+05:30", "2026-10-20T01:00:00+05:30")
        self.add("2026-10-19T09:00:00+05:30", "2026-10-19T12:00:00+05:30")
        result = self.result()
        self.assertEqual(result["days"][0]["minutes"], 60)
        self.assertEqual(sum(day["minutes"] for day in result["days"]), 60)
        self.assertEqual(result["averageMinutes"], 60)

    def test_indexed_week_keeps_offsets_and_long_sessions(self):
        self.connection.execute("CREATE INDEX by_end ON activity_samples(ended_at)")
        # Ends at 00:15 IST, even though the recorded end date is the day before.
        self.add("2026-09-01T12:00:00Z", "2026-10-19T06:45:00-12:00")
        self.add("2026-10-26T10:00:00+05:30", seen="2026-10-26T10:15:00+05:30")
        self.add("2026-10-26T10:15:00+05:30")
        result = self.result()
        self.assertEqual(result["days"][0]["minutes"], 15)
        self.assertEqual(result["todayMinutes"], 16)
        self.assertEqual(result["latestAt"], "2026-10-26T10:15:00+05:30")

    def test_minute_only_schema_without_end_index(self):
        self.connection.execute("DROP TABLE activity_samples")
        self.connection.execute("CREATE TABLE activity_samples(sampled_at TEXT)")
        self.connection.execute("INSERT INTO activity_samples VALUES ('2026-10-26T11:59:30+05:30')")
        self.connection.commit()
        self.assertEqual(self.result()["todayMinutes"], 0.5)

    def test_legacy_minute_fallback_and_empty_state(self):
        self.assertEqual(self.result()["averageMinutes"], 0)
        self.assertEqual(len(self.result()["days"]), 7)
        self.add("2026-10-26T11:59:30+05:30")
        self.assertEqual(self.result()["todayMinutes"], 0.5)

    def test_read_does_not_change_database_and_missing_path_not_created(self):
        self.add("2026-10-26T11:00:00+05:30", seen="2026-10-26T11:59:45+05:30")
        before = hashlib.sha256(self.database.read_bytes()).hexdigest()
        self.assertFalse(self.result()["quiet"])
        self.assertEqual(before, hashlib.sha256(self.database.read_bytes()).hexdigest())
        missing = self.database.parent / "missing.db"
        with self.assertRaises(sqlite3.OperationalError):
            summary.summarize(missing, self.now)
        self.assertFalse(missing.exists())

    def test_database_path_preserves_literal_uri_characters(self):
        self.add("2026-10-26T11:00:00+05:30", "2026-10-26T11:45:00+05:30")
        alias = self.database.parent / "usage ?mode=rw#100% café.db"
        alias.symlink_to(self.database)
        self.assertEqual(summary.summarize(str(alias), self.now), self.result())
        self.connection.close()
        alias.unlink()
        self.database.rename(alias)
        self.assertEqual(summary.summarize(str(alias), self.now)["todayMinutes"], 45)

    def test_committed_wal_data_is_visible(self):
        self.connection.execute("PRAGMA journal_mode=WAL")
        self.add("2026-10-26T11:00:00+05:30", "2026-10-26T11:45:00+05:30")
        self.assertEqual(self.result()["todayMinutes"], 45)


class NetworkTests(unittest.TestCase):
    def test_rates_ignore_new_reset_and_recreated_interfaces(self):
        self.assertEqual(summary.network_rates({"wlan0": (2, 1000, 500)}, {"wlan0": (2, 3000, 1000)}, 2), (1000, 250))
        for current in [{"wlan0": (3, 900000, 800000)}, {"wlan0": (2, 2, 1)}, {"eth0": (4, 80000, 90000)}]:
            self.assertEqual(summary.network_rates({"wlan0": (2, 1000, 500)}, current, 1), (0, 0))
        self.assertEqual(summary.network_rates({}, {}, 0), (None, None))

    def test_only_active_physical_counters_are_read(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for name, physical, state in [("lo", False, "up"), ("tun0", False, "up"), ("wlan0", True, "up"), ("eth0", True, "down")]:
                path = root / name
                (path / "statistics").mkdir(parents=True)
                if physical: (path / "device").mkdir()
                for file, value in [("operstate", state), ("ifindex", "2"), ("statistics/rx_bytes", "1000"), ("statistics/tx_bytes", "200")]:
                    (path / file).write_text(value)
            self.assertEqual(summary.network_counters(root), {"wlan0": (2, 1000, 200)})

    def test_today_total_uses_ist_and_both_directions_without_mutation(self):
        connection = sqlite3.connect(":memory:")
        self.addCleanup(connection.close)
        now = summary.parse_timestamp("2026-10-27T12:00:00+05:30")
        midnight = now.replace(hour=0)
        self.assertIsNone(summary.today_internet(connection, midnight, now))
        connection.execute("CREATE TABLE network_samples(sampled_at INTEGER, rx_bytes INTEGER, tx_bytes INTEGER)")
        connection.execute("CREATE TABLE network_daily_summaries(day TEXT, rx_bytes INTEGER, tx_bytes INTEGER)")
        connection.executemany("INSERT INTO network_samples VALUES(?,?,?)", [(int(midnight.timestamp())-1, 10000, 10000), (int(midnight.timestamp()), 100, 25), (int(now.timestamp()), 50, 5), (int(now.timestamp())+1, 9999, 9999)])
        connection.executemany("INSERT INTO network_daily_summaries VALUES(?,?,?)", [("2026-10-27", 20, 10), ("2026-10-26", 9000, 9000)])
        connection.execute("PRAGMA query_only=ON")
        self.assertEqual(summary.today_internet(connection, midnight, now), 210)


class InstallationTests(unittest.TestCase):
    def setUp(self):
        import json
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "config"
        self.backups = Path(self.temp.name) / "backups"
        edits = json.loads((HERE / "sidebar-integration.json").read_text())
        for edit in edits:
            target = self.root / edit["path"]
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(edit["before"])
        self.edit = edits[0]
        self.content = self.root / self.edit["path"]
        self.content.parent.mkdir(parents=True, exist_ok=True)
        self.content.write_text(self.edit["before"])

    def test_install_is_idempotent_and_restore_preserves_fallback(self):
        installer.install(self.root, self.backups)
        self.assertEqual(self.content.read_text(), self.edit["after"])
        self.assertEqual(installer.plan(self.root), [])
        snapshots = list(self.backups.iterdir())
        installer.install(self.root, self.backups)
        self.assertEqual(list(self.backups.iterdir()), snapshots)
        installer.restore(self.root, self.backups, snapshots[0])
        self.assertEqual(self.content.read_text(), self.edit["before"])
        self.assertFalse((self.content.parent / "SidebarDashboard.qml").exists())
        self.assertEqual(len(list(self.backups.iterdir())), 2)

    def test_unknown_upstream_or_asset_edits_stop_before_install(self):
        self.content.write_text(self.edit["before"] + "\n// user change\n")
        with self.assertRaises(installer.CompatibilityError):
            installer.install(self.root, self.backups)
        self.assertFalse(self.backups.exists())
        self.content.write_text(self.edit["before"])
        (self.content.parent / "SidebarDashboard.qml").write_text("// user asset\n")
        with self.assertRaises(installer.CompatibilityError):
            installer.install(self.root, self.backups)
        self.assertEqual(self.content.read_text(), self.edit["before"])

    def test_retirement_requires_a_migrated_launcher_and_known_files(self):
        from unittest.mock import patch
        import hashlib
        shell = self.root / "quickshell/ii"
        service = shell / "services/Todo.qml"
        service.parent.mkdir(exist_ok=True)
        launcher = service.with_name("LauncherSearch.qml")
        launcher.write_text("Todo.addTask(args)")
        service.write_bytes(b"legacy")
        with self.assertRaises(installer.CompatibilityError):
            installer.install(self.root, self.backups)
        launcher.write_text("updated")
        with self.assertRaises(installer.CompatibilityError):
            installer.install(self.root, self.backups)
        original = Path.read_text
        def read(path, *args, **kwargs):
            if path.name == "retired.json":
                return '{"quickshell/ii/services/Todo.qml":["' + hashlib.sha256(b"legacy").hexdigest() + '"]}'
            return original(path, *args, **kwargs)
        with patch.object(Path, "read_text", read):
            installer.install(self.root, self.backups)
            self.assertFalse(service.exists())
            self.assertEqual(installer.plan(self.root), [])

    def test_upgrade_preserves_a_custom_tray_helper(self):
        helper = self.root / "quickshell/ii/services/tray-owner.py"
        helper.parent.mkdir(parents=True, exist_ok=True)
        helper.write_text("# local edits")
        with self.assertRaises(installer.CompatibilityError):
            installer.install(self.root, self.backups)
        self.assertEqual(helper.read_text(), "# local edits")
        self.assertFalse(self.backups.exists())
        self.assertEqual(self.content.read_text(), self.edit["before"])

    def test_partial_write_failure_rolls_back(self):
        from unittest.mock import patch
        original = installer.write_atomic
        count = 0

        def failing_write(*args, **kwargs):
            nonlocal count
            count += 1
            if count == 3:
                raise OSError("simulated write failure")
            return original(*args, **kwargs)

        with patch.object(installer, "write_atomic", failing_write):
            with self.assertRaises(OSError):
                installer.install(self.root, self.backups)
        self.assertEqual(self.content.read_text(), self.edit["before"])
        self.assertFalse((self.content.parent / "HyprTrackSummary.qml").exists())

    def test_upgrade_preserves_custom_shortcuts_and_settings_suffix(self):
        self.content.write_text(self.edit["previous"][-1])
        keybinds = self.root / "hypr/custom/keybinds.lua"
        keybinds.parent.mkdir(parents=True)
        original = 'hl.bind("SUPER + W", "zen-browser")\n'
        suffix = '\n-- Local settings shortcuts (managed integration)\n-- existing settings integration\n'
        keybinds.write_text(original + suffix)
        installer.install(self.root, self.backups)
        updated = keybinds.read_text()
        self.assertTrue(updated.startswith(original))
        self.assertTrue(updated.endswith(suffix))
        self.assertEqual(updated.count(installer.SPOTIFY_HOOK), 1)
        self.assertEqual(installer.plan(self.root), [])

    def test_internet_swap_startup_preserves_existing_collector(self):
        execs = self.root / "hypr/custom/execs.lua"
        execs.parent.mkdir(parents=True)
        original = '-- existing collector\nhl.on("hyprland.start", function() hl.exec_cmd("collector") end)\n'
        execs.write_text(original)
        installer.install(self.root, self.backups)
        self.assertTrue(execs.read_text().startswith(original))
        self.assertEqual(execs.read_text().count(installer.SWAP_HOOK), 1)
        self.assertTrue((self.root / "hypr/custom/scripts/internet-swap-start.sh").stat().st_mode & 0o111)
        self.assertEqual(installer.plan(self.root), [])

    def test_edited_internet_swap_startup_stops_before_writes(self):
        execs = self.root / "hypr/custom/execs.lua"
        execs.parent.mkdir(parents=True)
        execs.write_text('-- Internet Swap autostart edited by user\n')
        with self.assertRaises(installer.CompatibilityError):
            installer.install(self.root, self.backups)
        self.assertFalse(self.backups.exists())

    def test_internet_swap_window_rule_preserves_existing_rules(self):
        rules = self.root / "hypr/custom/rules.lua"
        rules.parent.mkdir(parents=True)
        original = '-- existing personal rules\n'
        rules.write_text(original)
        installer.install(self.root, self.backups)
        self.assertEqual(rules.read_text(), original + installer.SWAP_RULE)
        self.assertEqual(installer.plan(self.root), [])
        rules.write_text(original + '-- Internet Swap window edited\n')
        with self.assertRaises(installer.CompatibilityError):
            installer.plan(self.root)

    def test_partial_spotify_hook_stops_before_any_writes(self):
        keybinds = self.root / "hypr/custom/keybinds.lua"
        keybinds.parent.mkdir(parents=True)
        keybinds.write_text('local spotifyShortcuts = "personal-change"\n')
        with self.assertRaises(installer.CompatibilityError):
            installer.install(self.root, self.backups)
        self.assertFalse(self.backups.exists())
        self.assertEqual(self.content.read_text(), self.edit["before"])


if __name__ == "__main__":
    unittest.main()
