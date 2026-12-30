#!/usr/bin/env python3
"""Read local activity totals and passive network counters for the sidebar."""

from datetime import datetime, timedelta, timezone
import json
import os
import sys
import time


IST = timezone(timedelta(hours=5, minutes=30))


def parse_timestamp(value):
    result = datetime.fromisoformat(value)
    if result.tzinfo is None:
        raise ValueError("Timestamp has no timezone")
    return result.astimezone(IST)


def local_time(value):
    # The collector writes fixed-offset IST. Keep arithmetic in local wall
    # time, converting only records imported with a different offset.
    if len(value) >= 25 and value.endswith("+05:30"):
        stamp = datetime.fromisoformat(value[:-6])
        if stamp.tzinfo is None:
            return stamp
    return parse_timestamp(value).replace(tzinfo=None)


def summarize(database, now=None):
    import sqlite3
    from urllib.parse import quote_from_bytes

    now = (now or datetime.now(IST)).astimezone(IST)
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    start = midnight - timedelta(days=6)
    buckets = [0.0] * 7
    latest = None
    local_start = start.replace(tzinfo=None)
    local_now = now.replace(tzinfo=None)
    first_day = local_start.toordinal()
    day_ends = [local_start + timedelta(days=i) for i in range(1, 7)] + [local_now]
    minute = timedelta(minutes=1)
    # mode=ro never creates a missing database. Do not use immutable=1 on a
    # live collector database: committed WAL pages must remain visible.
    # Path.as_uri imports the HTTP request stack on this interpreter.
    uri = "file:" + quote_from_bytes(os.fsencode(os.path.realpath(database))) + "?mode=ro"
    connection = sqlite3.connect(uri, uri=True, timeout=1)
    try:
        connection.execute("PRAGMA query_only = ON")
        connection.execute("BEGIN")
        internet = today_internet(connection, midnight, now)
        columns = {row[1] for row in connection.execute("PRAGMA table_info(activity_samples)")}
        if "sampled_at" not in columns:
            raise ValueError("Unsupported activity database")
        intervals = {"ended_at", "last_seen_at"}.issubset(columns)
        end_column = "ended_at" if intervals else "NULL"
        seen_column = "last_seen_at" if intervals else "NULL"
        # Read timestamps only, never app names, window titles or browser URLs.
        # julianday also handles offset-equivalent RFC3339 timestamps correctly.
        end_expression = f"COALESCE({end_column}, {seen_column}, datetime(sampled_at, '+1 minute'))"
        # Use the collector's end-time index to discard older closed sessions.
        # Leave a margin for UTC offsets and keep all open/legacy rows. The
        # exact overlap check below still decides which timestamps count.
        earliest = (start - timedelta(days=2)).date().isoformat()
        query = f"""SELECT sampled_at, {end_column}, {seen_column}
                    FROM activity_samples
                    WHERE ({end_column} IS NULL OR {end_column} >= ?)
                      AND julianday(sampled_at) <= julianday(?)
                      AND julianday({end_expression}) >= julianday(?)"""
        previous_end = sample_end = None
        for sampled, ended, seen in connection.execute(query, (earliest, now.isoformat(), start.isoformat())):
            # A focus change closes one interval and opens the next at the same instant.
            sample_start = (sample_end if sample_end is not None and sampled == previous_end
                            else local_time(sampled))
            sample_end = local_time(ended or seen) if ended or seen else sample_start + minute
            previous_end = ended or seen
            checkpoint = local_time(seen) if seen and ended and seen != ended else (
                sample_end if ended or seen else sample_start)
            if latest is None or checkpoint > latest:
                latest = checkpoint
            # Match the local date directly, even when rows arrive out of order.
            # Only clipped or overnight intervals need the splitting loop.
            index = sample_start.toordinal() - first_day
            if 0 <= index < 7 and sample_start < sample_end <= day_ends[index]:
                buckets[index] += (sample_end - sample_start).total_seconds() / 60
                continue
            cursor = sample_start
            if cursor < local_start:
                cursor = local_start
                index = 0
            stop = local_now if sample_end > local_now else sample_end
            while cursor < stop:
                boundary = day_ends[index]
                end = stop if stop < boundary else boundary
                buckets[index] += (end - cursor).total_seconds() / 60
                cursor = end
                index += 1
    finally:
        connection.close()

    if latest is not None:
        latest = latest.replace(tzinfo=IST)

    # HyprTrack's 7d overview averages days with recorded usage. Match that
    # definition, including today's partial day, instead of inventing a new one.
    rounded = [round(value, 2) for value in buckets]
    active = [value for value in rounded if value > 0]
    return {
        "ok": True,
        "todayInternetBytes": internet,
        "todayMinutes": rounded[-1],
        "averageMinutes": round(sum(active) / len(active), 2) if active else 0,
        "activeDays": len(active),
        "days": [{"date": (start + timedelta(days=i)).date().isoformat(),
                  "label": (start + timedelta(days=i)).strftime("%a"),
                  "minutes": minutes} for i, minutes in enumerate(rounded)],
        "latestAt": latest.isoformat() if latest else None,
        "quiet": latest is None or (now - latest).total_seconds() > 120,
    }


