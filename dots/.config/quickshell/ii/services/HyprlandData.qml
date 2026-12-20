pragma Singleton
pragma ComponentBehavior: Bound

import QtQuick
import Quickshell
import Quickshell.Io
import Quickshell.Wayland
import Quickshell.Hyprland

/**
 * Provides access to some Hyprland data not available in Quickshell.Hyprland.
 */
Singleton {
    id: root
    property var windowList: []
    property var addresses: []
    property var windowByAddress: ({})
    property var workspaces: []
    property var workspaceIds: []
    property var workspaceById: ({})
    property var activeWorkspace: null
    property var monitors: []
    property var layers: ({})

    // Older IPC versions occasionally miss a workspace event. Reconcile when quiet.
    Timer {
        interval: 10000
        running: true
        repeat: true
        onTriggered: root.updateAll()
    }

    Timer {
        id: refreshFrame
        interval: 16
        onTriggered: root.updateAll()
    }

    // Convenient stuff

    function toplevelsForWorkspace(workspace) {
        return ToplevelManager.toplevels.values.filter(toplevel => {
            const address = `0x${toplevel.HyprlandToplevel?.address}`;
            var win = HyprlandData.windowByAddress[address];
            return win?.workspace?.id === workspace;
        })
    }

    function hyprlandClientsForWorkspace(workspace) {
        return root.windowList.filter(win => win.workspace.id === workspace);
    }

    function clientForToplevel(toplevel) {
        if (!toplevel || !toplevel.HyprlandToplevel) {
            return null;
        }
        const address = `0x${toplevel?.HyprlandToplevel?.address}`;
        return root.windowByAddress[address];
    }

    // Internals

    function updateWindowList() {
        refresh(getClients);
    }

    function updateLayers() {
        refresh(getLayers);
    }

    function updateMonitors() {
        refresh(getMonitors);
    }

    function updateWorkspaces() {
        refresh(getWorkspaces);
        refresh(getActiveWorkspace);
    }

    function updateAll() {
        updateWindowList();
        updateMonitors();
        updateLayers();
        updateWorkspaces();
    }

    function biggestWindowForWorkspace(workspaceId) {
        const windowsInThisWorkspace = HyprlandData.windowList.filter(w => w.workspace.id == workspaceId);
        return windowsInThisWorkspace.reduce((maxWin, win) => {
            const maxArea = (maxWin?.size?.[0] ?? 0) * (maxWin?.size?.[1] ?? 0);
            const winArea = (win?.size?.[0] ?? 0) * (win?.size?.[1] ?? 0);
            return winArea > maxArea ? win : maxWin;
        }, null);
    }

    Component.onCompleted: {
        updateAll();
    }

    Connections {
        target: Hyprland

        function onRawEvent(event) {
            // console.log("Hyprland raw event:", event.name);
            if (["openlayer", "closelayer", "screencast"].includes(event.name)) return;
            if (!refreshFrame.running) refreshFrame.start()
        }
    }

    // Coalesce events while a request is in flight. Never cache a failed reply.
    property var pending: ({})
    property var snapshots: ({})

    function refresh(proc) {
        if (proc.running) pending[proc.command[1]] = true;
        else proc.running = true;
    }

    function readReply(proc, code, valid) {
        const key = proc.command[1];
        if (pending[key]) {
            pending[key] = false;
            Qt.callLater(() => root.refresh(proc));
        }
        const text = proc.stdout.text;
        if (code !== 0 || !text || text === snapshots[key]) return null;
        let data;
        try { data = JSON.parse(text); } catch (error) { return null; }
        if (!valid(data)) return null;
        snapshots[key] = text;
        return data;
    }

    Process {
        id: getClients
        command: ["hyprctl", "clients", "-j"]
        stdout: StdioCollector {}
        onExited: code => {
            const rows = root.readReply(getClients, code,
                rows => Array.isArray(rows) && rows.every(win => typeof win?.address === "string"));
            if (!rows) return;
            const byAddress = {};
            for (const win of rows) byAddress[win.address] = win;
            root.windowList = rows;
            root.windowByAddress = byAddress;
            root.addresses = rows.map(win => win.address);
        }
    }

    Process {
        id: getMonitors
        command: ["hyprctl", "monitors", "-j"]
        stdout: StdioCollector {}
        onExited: code => {
            const rows = root.readReply(getMonitors, code,
                rows => Array.isArray(rows) && rows.every(m => Number.isInteger(m?.id)));
            if (!rows) return;
            root.monitors = rows;
        }
    }

    Process {
        id: getLayers
        command: ["hyprctl", "layers", "-j"]
        stdout: StdioCollector {}
        onExited: code => {
            const data = root.readReply(getLayers, code,
                data => data !== null && typeof data === "object" && !Array.isArray(data));
            if (!data) return;
            root.layers = data;
        }
    }

    Process {
        id: getWorkspaces
        command: ["hyprctl", "workspaces", "-j"]
        stdout: StdioCollector {}
        onExited: code => {
            const rows = root.readReply(getWorkspaces, code,
                rows => Array.isArray(rows) && rows.every(ws => Number.isInteger(ws?.id)));
            if (!rows) return;
            // Exclude special workspaces and temporary lock-screen IDs.
            const visible = rows.filter(ws => ws.id >= 1 && ws.id <= 100);
            const byId = {};
            for (const ws of visible) byId[ws.id] = ws;
            root.workspaces = visible;
            root.workspaceById = byId;
            root.workspaceIds = visible.map(ws => ws.id);
        }
    }

    Process {
        id: getActiveWorkspace
        command: ["hyprctl", "activeworkspace", "-j"]
        stdout: StdioCollector {}
        onExited: code => {
            const ws = root.readReply(getActiveWorkspace, code,
                ws => Number.isInteger(ws?.id));
            if (!ws) return;
            root.activeWorkspace = ws;
        }
    }
}
