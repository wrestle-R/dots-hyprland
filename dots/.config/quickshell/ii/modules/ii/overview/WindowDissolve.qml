pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import Quickshell.Wayland
import Quickshell.Hyprland
import Quickshell.Io
import qs

// Passive overlay only. Hyprland owns the picker, cancellation and signal delivery.
Scope {
    id: root
    property bool armed: false
    property rect area: Qt.rect(0, 0, 0, 0)
    property string output: ""
    signal scatter()

    GlobalShortcut {
        name: "armDissolve"
        onPressed: {
            if (GlobalStates.screenLocked) return;
            root.armed = true;
            expiry.restart();
        }
    }
    Timer { id: expiry; interval: 6000; onTriggered: root.armed = false }
    Connections {
        target: GlobalStates
        function onScreenLockedChanged() { root.armed = false; }
    }
    IpcHandler {
        target: "dissolve"
        function cancel(): void { root.armed = false; }
        function play(monitor: string, x: int, y: int, w: int, h: int): void {
            if (!root.armed || GlobalStates.screenLocked || w <= 0 || h <= 0) return;
            root.output = monitor;
            root.area = Qt.rect(x, y, w, h);
            root.scatter();
        }
    }
    Variants {
        model: Quickshell.screens
        delegate: LazyLoader {
            id: overlay
            required property var modelData
            active: root.armed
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
                ScreencopyView {
                    id: snapshot
                    anchors.fill: parent
                    live: false
                    captureSource: panel.screen
                }
                ShaderEffectSource {
                    id: crop
                    visible: false
                    sourceItem: snapshot
                    hideSource: true
                    sourceRect: root.area
                }
                ShaderEffect {
                    id: fragments
                    visible: dissolve.running && panel.screen.name === root.output
                    x: root.area.x
                    y: root.area.y
                    width: root.area.width
                    height: root.area.height
                    property var source: crop
                    property real progress: 0
                    property vector2d extent: Qt.vector2d(width, height)
                    fragmentShader: Qt.resolvedUrl("dissolve.frag.qsb")
                    NumberAnimation on progress {
                        id: dissolve
                        running: false
                        from: 0; to: 1; duration: 370
                        onFinished: root.armed = false
                    }
                    Connections {
                        target: root
                        function onScatter() {
                            if (root.output === panel.screen.name) dissolve.restart();
                        }
                    }
                }
            }
        }
    }
}
