"""Exercise QuickShell brightness with fake devices in an isolated config."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

import config


DEVICE = r'''#!/bin/sh
echo "${0##*/} $*" >> "$HOME/calls"
case "$1 $3" in
    "detect "*)
        if [ "$MODE" = ddc ]; then
            printf 'Display 1\n  I2C bus: /dev/i2c-7\n  DRM connector: card0-%s\n\n' "$2"
        fi ;;
    "-b getvcp") echo 'VCP 10 C 134 200' ;;
    "--class s") if [ "$MODE" = slow ]; then sleep 0.14; fi ;;
    "--class -m")
        if [ "$MODE" = invalid ]; then echo 'panel,backlight,7,0%,0'
        else echo 'panel,backlight,64320,67%,96000'; fi ;;
esac
'''


def replay(home, shell, mode):
    env = dict(os.environ, HOME=str(home), MODE=mode, MARK=str(home / "mark"),
               DBUS_SESSION_BUS_ADDRESS=f"unix:path={home}/unused", HYPRLAND_INSTANCE_SIGNATURE="test")
    if env.get("WAYLAND_DISPLAY"):
        env["WAYLAND_DISPLAY"] = os.path.join(env["XDG_RUNTIME_DIR"], env["WAYLAND_DISPLAY"])
    for name in ("config", "state", "cache", "data"):
        (home / name).mkdir()
        env[f"XDG_{name.upper()}_HOME"] = str(home / name)
    env["XDG_RUNTIME_DIR"] = str(home)
    for name in ("brightnessctl", "ddcutil", "mark"):
        device = home / name
        device.write_text(DEVICE)
        device.chmod(0o755)
    shutil.copy(Path(__file__).with_name("fixtures") / "brightness.qml", shell / "shell.qml")
    dirs = shell / "modules/common/Directories.qml"
    dirs.write_text(dirs.read_text().split("// Cleanup on init")[0] + "}\n")
    service = shell / "services/Brightness.qml"
    source = service.read_text().split("// Anti-flashbang")[0] + "}\n"
    source = source.replace("Quickshell.screens.map", "Quickshell.screens.slice(0, 1).map")
    source = source.replace('"detect", "--brief"', '"detect", root.monitors[0].screen.name')
    for name in ("brightnessctl", "ddcutil"):
        source = source.replace(name, str(home / name))
    service.write_text(source)
    result = subprocess.run(["qs", "-p", str(shell)], env=env, capture_output=True, text=True, timeout=10)
    logs = result.stdout + result.stderr
    calls = [line.strip() for line in (home / "calls").read_text().splitlines()]
    assert result.returncode == 0 and "BRIGHTNESS_OK" in logs and "Error:" not in logs, logs[-1500:]


    if mode == "invalid":
        assert len(calls) == 2, calls
    else:
        assert calls[0].startswith("ddcutil detect "), calls
        read = "ddcutil -b 7 getvcp 10 --brief" if mode == "ddc" else "brightnessctl --class backlight -m info"
        assert calls[1:3] == [read, "mark"], calls
        if mode == "ddc":
            assert calls[3:] == ["ddcutil -b 7 setvcp 10 " + x for x in ("144", "2", "1")], calls
        else:
            writes = [call.split()[4] for call in calls[3:]]
            assert writes[-3:] == ["72%", "1%", "1"], calls
            steps = [int(x.rstrip("%")) for x in writes[:-2]]
            assert steps == sorted(set(steps)) and min(steps) >= 68 and max(steps) <= 72, calls
    print("PASS", mode)


if __name__ == "__main__":
    for case in ("backlight", "slow", "ddc", "invalid"):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            replay(root, config.stage(root / "stage") / "quickshell/ii", case)
