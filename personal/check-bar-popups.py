"""Exercise actual bar popup lifetimes and geometry on a private virtual display."""
import os
from pathlib import Path
import subprocess
import tempfile

import config


def run(home):
    shell = config.stage(home / "cfg") / "quickshell/ii"
    services = shell / "services"
    common = shell / "modules/common"
    bar = shell / "modules/ii/bar"
    dirs = common / "Directories.qml"
    dirs.write_text(dirs.read_text().split("// Cleanup on init")[0] + "}\n")
    # No battery commands, location lookups, player requests or network access.
    for name, props in {
        "Battery": "property bool isCharging: false; property int chargeState: 2; property real energyRate: 5; property real health: 90; property int timeToEmpty: 1234; property int timeToFull: 0",
        "Weather": """property var data: ({city:"City",temp:"25",tempFeelsLike:"26",uv:"3",windDir:"E",
                       wind:"4",precip:"0",humidity:"35",visib:"5",press:"1013",sunrise:"6",sunset:"19",lastRefresh:"today"})""",
        "ResourceUsage": """property int memoryTotal: 8388608; property int memoryFree: 1048576
            property int memoryUsed: memoryTotal-memoryFree; property int swapTotal: 1024
            property int swapUsed: 0; property int swapFree: 1024; property real cpuUsage: 0.25""",
    }.items():
        (services / (name + ".qml")).write_text("pragma Singleton\nimport QtQuick\nQtObject { " + props + " }\n")
    for filename, marker in [("StyledPopupHeaderRow.qml", "Row {"), ("StyledPopupValueRow.qml", "RowLayout {"),
                             ("weather/WeatherCard.qml", "Rectangle {")]:
        p = bar / filename
        p.write_text(p.read_text().replace(marker, marker + """
    Component.onCompleted: console.log("ROW_OPEN")
    Component.onDestruction: console.log("ROW_CLOSE")
""", 1))
    p = bar / "ResourcesPopup.qml"
    p.write_text(p.read_text().replace("function formatKB(kb) {", 'function formatKB(kb) { console.log("FORMAT");'))
    # Use synthetic tray rows and a focus-grab double. KWin supplies the
    # Wayland windows but has no Hyprland focus-grab protocol.
    tray = bar / "SysTray.qml"
    tray.write_text(tray.read_text().replace("    id: root", """    id: root
    property var grab: focusGrab
    property var overflow: overflowPopup""", 1)
                    .replace("HyprlandFocusGrab {", """QtObject {
        property bool active
        property var windows
        signal cleared()""")
                    .replace("required property SystemTrayItem modelData", "required property var modelData"))
    (bar / "SysTrayItem.qml").write_text("""import QtQuick
Item {
    required property var item
    implicitWidth: 20; implicitHeight: 20
    signal menuOpened(var qsWindow)
    signal menuClosed()
    Component.onCompleted: console.log("TRAY_OPEN")
    Component.onDestruction: console.log("TRAY_CLOSE")
}
""")
    (shell / "shell.qml").write_text("""//@ pragma UseQApplication
import QtQuick
import Quickshell
import qs.services
import qs.modules.common
import qs.modules.ii.bar
import qs.modules.ii.bar.weather
ShellRoot {
    id: test
    PanelWindow {
        implicitWidth: 900; implicitHeight: 48
        SysTray { id: tray; pinnedItems: []; unpinnedItems: ["one","two","three"] }
        Item {
            id: target
            property bool containsMouse: false
            x: 400; width: 90; height: 36
            ResourcesPopup { id: resources; hoverTarget: target }
            BatteryPopup { id: battery; hoverTarget: target }
            ClockWidgetPopup { id: clock; hoverTarget: target }
            WeatherPopup { id: weather; hoverTarget: target }
        }
    }
    property var horizontalSizes
    function verify(open) {
        if (!!tray.overflow.item !== open || tray.grab.windows.length !== Number(open))
            throw Error("tray lifetime")
        if (open && (tray.grab.windows[0] !== tray.overflow.item || !tray.grab.active ||
                     tray.overflow.item.implicitWidth < 50)) throw Error("overflow window")
        const sizes = []
        for (const popup of [resources,battery,clock,weather]) {
            if (popup.active !== open || !!popup.item !== open) throw Error("popup lifetime")
            if (!open) continue
            if (!(popup.item.implicitWidth > 80 && popup.item.implicitHeight > 32)) throw Error("empty popup")
            sizes.push([popup.item.implicitWidth,popup.item.implicitHeight])
        }
        if (DateTime.uptimePopups !== Number(open)) throw Error("uptime registration")
        if (open && horizontalSizes && JSON.stringify(sizes) !== horizontalSizes) throw Error("reopen size")
        if (open) horizontalSizes = JSON.stringify(sizes)
        console.log("SIZES", JSON.stringify(sizes))
    }
    Timer {
        running: true; interval: 230; repeat: true
        property int step: 0
        onTriggered: {
            if (++step === 1) {
                test.verify(false)
                console.log("HIDDEN_BEGIN")
                for (let i=0;i<100;++i) ResourceUsage.memoryFree+=1000
                console.log("HIDDEN_END")
                target.containsMouse=true
                tray.trayOverflowOpen=true
            } else if (step === 2 || step === 4) {
                test.verify(true)
                ResourceUsage.memoryFree=2097152
                target.containsMouse=false
                tray.grab.active=false
                tray.grab.cleared()
            } else if (step === 3) {
                test.verify(false)
                Config.options.bar.vertical=true
                target.containsMouse=true
                tray.trayOverflowOpen=true
            } else {
                test.verify(false)
                console.log("POPUPS_OK")
                Qt.quit()
            }
        }
    }
    Timer { running:true; interval:4500; onTriggered: Qt.quit() }
}
""")
    runner = """kwin_wayland --virtual --width 1440 --height 960 --socket test --no-global-shortcuts --no-kactivities &
wm=$!
trap 'kill "$wm" 2>/dev/null; wait "$wm" 2>/dev/null' EXIT
for i in {1..100}; do [[ -S "$HOME/test" ]] && break; sleep .05; done
test -S "$HOME/test" || exit 2
WAYLAND_DISPLAY=test timeout 10s qs -p "$HOME/cfg/quickshell/ii"
"""
    env = dict(HOME=str(home), XDG_RUNTIME_DIR=str(home), PATH=os.environ["PATH"], LANG="C.UTF-8",
               HYPRLAND_INSTANCE_SIGNATURE="fixture", LIBGL_ALWAYS_SOFTWARE="1")
    proc = subprocess.run(["dbus-run-session", "--", "bash", "-c", runner], env=env,
                          capture_output=True, text=True, timeout=18)
    logs = proc.stdout + proc.stderr
    hidden = logs.split("HIDDEN_BEGIN", 1)[-1].split("HIDDEN_END", 1)[0].count("FORMAT")
    initial = logs.split("HIDDEN_BEGIN", 1)[0].count("ROW_OPEN")
    print("Initial rows", initial, "hidden formats", hidden, "opens", logs.count("ROW_OPEN"), "closes", logs.count("ROW_CLOSE"))
    print(*[line for line in logs.splitlines() if any(s in line for s in ("SIZES", "Error:", "Binding loop", "Unable to assign", "@modules/ii/bar"))][:12], sep="\n")
    assert initial == hidden == 0
    assert logs.count("ROW_OPEN") == logs.count("ROW_CLOSE") == 48
    assert logs.count("TRAY_OPEN") == logs.count("TRAY_CLOSE") == 6
    assert proc.returncode == 0 and "POPUPS_OK" in logs and "Error:" not in logs and "Binding loop" not in logs, logs[-1200:]


with tempfile.TemporaryDirectory() as directory:
    run(Path(directory))
