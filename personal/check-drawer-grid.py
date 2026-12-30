"""Exercise real app tiles without opening a panel or launching applications."""
import os
from pathlib import Path
import subprocess
import tempfile

import config


with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    shell = config.stage(root / "cfg") / "quickshell/ii"
    dirs = shell / "modules/common/Directories.qml"
    dirs.write_text(dirs.read_text().split("// Cleanup on init")[0] + "}\n")
    drawer = shell / "modules/ii/overview/AppDrawer.qml"
    code = drawer.read_text()
    code = code.replace("id: drawer", """id: drawer
    property int tips: 0
    property int tiles: 0
    property var fixture: []""", 1)
    code = code.replace("AppSearch.list.map(app =>", "drawer.fixture.map(app =>", 1)
    code = code.replace("id: tile", """id: tile
            Component.onCompleted: drawer.tiles++
            property bool simulateHover: false
            property var hint: tipLoader""", 1)
    code = code.replace("tile.hovered && appLabel.truncated", "tile.simulateHover && appLabel.truncated")
    code = code.replace("Loader {\n                        active: tile.visible", "Loader {\n                        id: tipLoader\n                        active: tile.visible")
    code = code.replace("StyledToolTip {", "StyledToolTip { Component.onCompleted: drawer.tips++\n")
    drawer.write_text(code)
    (shell / "shell.qml").write_text("""//@ pragma UseQApplication
import QtQuick
import Quickshell
import qs.modules.ii.overview
import qs.modules.common
ShellRoot {
    id: test
    Item {
        width: 730; height: 500
        AppDrawer { id: drawer; width: 730; height: 390; expanded:true }
    }
    function check(ok, label) { if (!ok) throw Error(label) }
    function checkVisibleTiles(expectedEdge) {
        const grid = drawer.activeGrid
        const top = grid.contentY - grid.originY
        const first = Math.floor(top / grid.cellHeight) * drawer.columns
        const end = Math.ceil((top + grid.height) / grid.cellHeight) * drawer.columns
        check(grid.height > 0 && first <= expectedEdge && expectedEdge < end, "wrong viewport")
        for (let i = Math.max(0, first); i < Math.min(grid.count, end); ++i) {
            const tile = grid.itemAtIndex(i)
            check(tile && !tile.pooled && tile.modelData.id === String(i), "missing or stale tile " + i)
        }
    }
    Component.onCompleted: {
        Config.blockWrites = true
        drawer.fixture = Array.from({length:200}, (_,i) => ({
            name:i===0 ? "App" : "Deliberately long application name " + String(i).padStart(3, "0"),
            id:String(i), icon:""
        }))
    }
    Timer {
        interval:500; running:true
        onTriggered: {
            const grid=drawer.activeGrid
            drawer.ensurePolished()
            grid.forceLayout()
            console.log("INITIAL", drawer.tiles, drawer.tips)
            test.check(drawer.tiles >= 8 && drawer.tips === 0, "eager tooltips")
            const first=grid.itemAtIndex(0), second=grid.itemAtIndex(1)
            grid.currentIndex = 2
            drawer.expanded = false
            test.check(drawer.activeGrid !== grid && !grid.visible, "catalog still visible")
            drawer.expanded = true
            drawer.ensurePolished()
            grid.forceLayout()
            test.check(grid.currentIndex === 0 && grid.itemAtIndex(0) === first, "reopen reset or reuse")
            test.checkVisibleTiles(0)
            first.simulateHover=true
            test.check(!first.hint.item, "hint for short label")
            first.simulateHover=false
            second.simulateHover=true
            test.check(second.hint.item && second.hint.item.text === second.modelData.name, "missing tooltip")
            test.check(second.hint.item.parent.truncated, "wrong tooltip anchor")
            second.pooled=true
            test.check(!second.hint.item, "pooled tooltip")
            second.simulateHover=false
            second.pooled=false
            const changes=drawer.tips
            const selected=grid.currentIndex
            grid.positionViewAtEnd()
            grid.forceLayout()
            test.checkVisibleTiles(grid.count - 1)
            grid.positionViewAtBeginning()
            grid.forceLayout()
            test.checkVisibleTiles(0)
            test.check(grid.currentIndex===selected, "scroll changed selection")
            test.check(changes===drawer.tips, "created while scrolling")
            drawer.expanded = false
            drawer.fixture = drawer.fixture.slice(1)
            grid.forceLayout()
            test.check(grid.count === 0, "stale hidden catalog")
            drawer.expanded = true
            drawer.ensurePolished()
            grid.forceLayout()
            test.check(grid.count === 199 && grid.itemAtIndex(0).modelData.id === "1", "stale first app")
            console.log("DRAWER_GRID_OK",drawer.tiles,drawer.tips)
            Qt.quit()
        }
    }
    Timer { running:true; interval:3200; onTriggered:Qt.quit() }
}
""")
    env = dict(HOME=tmp, PATH=os.environ["PATH"], XDG_RUNTIME_DIR=tmp,
               DBUS_SESSION_BUS_ADDRESS=f"unix:path={tmp}/unused", LANG="C.UTF-8",
               WAYLAND_DISPLAY=os.path.join(os.environ["XDG_RUNTIME_DIR"], os.environ["WAYLAND_DISPLAY"]))
    proc = subprocess.run(["qs", "-p", shell], env=env, capture_output=True, text=True, timeout=10)
    logs = proc.stdout + proc.stderr
    assert proc.returncode == 0 and "DRAWER_GRID_OK" in logs and not any(
        e in logs for e in ["Error:", "Binding loop", "ERROR", "Unable to assign"]), logs[-2000:]
    print(*[s for s in logs.splitlines() if "INITIAL" in s or "DRAWER_GRID_OK" in s], sep="\n")
