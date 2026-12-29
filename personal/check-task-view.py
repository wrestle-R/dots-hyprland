"""Replay Waffle's row bindings and ScriptModel with simulated Wayland windows."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


folder = Path(__file__).resolve().parents[1] / "dots/.config/quickshell/ii/modules/waffle/taskView"
content = (folder / "TaskViewContent.qml").read_text()
bindings = content[content.index("    property real maxWindowHeight"):content.index("    MouseArea {")]
bindings = bindings.replace("ToplevelManager.toplevels.values", "root.windows").replace("HyprlandData.", "root.")
with tempfile.TemporaryDirectory() as tmp:
    test = Path(tmp)
    shutil.copy(folder / "window-layout.js", test)
    (test / "shell.qml").write_text("""import QtQuick
import Quickshell
import "window-layout.js" as WindowLayout
Item {
    id: root
    width: 1250
    property var windows: []
    property var activeWorkspace: ({id:1})
    property var clients: ({})
    property int built: 0
    function clientForToplevel(t) { return clients[t.key] }
""" + bindings + """
    Repeater {
        id: rows
        model: ScriptModel { values: root.arrangedToplevels }
        delegate: Item {
            required property var modelData
            Component.onCompleted: root.built++
        }
    }
    function check(ok, why) { if (!ok) throw Error(why) }
    function snapshot(n) {
        const next = {}
        for (let i=0; i<60; ++i)
            next[i] = {workspace:{id:1+i%10}, size:[400,200], title:"update"+n, focusHistoryID:n}
        clients = next
        activeWorkspace = {id:1, lastwindowtitle:"update"+n}
    }
    function layout(expected) {
        check(rows.count === expected.length, "row count "+rows.count)
        for (let i=0; i<expected.length; ++i)
            check(rows.itemAt(i).modelData.map(t => t.key).join(",") === expected[i], "wrong order in row "+i)
    }
    Component.onCompleted: {
        windows = Array.from({length:61}, (_,i) => ({key:i}))
        snapshot(0)
        layout(["0", "10", "20", "30", "40", "50"])
        const before = built
        for (let n=1; n<=100; ++n) snapshot(n)
        layout(["0", "10", "20", "30", "40", "50"])
        console.log("TITLE_REBUILDS", built-before)
        check(built === before, "rebuilt previews on title change")
        check(clientForToplevel(rows.itemAt(0).modelData[0]).title === "update100", "stale title")
        for (let i=1; i<=10; ++i)
            check(windowsByWorkspace[i].every((t,j) => t.key === i-1+j*10) && windowsByWorkspace[i].length === 6, "group")
        width = 1300
        layout(["0,10", "20,30", "40,50"])
        clients = Object.assign({}, clients, {0:{workspace:{id:1}, size:[20,200]}})
        layout(["0,10,20", "30,40", "50"])
        clients = Object.assign({}, clients, {0:{workspace:{id:2}, size:[20,200]}})
        layout(["10,20", "30,40", "50"])
        activeWorkspace = {id:2}
        layout(["0,1,11", "21,31", "41,51"])
        windows = windows.slice(1).reverse()
        layout(["51,41", "31,21", "11,1"])
        windows = windows.map(t => ({key:t.key}))
        check(rows.itemAt(0).modelData[0] === windows.find(t => t.key === 51), "stale replacement")
        activeWorkspace = null
        layout([])
        activeWorkspace = {id:10}
        clients = {}
        layout([])
        console.log("TASK_VIEW_OK")
        Qt.callLater(Qt.quit)
    }
    Timer { running: true; interval: 2000; onTriggered: Qt.quit() }
}
""")
    env = dict(HOME=tmp, LANG="C.UTF-8", XDG_RUNTIME_DIR=tmp, PATH=os.environ["PATH"], QT_QPA_PLATFORM="offscreen",
               DBUS_SESSION_BUS_ADDRESS="unix:path=" + tmp + "/unused")
    run = subprocess.run(["qs", "-p", tmp], env=env, capture_output=True, text=True, timeout=8)
    logs = run.stdout + run.stderr
    assert run.returncode == 0 and "TASK_VIEW_OK" in logs and "Error:" not in logs and "Binding loop" not in logs, logs[-1600:]
    print("PASS 100 title/focus changes without row replacement, resize, moves, reorder and close")