def today_internet(connection, midnight, now):
    tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "network_samples" not in tables:
        return None
    total = connection.execute(
        "SELECT COALESCE(SUM(rx_bytes),0)+COALESCE(SUM(tx_bytes),0) FROM network_samples "
        "WHERE sampled_at>=? AND sampled_at<=?",
        (int(midnight.timestamp()), int(now.timestamp())),
    ).fetchone()[0]
    if "network_daily_summaries" in tables:
        total += connection.execute(
            "SELECT COALESCE(SUM(rx_bytes),0)+COALESCE(SUM(tx_bytes),0) "
            "FROM network_daily_summaries WHERE day=?", (midnight.date().isoformat(),)
        ).fetchone()[0]
    return total


def read_counter(path):
    with open(path, "rb") as stream:
        return int(stream.read())


def network_counters(sys_net="/sys/class/net"):
    """Read one physical interface layer only. No sockets, requests or probes."""
    counters = {}
    for name in os.listdir(sys_net):
        base = os.path.join(sys_net, name)
        if not os.path.exists(base + "/device"):
            continue
        try:
            with open(base + "/operstate", "rb") as stream:
                if stream.read().strip() not in (b"up", b"unknown"):
                    continue
            counters[name] = tuple(read_counter(base + suffix) for suffix in
                                   ("/ifindex", "/statistics/rx_bytes", "/statistics/tx_bytes"))
        except (OSError, ValueError):
            continue
    return counters


def network_rates(previous, current, elapsed):
    rx = tx = 0
    if elapsed <= 0:
        return None, None
    for name, (identity, received, sent) in current.items():
        old = previous.get(name)
        # Reconnects, recreated interfaces and reset counters need a fresh baseline.
        if old is None or identity != old[0] or received < old[1] or sent < old[2]:
            continue
        rx += received - old[1]
        tx += sent - old[2]
    return rx / elapsed, tx / elapsed


def watch_speed():
    last = None
    previous = None
    previous_time = None
    while True:
        try:
            current = network_counters()
            now = time.monotonic()
            rx, tx = network_rates(previous, current, now - previous_time) if previous is not None else (None, None)
            result = {"ready": rx is not None, "rxBytesPerSecond": rx,
                      "txBytesPerSecond": tx, "connected": bool(current)}
            previous, previous_time = current, now
        except OSError:
            previous = previous_time = None
            result = {"ready": False}
        try:
            if result != last:
                print(json.dumps(result, separators=(",", ":")), flush=True)
                last = result
        except BrokenPipeError:
            return 0
        time.sleep(1)


def main():
    # The continuous speed display never opens the activity database.
    if sys.argv[1:] == ["--watch-speed"]:
        return watch_speed()

    import sqlite3

    database = os.path.expanduser("~/.local/bin/hyprtrack/collector/hyprtrack.db")
    if len(sys.argv) > 1:
        import argparse
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("--database", default=database)
        parser.add_argument("--watch-speed", action="store_true", help="Passively sample local byte counters once per second")
        args = parser.parse_args()
        if args.watch_speed:
            return watch_speed()
        database = args.database
    try:
        result = summarize(database)
    except (OSError, sqlite3.Error, ValueError, TypeError, OverflowError):
        # Keep private paths and database contents out of shell notifications/logs.
        print(json.dumps({"ok": False, "message": "Usage unavailable. Check the HyprTrack database."}))
        return 1
    print(json.dumps(result, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
