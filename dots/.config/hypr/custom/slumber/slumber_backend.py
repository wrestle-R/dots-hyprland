#!/usr/bin/env python3
"""Bounded, local-only helpers. Never stores passwords or notification text."""
import json
import select
import os
import sys
import time


def lid_paths():
    directory = '/proc/acpi/button/lid'
    paths = [os.path.join(directory, name, 'state') for name in os.listdir(directory)]
    if not paths:
        raise RuntimeError('No readable laptop lid sensor')
    return paths


def lid_closed(paths=None):
    for path in paths or lid_paths():
        with open(path) as sensor:
            if 'closed' in sensor.read().lower():
                return True
    return False


def watch_lid():
    from gi.repository import Gio, GLib
    bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
    result, descriptors = bus.call_with_unix_fd_list_sync(
        'org.freedesktop.login1', '/org/freedesktop/login1',
        'org.freedesktop.login1.Manager', 'Inhibit',
        GLib.Variant('(ssss)', ('handle-lid-switch', 'Slumber',
                               'Use selected Slumber lid action', 'block')),
        GLib.VariantType.new('(h)'), Gio.DBusCallFlags.NONE, 5000, None, None)
    fd = descriptors.get(result.unpack()[0])
    # Keep the exact logind inhibitor across exec, dropping the D-Bus and
    # introspection libraries once the only call we need has completed.
    try:
        os.set_inheritable(fd, True)
        os.execv(sys.executable, [sys.executable, '-IS', os.path.abspath(__file__),
                                  '--monitor-inhibited-lid', str(fd)])
    except OSError:
        monitor_lid(fd)


def lid_events():
    """Use a dedicated ACPI lid switch as a wakeup hint, never a keyboard."""
    import glob
    devices = glob.glob('/sys/devices/platform/PNP0C0D:*/input/input*/event*')
    if len(devices) != 1:
        return None
    device = devices[0]
    try:
        # EV_SYN + EV_SW only, with SW_LID as the sole supported switch.
        for name, expected in [('ev', '21'), ('sw', '1')]:
            with open(os.path.join(device, '..', 'capabilities', name)) as flags:
                if flags.read().strip() != expected:
                    return None
        with open(os.path.join(device, 'dev')) as number:
            major, minor = map(int, number.read().split(':'))
        fd = os.open('/dev/input/' + os.path.basename(device),
                     os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
        if os.fstat(fd).st_rdev == os.makedev(major, minor):
            return fd
        os.close(fd)
    except (OSError, ValueError):
        pass
    return None


def monitor_lid(inhibitor):
    os.set_inheritable(inhibitor, False)
    events = None
    previous = None
    try:
        paths = lid_paths()
        events = lid_events() if len(paths) == 1 else None
        refresh = time.monotonic() + 30
        while True:
            if time.monotonic() >= refresh:
                paths = lid_paths()
                refresh = time.monotonic() + 30
            closed = lid_closed(paths)
            if closed != previous:
                print(json.dumps({'ready': True, 'closed': closed}), flush=True)
                previous = closed
            if events is None:
                time.sleep(0.5)
                continue
            try:
                # Always read the authoritative ACPI state after a signal.
                # A periodic check also catches lost events after resume.
                if select.select([events], [], [], 2)[0] and not os.read(events, 4096):
                    raise OSError("Lid switch disconnected")
            except OSError:
                os.close(events)
                events = None
    finally:
        if events is not None:
            os.close(events)
        os.close(inhibitor)


def run(args):
    import subprocess
    return subprocess.run(args, check=True, capture_output=True, text=True, timeout=5).stdout


def display(action):
    # Never light the built-in panel under a closed lid.
    closed = lid_closed() if action == 'enable' else False
    if not closed:
        run(['hyprctl', 'dispatch', 'hl.dsp.dpms({action="' + action + '"})'])
    else:
        monitors = json.loads(run(['hyprctl', '-j', 'monitors']))
        for monitor in monitors:
            if not monitor['name'].startswith(('eDP', 'LVDS', 'DSI')):
                run(['hyprctl', 'dispatch', 'hl.dsp.dpms({action="enable", monitor=' + json.dumps(monitor['name']) + '})'])


def main():
    if len(sys.argv) == 3 and sys.argv[1] == '--monitor-inhibited-lid':
        return monitor_lid(int(sys.argv[2]))
    if sys.argv[1:] == ['watch-lid']:
        return watch_lid()
    import argparse
    import subprocess
    from pathlib import Path
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['watch-lid', 'enable', 'disable', 'idle-suspend', 'battery-status'])
    args = parser.parse_args()
    if args.action == 'watch-lid':
        watch_lid()
    elif args.action == 'idle-suspend':
        config = Path.home()/'.config/quickshell/ii'
        try:
            run(['qs', '-p', str(config), 'ipc', 'call', 'slumber', 'idleSuspend'])
        except (OSError, subprocess.SubprocessError):
            # Shell/helper unavailable: retain normal suspend policy.
            run(['systemctl', 'suspend'])
    elif args.action == 'battery-status':
        from battery_status import snapshot
        print(json.dumps(snapshot()))
    else:
        display(args.action)

if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        print(json.dumps({'error': str(exc)}), flush=True)
        raise SystemExit(1)
