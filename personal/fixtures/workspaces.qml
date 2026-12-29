import QtQuick
import Quickshell
import qs
import qs.services

ShellRoot {
    id: root
    property int changes: 0
    readonly property string mode: Quickshell.env("MODE")
    readonly property var expected: ({
        lock: ["one ■", "two ■"],
        frame: ["one ■", "two ■"],
        overlap: ["one ■", "two ■"],
        empty: ["one ■", "two ■"],
        split: ["one ■", "two ■"],
        titles: ["one ■", "two ■", "three ■"],
        "title-error": ["one ■", "fallback"]
    })[mode] ?? ["fallback"]

    Component.onCompleted: {
        if (mode === "split") {
            HyprlandData.updateAll();
            HyprlandData.updateAll();
        }
    }

    Connections {
        target: HyprlandData
        function onReadingChanged() {
            // A structural update arriving mid-title must still run a full batch.
            if (root.mode === "titles" && HyprlandData.reading && HyprlandData.titleBatch)
                HyprlandData.handleEvent("movewindow");
        }
        function onWindowListChanged() {
            const title = HyprlandData.windowList[0].title;
            if (title !== root.expected[root.changes++]) throw Error("Unexpected or partial reply");
            Qt.callLater(root.checkSnapshot);
        }
    }

    function checkSnapshot() {
        const title = expected[changes - 1];
        const stamp = mode === "titles" && changes === 2 ? "one ■" : title;
        if (HyprlandData.monitorsById[4] !== HyprlandData.monitors[0] ||
                HyprlandData.monitorsById[0] !== undefined || HyprlandData.monitorsById[4].stamp !== stamp || HyprlandData.layers.stamp !== stamp ||
                HyprlandData.workspaceById[3].lastwindowtitle !== title ||
                HyprlandData.activeWorkspace.lastwindowtitle !== title ||
                HyprlandData.windowByAddress["0"].title !== title)
            throw Error("Inconsistent snapshot");
        if ((mode === "empty" || mode === "overlap") && changes === 1) {
            HyprlandData.updateAll();
            if (mode === "overlap") HyprlandData.requestRefresh(true);
        }
        if (mode === "lock" && changes === 1) {
            HyprlandData.handleEvent("windowtitle");
            GlobalStates.screenLocked = true;
            for (let i = 0; i < 200; ++i) HyprlandData.handleEvent("windowtitlev2");
            unlock.start();
        }
        if (mode === "frame" && changes === 1) {
            HyprlandData.handleEvent("movewindow");
            HyprlandData.requestRefresh(true);
        }
        if (mode.startsWith("title") && changes === 1) {
            for (let i = 0; i < 20; ++i) {
                HyprlandData.handleEvent("windowtitle");
                HyprlandData.handleEvent("windowtitlev2");
            }
        }
        if (changes === expected.length) settle.restart();
    }

    Timer {
        id: unlock
        interval: 300
        onTriggered: {
            if (root.changes !== 1 || HyprlandData.reading) throw Error("Title request while locked");
            GlobalStates.screenLocked = false;
        }
    }
    Timer {
        id: settle
        interval: 300
        onTriggered: {
            if (HyprlandData.reading || root.changes !== root.expected.length) throw Error("Unexpected refresh count");
            const last = HyprlandData.lastWorkspaceByMonitor;
            if (last[4] !== 12 || last[2] !== 9) throw Error("Wrong monitor limit");
            const before = HyprlandData.windowList;
            const malformed = ["[]", "[]", "{}", "[]", "{}"].join("\n\n\n");
            if (HyprlandData.acceptBatch(malformed) || before !== HyprlandData.windowList)
                throw Error("Invalid batch changed clients");
            console.log("WORKSPACES_OK");
            Qt.quit();
        }
    }
    Timer { running: true; interval: 3500; onTriggered: Qt.quit() }
}
