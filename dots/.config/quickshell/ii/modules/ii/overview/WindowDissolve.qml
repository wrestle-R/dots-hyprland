pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import Quickshell.Io
import Quickshell.Wayland
import Quickshell.Hyprland
import qs
import qs.services

// Hyprland owns the picker. Its kill event carries the selected window address.
Scope {
    id: root
    property var frames: []
    property string selected: ""

    function clear() {
        expiry.stop();
        frames = [];
        selected = "";
    }

    function arm() {
        clear();
        if (GlobalStates.screenLocked) return;
        const visible = [];
        for (const source of ToplevelManager.toplevels.values) {
            const win = HyprlandData.clientForToplevel(source);
            if (!win?.mapped || win.hidden || !win.workspace || !win.at || !win.size) continue;
            const monitor = HyprlandData.monitors.find(m => m.id === win.monitor);
            if (!monitor || !(win.pinned || win.workspace.id === monitor.activeWorkspace?.id ||
                             win.workspace.id === monitor.specialWorkspace?.id)) continue;
            // Client and monitor coordinates are already logical, including on scaled outputs.
            visible.push({source, address: win.address.slice(2), output: monitor.name,
                x: win.at[0] - monitor.x, y: win.at[1] - monitor.y,
                w: win.size[0], h: win.size[1]});
        }
        frames = visible;
        expiry.restart();
    }

    GlobalShortcut { name: "armDissolve"; onPressed: root.arm() }
    GlobalShortcut { name: "cancelDissolve"; onPressed: root.clear() }
    IpcHandler {
        target: "dissolve"
        function cancel(): void { root.clear(); }
    }
    Timer { id: expiry; interval: 6000; onTriggered: root.clear() }
    Connections {
        target: GlobalStates
        function onScreenLockedChanged() { root.clear(); }
    }
    Connections {
        target: Hyprland
        enabled: root.frames.length > 0 && !root.selected
        function onRawEvent(event) {
            if (event.name !== "closewindow" && event.name !== "kill") return;
            const frame = root.frames.find(f => f.address === event.data);
            if (event.name === "closewindow") {
                if (frame) frame.closed = true;
                return;
            }
            if (!frame || frame.closed || GlobalStates.screenLocked) {
                root.clear();
                return;
            }
            root.selected = frame.address;
            expiry.restart();
        }
    }
    Variants {
        model: Quickshell.screens
        delegate: LazyLoader {
            id: overlay
            required property var modelData
            readonly property var windows: root.frames.filter(f => f.output === modelData.name)
            active: windows.length > 0
            component: PanelWindow {
                id: panel
                screen: overlay.modelData
                color: "transparent"
                exclusionMode: ExclusionMode.Ignore
                anchors { top: true; bottom: true; left: true; right: true }
                WlrLayershell.namespace: "quickshell:dissolve"
                WlrLayershell.layer: WlrLayer.Overlay
                WlrLayershell.keyboardFocus: WlrKeyboardFocus.None
                mask: Region {}

                Repeater {
                    model: overlay.windows
                    delegate: Item {
                        id: tile
                        required property var modelData
                        x: modelData.x
                        y: modelData.y
                        width: modelData.w
                        height: modelData.h
                        ScreencopyView {
                            id: snapshot
                            anchors.fill: parent
                            live: false
                            captureSource: tile.modelData.source
                            onHasContentChanged: if (hasContent) frozen.scheduleUpdate()
                        }
                        // Keep this visible but offscreen. Qt must render the texture
                        // before selection destroys the toplevel.
                        ShaderEffectSource {
                            id: frozen
                            width: tile.width; height: tile.height
                            x: -tile.x - width - 1
                            live: false
                            hideSource: true
                            sourceItem: snapshot
                        }
                        ShaderEffect {
                            anchors.fill: parent
                            visible: dissolve.running
                            property var source: frozen
                            property real progress: 0
                            property vector2d extent: Qt.vector2d(width, height)
                            fragmentShader: Qt.resolvedUrl("dissolve.frag.qsb")
                            NumberAnimation on progress {
                                id: dissolve
                                running: root.selected === tile.modelData.address
                                from: 0; to: 1; duration: 370
                                onFinished: root.clear()
                            }
                        }
                    }
                }
            }
        }
    }
}
