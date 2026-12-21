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
        // Bound temporary GPU use, even with many stacked windows.
        let budget = 24 * 1024 * 1024;
        for (const source of ToplevelManager.toplevels.values) {
            const win = HyprlandData.clientForToplevel(source);
            if (!win?.mapped || win.hidden || !win.workspace || !win.at || !win.size) continue;
            const monitor = HyprlandData.monitors.find(m => m.id === win.monitor);
            if (!monitor || !(win.pinned || win.workspace.id === monitor.activeWorkspace?.id ||
                             win.workspace.id === monitor.specialWorkspace?.id)) continue;
            const pixels = win.size[0] * win.size[1] * (monitor.scale ?? 1) ** 2;
            if (!(pixels > 0 && pixels <= budget) || visible.length >= 32) continue;
            budget -= pixels;
            // Client and monitor coordinates are already logical, including on scaled outputs.
            const frame = {source, ready: false, address: win.address.slice(2), output: monitor.name,
                x: win.at[0] - monitor.x, y: win.at[1] - monitor.y,
                w: win.size[0], h: win.size[1]};
            // Repeater copies modelData. Mark the original frame for this arm only.
            frame.markReady = () => { frame.ready = true; };
            visible.push(frame);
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
            if (!frame?.ready || frame.closed || GlobalStates.screenLocked) {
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

                // Native kill mode has no timeout or blank-click event. Explain
                // Escape while previews exist without inferring state afterwards.
                Rectangle {
                    visible: !root.selected
                    anchors.horizontalCenter: parent.horizontalCenter
                    anchors.top: parent.top
                    anchors.topMargin: 48
                    width: Math.min(parent.width - 24, hint.implicitWidth + 32)
                    height: hint.implicitHeight + 20
                    radius: 16
                    color: "#ed221f20"
                    Text {
                        id: hint
                        anchors.centerIn: parent
                        width: parent.width - 32
                        horizontalAlignment: Text.AlignHCenter
                        wrapMode: Text.WordWrap
                        font.pixelSize: 14
                        color: "#fff6ef"
                        text: "Force close  ·  Click a window or press Esc to cancel, even after this hint fades"
                    }
                }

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
                            // Create the texture only once pixels are available.
                            onHasContentChanged: if (hasContent) frozen.active = true
                        }
                        Loader {
                            id: frozen
                            active: false
                            width: tile.width; height: tile.height
                            x: -tile.x - width - 1
                            sourceComponent: ShaderEffectSource {
                                live: false
                                hideSource: true
                                sourceItem: snapshot
                                onScheduledUpdateCompleted: {
                                    if (snapshot.hasContent) tile.modelData.markReady();
                                }
                            }
                        }
                        ShaderEffect {
                            anchors.fill: parent
                            visible: dissolve.running
                            property var source: frozen.item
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
