"""Replay workspace, resource and clock changes without launching the desktop."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

import config


def replay(home, shell):
    settings = home / "config/illogical-impulse"
    settings.mkdir(parents=True)
    (settings / "config.json").write_text(json.dumps({
        "bar": {"workspaces": {"shown": 10, "alwaysShowNumbers": True, "showAppIcons": False}},
        "time": {"secondPrecision": True, "format": "hh:mm"},
        "background": {"widgets": {"clock": {"style": "digital", "styleLocked": "digital"}}}
    }))
    env = dict(os.environ, HOME=str(home), XDG_CONFIG_HOME=str(home / "config"),
               DBUS_SESSION_BUS_ADDRESS=f"unix:path={home}/unused", HYPRLAND_INSTANCE_SIGNATURE="test")
    if env.get("WAYLAND_DISPLAY"):
        env["WAYLAND_DISPLAY"] = os.path.join(env["XDG_RUNTIME_DIR"], env["WAYLAND_DISPLAY"])
    for name in ("state", "cache", "data"):
        (home / name).mkdir()
        env[f"XDG_{name.upper()}_HOME"] = str(home / name)
    env["XDG_RUNTIME_DIR"] = str(home)
    shutil.copy(Path(__file__).with_name("fixtures") / "bar.qml", shell / "shell.qml")
    dirs = shell / "modules/common/Directories.qml"
    dirs.write_text(dirs.read_text().split("// Cleanup on init")[0] + "}\n")
    # Feed only synthetic windows and expose the actual repeater and progress arc.
    ipc = shell / "services/HyprlandData.qml"
    ipc.write_text(ipc.read_text().replace("Component.onCompleted: {", "function unusedStartup() {", 1))
    apps = shell / "services/AppSearch.qml"
    apps.write_text(apps.read_text().replace("function guessIcon(str) {",
                    'function guessIcon(str) { console.log("ICON_LOOKUP", str);', 1))
    bar = shell / "modules/ii/bar/Workspaces.qml"
    bar.write_text(bar.read_text().replace("id: root", "id: root\n    readonly property var icons: iconRepeater\n    readonly property var workspaces: wsModel", 1)
                   .replace("delegate: WorkspaceItem {", "id: iconRepeater\n                delegate: WorkspaceItem {", 1))
    gauge = shell / "modules/ii/bar/Resource.qml"
    gauge.write_text(gauge.read_text().replace("id: root", "id: root\n    readonly property var arc: resourceCircProg", 1))
    result = subprocess.run(["qs", "-p", str(shell)], env=env, text=True, capture_output=True, timeout=18)
    logs = result.stdout + result.stderr
    errors = [line for line in logs.splitlines() if "Error:" in line or "ERROR" in line or "Binding loop" in line]
    if result.returncode or errors or "BAR_OK" not in logs:
        raise RuntimeError(errors[-8:] or logs[-1400:])
    if "ICON_LOOKUP kitty" not in logs or "ICON_LOOKUP firefox" not in logs:
        raise RuntimeError("Missing icon lookup for a changed app")
    replay_log = logs.split("TITLES_START")[-1].split("TITLES_END")[0]
    if "TITLES_START" not in logs or "TITLES_END" not in logs or "ICON_LOOKUP" in replay_log:
        raise RuntimeError("Redundant icon lookup during title changes")
    print(next(line for line in logs.splitlines() if "BAR_OK" in line))


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        replay(root, config.stage(root / "stage") / "quickshell/ii")
