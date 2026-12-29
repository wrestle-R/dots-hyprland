"""Replay simulated NetworkManager events in a disposable QuickShell instance."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

import config


def main():
    with tempfile.TemporaryDirectory(prefix="desktop-network-") as folder:
        folder = Path(folder)
        shell = folder / "ii"
        # Only import the service and its network types. No real desktop startup.
        services = shell / "services"
        source = config.ROOT / "dots/.config/quickshell/ii/services"
        services.mkdir(parents=True)
        shutil.copytree(source / "network", services / "network")
        exe = folder / "desktop-fake-nmcli"
        exe.write_text(r'''#!/bin/sh
state=$(dirname "$COUNTER")/phase
phase=initial
if test -f "$state"; then phase=$(cat "$state"); fi
case "$*" in
    *'--rescan yes')
        if test "$phase" = initial; then phase=refresh; else phase=empty; fi
        echo "$phase" > "$state";;
esac
echo "$phase $*" >> "$COUNTER"
case "$*" in
    'dev wifi connect Replacement') sleep .12; echo 'Secrets were required' >&2; exit 4;;
    'connection modify Replacement wifi-sec.psk fixture') exit 0;;
    monitor)
        sleep 0.25
        for n in 1 2 3 4 5 6; do echo event; sleep 0.015; done ;;
    *'TYPE,STATE'*) printf 'ethernet:disconnected\nwifi:connected\n';;
    *'CONNECTIVITY,WIFI'*) echo full:enabled;;
    *'NAME c show --active') printf 'Connected\nSecondary\n';;
    *'ACTIVE,SIGNAL'*)
        case "$phase" in
            initial) printf 'no:95:2412:Connected:aa:WPA2\nyes:62:2412:Connected:bb:WPA2\nno:33:2412:Guest\\:wifi:cc:WPA2\nno:56:2412:Guest\\:wifi:dd:WPA2\n';;
            refresh) printf 'yes:78:2412:Connected:bb:WPA2\nno:58:2412:Replacement:ee:WPA2\n';;
            empty) exit 0;;
        esac;;
    *) exit 1;;
esac
''')
        exe.chmod(0o700)
        calls = folder / "calls"
        service = (source / "Network.qml").read_text().replace("nmcli", exe.name)
        (services / "Network.qml").write_text(service)
        shutil.copy(Path(__file__).with_name("fixtures") / "network.qml", shell / "shell.qml")
        result = subprocess.run(["qs", "-p", str(shell)], timeout=12, text=True, capture_output=True,
                                env={**os.environ, "COUNTER": str(calls), "PATH": str(folder) + os.pathsep + os.environ["PATH"]})
        logs = result.stdout + result.stderr
        if result.returncode or "EMPTY_OK" not in logs or "Error:" in logs or "ERROR" in logs:
            raise RuntimeError(logs[-1500:])
        commands = calls.read_text().splitlines()
        assert sum("dev wifi connect Replacement" in cmd for cmd in commands) == 3
        assert not any(cmd.endswith("radio wifi") for cmd in commands)
        assert sum("CONNECTIVITY,WIFI" in cmd for cmd in commands) == 2, commands
        print("PASS: grouped scans, signal, password retry, disappearing target and empty results")


if __name__ == "__main__":
    main()
