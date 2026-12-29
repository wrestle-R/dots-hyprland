"""Check actual overlay widgets against synthetic readings, never a live overlay."""
import os
from pathlib import Path
import subprocess
import tempfile

import config


def run(home):
    shell = config.stage(home / "cfg") / "quickshell/ii"
    dirs = shell / "modules/common/Directories.qml"
    dirs.write_text(dirs.read_text().split("// Cleanup on init")[0] + "}\n")
    # Preserve unrelated resource fields used by the rest of the shell.
    usage = shell / "services/ResourceUsage.qml"
    data = usage.read_text()
    usage.write_text(data[:data.index("    Timer {")] + """
    property int frequencyReads: 0
    function requestCpuFrequency() { frequencyReads = 1 }
}
""")
    view = shell / "modules/ii/overlay/resources/Resources.qml"
    view.write_text(view.read_text().replace("    id: root", """    id: root
    property alias tab: tabBar.currentIndex
    property alias sample: probe.history
    property alias label: probe.displayText""", 1).replace("            ResourceSummary {",
        "            ResourceSummary {\n                id: probe", 1).replace("        id: resourceSummary",
        "        id: resourceSummary\n        property alias displayText: number.text").replace(
        "                text: resourceSummary.history.length", "                id: number\n                text: resourceSummary.history.length"))
    (shell / "shell.qml").write_text((Path(__file__).parent / "fixtures/overlay.qml").read_text())
    env = dict(HOME=str(home), LANG="C.UTF-8", XDG_RUNTIME_DIR=str(home), PATH="/usr/bin",
               DBUS_SESSION_BUS_ADDRESS="unix:path=" + str(home / "unused"), HYPRLAND_INSTANCE_SIGNATURE="test",
               WAYLAND_DISPLAY=os.path.join(os.environ["XDG_RUNTIME_DIR"], os.environ["WAYLAND_DISPLAY"]))
    result = subprocess.run(["qs", "-p", shell], env=env, text=True, capture_output=True, timeout=10)
    logs = result.stdout + result.stderr
    errors = [line for line in logs.splitlines() if any(token in line for token in
              ("Error:", "ERROR", "Binding loop", "Unable to assign", "Cannot assign", "Cannot read"))]
    if result.returncode or errors or "OVERLAY_OK" not in logs:
        raise RuntimeError(errors[:12] or logs[-1600:])
    print("PASS resource tab isolation, empty history, pin, click-through, close and teardown")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        run(Path(folder))
