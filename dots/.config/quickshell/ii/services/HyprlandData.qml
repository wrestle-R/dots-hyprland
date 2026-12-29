pragma Singleton
pragma ComponentBehavior: Bound

import qs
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
    // Keep complete client records fresh without notifying the bar on focus-only changes.
    property var barWindows: ({})
    function barWindowForWorkspace(id) {
        return barWindows[id] ?? null;
    }
    property var lastWorkspaceByMonitor: ({})
    property var workspaces: []
    property var workspaceIds: []
    property var workspaceById: ({})
    property var activeWorkspace: null
    property var monitors: []
    // IDs can have gaps after hotplug. All outputs share the same lookup.
    readonly property var monitorsById: {
        const byId = Object.create(null);
        for (const display of monitors) byId[display.id] = display;
        return byId;
    }
    property var layers: ({})

    // Single pass across all workspaces instead of nested filters per monitor.
    readonly property var fullscreenMonitors: {
        const map = Object.create(null);
        const list = Hyprland.workspaces.values;
        for (let i = 0, n = list.length; i < n; ++i) {
            const ws = list[i];
            if (!ws.active || !ws.monitor) continue;
            const tops = ws.toplevels.values;
            for (let j = 0, m = tops.length; j < m; ++j) {
                if (tops[j].wayland?.fullscreen) {
                    map[ws.monitor.name] = true;
                    break;
                }
            }
        }
        return map;
    }

    // Older IPC versions occasionally miss a workspace event. Reconcile when quiet.
    Timer {
        id: reconcile
        interval: 15000
        running: !GlobalStates.screenLocked
        repeat: true
        onTriggered: root.updateAll()
    }

    Connections {
        target: GlobalStates
        function onScreenLockedChanged() {
            // The lock screen has no title consumers. Keep output and workspace
            // changes live, and catch up with one complete snapshot on unlock.
            if (GlobalStates.screenLocked) {
                titleRefresh.stop();
                if (root.pendingTitlesOnly) root.pending = false;
            } else root.updateAll();
        }
    }

    Timer {
        id: refreshFrame
        interval: 16
        onTriggered: root.updateAll()
    }

    Timer {
        id: titleRefresh
        interval: 120
        onTriggered: root.requestRefresh(true)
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
        requestRefresh(false);
    }

    function requestRefresh(titlesOnly) {
        // A full refresh also satisfies any structural event awaiting a frame.
        if (retriedWorkspace || refreshFrame.running) titlesOnly = false;
        refreshFrame.stop();
        workspaceRetry.stop();
        titleRefresh.stop();
        if (reading || batch.running) {
            pendingTitlesOnly = pending ? pendingTitlesOnly && titlesOnly : titlesOnly;
            pending = true;
            return;
        }
        if (pending) titlesOnly = titlesOnly && pendingTitlesOnly;
        pending = false;
        titleBatch = titlesOnly && snapshots.length === 5 && !!control.path && !retryDelay.running;
        if (!control.path || retryDelay.running) {
            batch.running = true;
            return;
        }
        reading = true;
        deadline.restart();
        control.connected = true;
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
            root.handleEvent(event.name);
        }
    }

    function handleEvent(name) {
        if (["openlayer", "closelayer", "screencast", "screencastv2", "activelayout", "submap", "bell", "ignoregrouplock", "lockgroups"].includes(name)) return;
        if (name === "windowtitle" || name === "windowtitlev2") {
            if (!GlobalStates.screenLocked && !titleRefresh.running && !refreshFrame.running) titleRefresh.start();
            return;
        }
        if (!refreshFrame.running) refreshFrame.start();
    }

    // One IPC batch per frame. Parse only changed parts and retain the last
    // valid snapshot if a command fails or the batch is incomplete.
    property bool pending: false
    property bool pendingTitlesOnly: false
    property var snapshots: []

    // Parse changed documents before publishing any of them. A socket read
    // may end in the middle of a document, even immediately after a brace.
    function acceptBatch(text, titlesOnly = false) {
        let parts = text.trim().split(/\n{3,}/);
        // Both workspace reports include lastwindowtitle. Only monitor and
        // layer data can be reused when the window title changes.
        if (titlesOnly) {
            if (parts.length !== 3 || snapshots.length !== 5) return false;
            parts = [parts[0], snapshots[1], snapshots[2], parts[1], parts[2]];
        }
        if (parts.length !== 5) return false;
        let clients, displays, surfaces, spaces, active;
        const withIds = rows => Array.isArray(rows) && rows.every(row => Number.isInteger(row?.id));
        try {
            if (parts[0] !== snapshots[0]) {
                clients = JSON.parse(parts[0]);
                if (!Array.isArray(clients) || !clients.every(win => typeof win?.address === "string")) return false;
            }
            if (parts[1] !== snapshots[1]) {
                displays = JSON.parse(parts[1]);
                if (!withIds(displays)) return false;
            }
            if (parts[2] !== snapshots[2]) {
                surfaces = JSON.parse(parts[2]);
                if (!surfaces || typeof surfaces !== "object" || Array.isArray(surfaces)) return false;
            }
            if (parts[3] !== snapshots[3]) {
                spaces = JSON.parse(parts[3]);
                if (!withIds(spaces)) return false;
            }
            if (parts[4] !== snapshots[4]) {
                active = JSON.parse(parts[4]);
                if (!Number.isInteger(active?.id)) return false;
            }
        } catch (error) { return false; }
        snapshots = parts;
        if (clients) {
            const byAddress = {};
            // All ten bar cells and the active-window label share this pass.
            // Keep the first window on equal areas, as in the original reduce.
            const largest = {};
            const areas = {};
            const last = {};
            for (const win of clients) {
                byAddress[win.address] = win;
                const id = win.workspace?.id;
                if (Number.isInteger(id) && id > (last[win.monitor] ?? 0))
                    last[win.monitor] = id;
                const area = (win.size?.[0] ?? 0) * (win.size?.[1] ?? 0);
                if (Number.isInteger(id) && area > (areas[id] ?? 0)) {
                    areas[id] = area;
                    largest[id] = win;
                }
            }
            const monitorsWithWindows = Object.keys(last);
            if (monitorsWithWindows.length !== Object.keys(lastWorkspaceByMonitor).length ||
                    monitorsWithWindows.some(key => last[key] !== lastWorkspaceByMonitor[key]))
                lastWorkspaceByMonitor = last;
            largestByWorkspace = largest;
            const ids = Object.keys(largest);
            if (ids.length !== Object.keys(barWindows).length || ids.some(id => {
                const old = barWindows[id], win = largest[id];
                return !old || old.address !== win.address || old.class !== win.class || old.title !== win.title;
            })) {
                const labels = {};
                for (const id of ids) {
                    const win = largest[id];
                    labels[id] = { address: win.address, class: win.class, title: win.title };
                }
                barWindows = labels;
            }
            windowList = clients;
            windowByAddress = byAddress;
            if (clients.length !== addresses.length || clients.some((win, i) => win.address !== addresses[i]))
                addresses = clients.map(win => win.address);
        }
        if (displays) monitors = displays;
        if (surfaces) layers = surfaces;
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
        if (active) activeWorkspace = active;
        return true;
    }

    readonly property string query: "j/clients ; j/monitors ; j/layers ; j/workspaces ; j/activeworkspace"
    readonly property string titleQuery: "j/clients ; j/workspaces ; j/activeworkspace"
    property bool titleBatch: false
    property bool reading: false

    function finish(success) {
        if (success && !titleBatch && !GlobalStates.screenLocked) reconcile.restart();
        if (pending) Qt.callLater(root.drainPending);
    }

    function drainPending() {
        if (pending) requestRefresh(pendingTitlesOnly);
    }

    function fallback() {
        if (!reading) return;
        reading = false;
        deadline.stop();
        titleBatch = false;
        retriedWorkspace = false;
        retryDelay.restart();
        control.connected = false;
        batch.running = true;
    }

    // During output changes Hyprland can briefly have no active workspace.
    // Keep the complete previous snapshot and retry once without switching to CLI.
    property bool retriedWorkspace: false
    Timer { id: workspaceRetry; interval: 100; onTriggered: root.updateAll() }
    Timer { id: deadline; interval: 1000; onTriggered: root.fallback() }
    Timer { id: retryDelay; interval: 30000 }

    // Same read-only batch as hyprctl. Close as soon as the last JSON object
    // arrives. A missing endpoint, short read or timeout uses the CLI instead.
    Socket {
        id: control
        path: {
            const dir = Quickshell.env("XDG_RUNTIME_DIR");
            const instance = Quickshell.env("HYPRLAND_INSTANCE_SIGNATURE");
            return dir && instance ? dir + "/hypr/" + instance + "/.socket.sock" : "";
        }
        onConnectionStateChanged: {
            if (!connected || !root.reading) return;
            write("[[BATCH]]" + (root.titleBatch ? root.titleQuery : root.query));
            flush();
        }
        // Closing a QLocalSocket inside its error callback can reenter Qt teardown.
        onError: if (root.reading) Qt.callLater(root.fallback)
        parser: StdioCollector {
            waitForEnd: false
            onDataChanged: {
                if (!root.reading || !/}\s*$/.test(text)) return;
                const valid = root.acceptBatch(text, root.titleBatch);
                if (!valid) {
                    if (!/\n{3,}\{\s*\}\s*$/.test(text) ||
                            text.trim().split(/\n{3,}/).length !== (root.titleBatch ? 3 : 5)) return;
                    if (!root.retriedWorkspace && !root.pending) workspaceRetry.start();
                }
                root.retriedWorkspace = !valid;
                root.reading = false;
                deadline.stop();
                control.connected = false;
                root.finish(valid);
            }
        }
    }

    Process {
        id: batch
        command: ["hyprctl", "--batch", root.query]
        stdout: StdioCollector {}
        onExited: code => root.finish(code === 0 && root.acceptBatch(batch.stdout.text))
    }
}
