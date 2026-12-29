"""Run a private cheatsheet and two bar widgets with a fake compositor."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

import config


def check(root):
    shell = config.stage(root / "config") / "quickshell/ii"
    dirs = shell / "modules/common/Directories.qml"
    dirs.write_text(dirs.read_text().split("// Cleanup on init")[0] + "}\n")
    service = shell / "services/HyprlandKeybinds.qml"
    service.write_text(service.read_text().replace("    Connections {",
        "    function reloadTest() { getKeybinds.running = true }\n    Connections {", 1))
    view = shell / "modules/ii/cheatsheet/CheatsheetKeybinds.qml"
    view.write_text(view.read_text().replace("    id: root", "    id: root\n    property alias rows: testRows")
                    .replace("            Repeater {", "            Repeater {\n                id: testRows"))
    rows = [("K", "[Tools+]: Example"), ("1", "Workspace: switch 1"),
            ("2", "Workspace: switch 2"), ("U", "Extra")]
    (root / "binds").write_text(json.dumps([dict(key=k, description=d, modmask=64) for k, d in rows]))
    ctl = root / "hyprctl"
    ctl.write_text('#!/bin/sh\nif [ "$1" = binds ]; then echo ok >>"$HOME/calls"; cat "$HOME/binds"; else echo "[]"; fi\n')
    ctl.chmod(0o700)
    shutil.copyfile(Path(__file__).with_name("fixtures") / "shortcut-ui.qml", shell / "shell.qml")
    env = dict(HOME=str(root), PATH=str(root) + ":/usr/bin", LANG="C.UTF-8", XDG_RUNTIME_DIR=str(root),
               XDG_CONFIG_HOME=str(root), DBUS_SESSION_BUS_ADDRESS="unix:path=" + str(root / "unused"),
               HYPRLAND_INSTANCE_SIGNATURE="stub", QT_QPA_PLATFORM="offscreen")
    if os.environ.get("WAYLAND_DISPLAY"):
        env["WAYLAND_DISPLAY"] = os.path.join(os.environ["XDG_RUNTIME_DIR"], os.environ["WAYLAND_DISPLAY"])
        env["QT_QPA_PLATFORM"] = "wayland"
    result = subprocess.run(["qs", "-p", shell], env=env, text=True, capture_output=True, timeout=10)
    logs = result.stdout + result.stderr
    if result.returncode or "UI_OK" not in logs or "Error:" in logs or "Binding loop" in logs:
        raise RuntimeError(logs[-1800:])
    assert (root / "calls").read_text().splitlines() == ["ok", "ok"]
    print("PASS category labels, repeat filtering, unchanged reload and two media views")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        check(Path(directory))
