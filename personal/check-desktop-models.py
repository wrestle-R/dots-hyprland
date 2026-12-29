"""Exercise shared desktop models without a live compositor, apps or user data."""
from pathlib import Path
import os
import subprocess
import tempfile

import config


def stub(root, name, body):
    script = root / name
    script.write_text("#!/bin/bash\n" + body + "\n")
    script.chmod(0o700)


def check(root):
    staged = config.stage(root / "cfg") / "quickshell/ii"
    shell = root / "ii"
    services = shell / "services"
    services.mkdir(parents=True)
    for name in ("SystemInfo", "TaskbarApps", "HyprlandXkb", "TrayService", "SessionWarnings"):
        p = services / (name + ".qml")
        code = (staged / "services" / p.name).read_text().replace("import qs.modules.common.functions", "").replace("import qs.modules.common", "")
        code = code.replace("Config.options.dock.pinnedApps", "root.pinned")
        code = code.replace("Config.options.dock.ignoredAppRegexes", '["^ignore$"]')
        code = code.replace("ToplevelManager.toplevels.values", "root.windows")
        code = code.replace("Config.options.tray.pinnedItems", "root.pinned")
        code = code.replace("Config.options.tray.filterPassive", "true")
        code = code.replace("Config.options.tray.invertPinnedItems", "false")
        code = code.replace("SystemTray.items.values", "root.windows")
        code = code.replace("Status.Passive", "1")
        if name in ("SystemInfo", "TaskbarApps", "TrayService"):
            code = code.replace("    id: root", """    id: root
    property list<string> pinned: ["alpha"]
    property var windows: []
    property int constructed: 0""", 1)
        code = code.replace("        id: wrapper", "        id: wrapper\n        Component.onCompleted: root.constructed++")
        p.write_text(code)
    # Keep the real Variants and Process, replacing only the outputs with inert objects.
    bg = (staged / "modules/ii/background/Background.qml").read_text()
    size = bg[bg.index("Variants {"):bg.index("    PanelWindow {")]
    size = size.replace("model: Quickshell.screens", "model: [1, 2]")
    size = size.replace("Config.options.background.wallpaperPath", "root.wall")
    size = size.replace("Config.options.background.thumbnailPath", '"thumbnail"')
    (shell / "TestBackground.qml").write_text("""import QtQuick
import Quickshell
import Quickshell.Io
""" + size + """
    property string wall: "first"
    QtObject { required property var modelData }
}
""")
    stub(root, "magick", '''echo "${!#}" >> "$HOME/probes"
case "${!#}" in
    first*) sleep .2; echo "900 400";;
    second*) echo "700 1200";;
    *) echo "0 0";;
esac''')
    stub(root, "hyprctl", """echo '{"keyboards":[{"main":true,"layout":"us,fr","active_keymap":"English (US)"}]}'""")
    stub(root, "pidof", "exit 1")
    (root / "Downloads").mkdir()
    (root / "Downloads/test file.part").touch()
    (shell / "shell.qml").write_text((Path(__file__).parent / "fixtures/desktop-models.qml").read_text())
    env = dict(HOME=str(root), PATH=str(root) + ":/usr/bin", LANG="C.UTF-8", USER="layout-test",
               XDG_RUNTIME_DIR=str(root), QT_QPA_PLATFORM="offscreen", HYPRLAND_INSTANCE_SIGNATURE="test",
               DBUS_SESSION_BUS_ADDRESS="unix:path=" + str(root / "unused"))
    result = subprocess.run(["qs", "-p", shell], text=True, capture_output=True, env=env, timeout=10)
    logs = result.stdout + result.stderr
    if result.returncode or "DESKTOP_OK" not in logs or any(token in logs for token in ("Error:", "ERROR", "Binding loop", "Unable to assign")):
        raise RuntimeError(logs[-2200:])
    assert (root / "probes").read_text().splitlines() == ["first[0]", "second[0]", "bad[0]"]
    print(next(line for line in logs.splitlines() if "DESKTOP_OK" in line))


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        check(Path(directory))
