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
    property var largestByWorkspace: ({})
    property var workspaces: []
    property var workspaceIds: []
    property var workspaceById: ({})
    property var activeWorkspace: null
    property var monitors: []
    property var layers: ({})

    // Older IPC versions occasionally miss a workspace event. Reconcile when quiet.
    Timer {
        id: reconcile
        interval: 15000
        running: true
        repeat: true
        onTriggered: root.updateAll()
    }

    Timer {
        id: refreshFrame
        interval: 16
        onTriggered: root.updateAll()
    }

    Timer {
        id: titleRefresh
        interval: 120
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

    function updateAll() {
        titleRefresh.stop();
        if (batch.running) pending = true;
        else batch.running = true;
    }

    function biggestWindowForWorkspace(workspaceId) {
        return root.largestByWorkspace[workspaceId] ?? null;
    }

    Component.onCompleted: {
        updateAll();
    }

    Connections {
        target: Hyprland

        function onRawEvent(event) {
            if (["openlayer", "closelayer", "screencast", "screencastv2", "activelayout", "submap"].includes(event.name)) return;
            if (event.name === "windowtitle" || event.name === "windowtitlev2") {
                if (!titleRefresh.running && !refreshFrame.running) titleRefresh.start();
                return;
            }
            if (!refreshFrame.running) refreshFrame.start()
        }
    }

    // One IPC batch per frame. Parse only changed parts and retain the last
    // valid snapshot if a command fails or the batch is incomplete.
    property bool pending: false
    property var snapshots: ({})

    function readReply(key, text, valid) {
        if (!text || text === snapshots[key]) return null;
        let data;
        try { data = JSON.parse(text); } catch (error) { return null; }
        if (!valid(data)) return null;
        snapshots[key] = text;
        return data;
    }

    function acceptBatch(text) {
        // hyprctl separates the pretty-printed JSON documents with blank lines.
        const parts = text.trim().split(/\n{3,}/);
        if (parts.length !== 5) return;
        const clients = readReply("clients", parts[0],
            rows => Array.isArray(rows) && rows.every(win => typeof win?.address === "string"));
        if (clients) {
            const byAddress = {};
            // All ten bar cells and the active-window label share this pass.
            // Keep the first window on equal areas, as in the original reduce.
            const largest = {};
            const areas = {};
            for (const win of clients) {
                byAddress[win.address] = win;
                const id = win.workspace?.id;
                const area = (win.size?.[0] ?? 0) * (win.size?.[1] ?? 0);
                if (Number.isInteger(id) && area > (areas[id] ?? 0)) {
                    areas[id] = area;
                    largest[id] = win;
                }
            }
            largestByWorkspace = largest;
            windowList = clients;
            windowByAddress = byAddress;
            if (clients.length !== addresses.length || clients.some((win, i) => win.address !== addresses[i]))
                addresses = clients.map(win => win.address);
        }
        const withIds = rows => Array.isArray(rows) && rows.every(row => Number.isInteger(row?.id));
        const displays = readReply("monitors", parts[1], withIds);
        if (displays) monitors = displays;
        const surfaces = readReply("layers", parts[2],
            data => data !== null && typeof data === "object" && !Array.isArray(data));
        if (surfaces) layers = surfaces;
        const spaces = readReply("workspaces", parts[3], withIds);
        if (spaces) {
            const visible = spaces.filter(ws => ws.id >= 1 && ws.id <= 100);
            const byId = {};
            for (const ws of visible) byId[ws.id] = ws;
            workspaces = visible;
            workspaceById = byId;
            const ids = visible.map(ws => ws.id);
            if (ids.length !== workspaceIds.length || ids.some((id, i) => id !== workspaceIds[i]))
                workspaceIds = ids;
        }
        const active = readReply("activeworkspace", parts[4], ws => Number.isInteger(ws?.id));
        if (active) activeWorkspace = active;
    }

    Process {
        id: batch
        command: ["hyprctl", "--batch", "j/clients ; j/monitors ; j/layers ; j/workspaces ; j/activeworkspace"]
        stdout: StdioCollector {}
        onExited: code => {
            if (root.pending) {
                root.pending = false;
                Qt.callLater(root.updateAll);
            }
            if (code === 0) {
                root.acceptBatch(batch.stdout.text);
                reconcile.restart();
            }
        }
    }
}
