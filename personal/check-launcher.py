"""Run the staged launcher against synthetic desktop files and usage data."""
import json
import os
from pathlib import Path
import subprocess
import tempfile

import config


def check(home, family, shell, write_mode):
    for name in ("config", "state", "cache", "data"):
        (home / name).mkdir(parents=True)
    settings = home / "config/illogical-impulse"
    settings.mkdir()
    (settings / "config.json").write_text(json.dumps({"panelFamily": family}))
    apps = home / "data/applications"
    apps.mkdir()
    for i in range(80):
        (apps / f"fixture-{i}.desktop").write_text(
            f"[Desktop Entry]\nType=Application\nName=Fixture {i:02}\nExec=/usr/bin/true\n"
            "Icon=utilities-terminal\nActions=New;\n\n[Desktop Action New]\nName=New\nExec=/usr/bin/true\n")
    for source, name, icon in (("new.pending", "Hotadded", "fixture-red"),
                               ("new.icon", "Hotadded", "fixture-sky"),
                               ("new.renamed", "Éditeur-İstanbul", "fixture-sky")):
        (apps / source).write_text(
            f"[Desktop Entry]\nType=Application\nName={name}\nExec=/usr/bin/true\nIcon={icon}\n")
    original = (apps / "new.pending").stat()
    env = {**os.environ, "TEST_WRITE": write_mode, "HOME": str(home), "XDG_CONFIG_HOME": str(home / "config"),
           "XDG_STATE_HOME": str(home / "state"), "XDG_CACHE_HOME": str(home / "cache"),
           "XDG_DATA_HOME": str(home / "data"), "TEST_PANEL": family}
    if env.get("WAYLAND_DISPLAY") and not os.path.isabs(env["WAYLAND_DISPLAY"]):
        env["WAYLAND_DISPLAY"] = str(Path(env["XDG_RUNTIME_DIR"]) / env["WAYLAND_DISPLAY"])
    runtime = home / "runtime"
    runtime.mkdir(mode=0o700)
    env["XDG_RUNTIME_DIR"] = str(runtime)
    env["XDG_DATA_DIRS"] = "/usr/share"
    env["DBUS_SESSION_BUS_ADDRESS"] = f"unix:path={home}/unused"
    home.chmod(0o700)
    with tempfile.TemporaryFile(mode="w+") as log:
        result = subprocess.run(["qs", "--no-color", "-p", str(shell)],
                                env=env, stdout=log, stderr=subprocess.STDOUT, timeout=25)
        log.seek(0)
        logs = log.read()
    # Waffle loads audio services in a private runtime with no PipeWire socket.
    logs = logs.replace(" ERROR quickshell.service.pipewire.loop: Failed to connect pipewire context. Errno: 112", "")
    errors = [line for line in logs.splitlines() if "Error:" in line or "ERROR" in line or "Binding loop" in line]
    if result.returncode or errors or "LAUNCHER_OK" not in logs:
        raise RuntimeError(errors[-8:] or logs[-1200:])
    final = apps / "new.pending"
    if not os.path.samestat(original, final.stat()) or final.read_bytes() != (apps / "new.renamed").read_bytes():
        raise RuntimeError(f"{family} {write_mode} did not update the original desktop file in place")
    print(f"PASS {family} launcher, {write_mode} writes, app actions, drawer order and usage labels", flush=True)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        shell = config.stage(root / "stage") / "quickshell/ii"
        (shell / "shell.qml").write_bytes((Path(__file__).with_name("fixtures") / "launcher.qml").read_bytes())
        directories = shell / "modules/common/Directories.qml"
        directories.write_text(directories.read_text().split("// Cleanup on init")[0] + "}\n")
        summary = shell / "modules/ii/sidebarLeft/HyprTrackSummary.qml"
        summary.write_text(summary.read_text().replace("text: root.days[index]", 'objectName: "day" + index\n                    text: root.days[index]'))
        # Simulate a theme change without touching the desktop's theme.
        apps = shell / "services/AppSearch.qml"
        apps.write_text(apps.read_text().replace("    function iconExists(iconName) {", """    property string fixtureIcon: "fixture-red"
    function iconExists(iconName) {
        if (iconName?.startsWith("fixture-")) return iconName === root.fixtureIcon;""", 1))
        widget = shell / "modules/ii/overview/SearchWidget.qml"
        widget.write_text(widget.read_text().replace("    id: root", """    id: root
    readonly property var testList: appResults
    readonly property var testDrawer: apps.item""", 1))
        results = shell / "modules/waffle/startMenu/searchPage/SearchResults.qml"
        results.write_text(results.read_text().replace("    id: root", """    id: root
    readonly property alias testList: resultList""", 1))
        for write_mode in ("content", "metadata"):
            for family in ("ii", "waffle"):
                check(root / write_mode / family, family, shell, write_mode)
