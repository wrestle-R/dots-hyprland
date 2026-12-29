"""Exercise polling and fullscreen bindings without a compositor or a real lock."""
from pathlib import Path
import os
import subprocess
import tempfile

source = Path(__file__).resolve().parents[1] / "dots/.config/quickshell/ii"
with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    shell = root / "ii"
    common = shell / "modules/common"
    common.mkdir(parents=True)
    (shell / "services").mkdir()
    (shell / "GlobalStates.qml").write_text("""pragma Singleton
import QtQuick
QtObject { property bool screenLocked: false; property bool sidebarRightOpen: false }
""")
    (common / "Config.qml").write_text("""pragma Singleton
import QtQuick
QtObject {
    property var options: ({resources:{updateInterval:100},time:{secondPrecision:false},
                            background:{widgets:{clock:{styleLocked:"digital"}}}})
}
""")
    for name in ("DateTime", "ResourceUsage", "HyprlandData"):
        data = (source / f"services/{name}.qml").read_text()
        data = data.replace("id: root", "id: root\n    property int calls: 0", 1)
        data = data.replace("function sample() {", "function sample() { root.calls++;")
        data = data.replace("function updateAll() {", "function updateAll() { root.calls++; return;")
        data = data.replace("interval: 15000", "interval: 100")
        data = data.replace("fileUptime.reload()", "{ root.calls++; fileUptime.reload() }")
        data = data.replace("interval: 60000", "interval: 100").replace("Math.max(1000, (60 - uptimeSeconds % 60) * 1000)", "100")
        (shell / f"services/{name}.qml").write_text(data)
    corners = (source / "modules/ii/screenCorners/ScreenCorners.qml").read_text()
    corners = corners[corners.index("    readonly property var fullscreenMonitors"):corners.index("    Variants {")]
    popup = (source / "modules/ii/bar/ClockWidgetPopup.qml").read_text()
    popup = popup[popup.index("    property bool counted"):popup.index("    property string formattedDate")]
    (shell / "shell.qml").write_text("""import QtQuick
import Quickshell
import qs
import qs.services
ShellRoot {
    id: test
    component Popup: QtObject {
        property bool active: false
""" + popup + """
    }
    Popup { id: a }
    Popup { id: b }
    property var spaces: []
""" + corners.replace("Hyprland.workspaces.values", "test.spaces") + """
    function check(ok, why) { if (!ok) throw Error(why) }
    property int n: 0
    property int cpu: 0
    property int ipc: 0
    property int up: 0
    Component.onCompleted: {
        check(!DateTime.showUptime && ResourceUsage.calls === 0 && HyprlandData.calls >= 0, "startup")
        for (let mask = 0; mask < 256; mask++) {
            const list = []
            for (let i=0; i<4; i++) list.push({monitor:{name:"m"+(i%2)}, active:!!(mask & (1<<i)),
                toplevels:{values:[{wayland:null},{wayland:{fullscreen:!!(mask & (16<<i))}}]}})
            test.spaces = list
            for (const name of ["m0","m1"]) check(!!fullscreenMonitors[name] === list.some(
                w => w.monitor.name === name && w.active && w.toplevels.values.some(t => t.wayland?.fullscreen)), "fullscreen")
        }
    }
    Timer {
        interval: 380; running: true; repeat: true
        onTriggered: {
            if (++test.n === 1) {
                test.check(ResourceUsage.calls > 1 && HyprlandData.calls > 1 && DateTime.calls === 0, "idle")
                HyprlandData.finish(true)
                a.active = true; b.active = true; a.active = false
                test.check(DateTime.showUptime && DateTime.uptimePopups === 1, "two clocks")
            } else if (test.n === 2) {
                test.check(DateTime.calls > 1, "uptime refresh")
                GlobalStates.screenLocked = true
                test.cpu = ResourceUsage.calls; test.ipc = HyprlandData.calls; test.up = DateTime.calls
            } else if (test.n === 3) {
                test.check(test.cpu === ResourceUsage.calls && test.ipc === HyprlandData.calls &&
                    test.up === DateTime.calls && !ResourceUsage.previousCpuStats, "locked")
                b.active = false; GlobalStates.screenLocked = false
                test.check(ResourceUsage.calls === test.cpu+1 && HyprlandData.calls === test.ipc+1, "resume")
                GlobalStates.sidebarRightOpen = true
                test.check(DateTime.calls === test.up+1, "sidebar")
                GlobalStates.sidebarRightOpen = false
            } else {
                test.check(DateTime.calls === test.up+1 && ResourceUsage.calls > test.cpu+1, "closed")
                console.log("IDLE_OK"); Qt.quit()
            }
        }
    }
}
""")
    env = dict(HOME=tmp, XDG_RUNTIME_DIR=tmp, PATH=os.environ["PATH"], QT_QPA_PLATFORM="offscreen",
               LC_ALL="C.UTF-8", DBUS_SESSION_BUS_ADDRESS="unix:path=" + tmp + "/unused")
    run = subprocess.run(["qs", "-p", shell], env=env, capture_output=True, text=True, timeout=8)
    logs = run.stdout + run.stderr
    assert run.returncode == 0 and "IDLE_OK" in logs and "Error:" not in logs, logs[-1500:]
    print("PASS lock/resume, idle clocks, two popups, sidebar and 512 fullscreen comparisons")
