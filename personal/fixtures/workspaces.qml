import QtQuick
import Quickshell
import qs.services

ShellRoot {
    id: root
    property int changes: 0
    property bool split: Quickshell.env("MODE") === "split"

    Component.onCompleted: {
        if (split) {
            HyprlandData.updateAll();
            HyprlandData.updateAll();
        }
    }

    Connections {
        target: HyprlandData
        function onWindowListChanged() {
            ++root.changes;
            const title = HyprlandData.windowList[0].title;
            if (!root.split && title !== "fallback") throw Error("Published a partial reply");
            if (root.split && title !== (root.changes === 1 ? "one ■" : "two ■"))
                throw Error("Lost a split reply");
            settle.restart();
        }
    }

    Timer {
        id: settle
        interval: 300
        onTriggered: {
            if (root.changes !== (root.split ? 2 : 1)) throw Error("Unexpected refresh count");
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
