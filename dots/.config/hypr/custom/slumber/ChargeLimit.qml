pragma Singleton
import qs
import QtQuick
import Quickshell
import Quickshell.Io

Singleton {
    id: root
    property bool supported: false
    property bool enabled: false
    property int actual: 100
    property int requested: 95
    property bool initialized: false
    property string statusLabel: "Reading battery…"
    property string explanation: ""
    property string error: ""
    property bool busy: setter.running
    property bool panelExpanded: false
    property bool pendingRefresh: false
    function refresh() {
        if (reader.running) pendingRefresh = true;
        else reader.running = true;
    }
    function apply(on) {
        if (setter.running || !supported) return;
        error = "";
        setter.command = ["pkexec", "/usr/local/libexec/rdp-charge-limit", on ? "apply" : "off", String(requested)];
        setter.running = true;
    }
    Timer {
        interval: 15000
        running: GlobalStates.sidebarRightOpen && root.panelExpanded
        triggeredOnStart: true
        repeat: true
        onTriggered: root.refresh()
    }
    Process {
        id: reader
        onExited: code => {
            if (code !== 0) {
                root.supported = false;
                root.statusLabel = "Battery status unavailable";
            }
            if (root.pendingRefresh) {
                root.pendingRefresh = false;
                Qt.callLater(root.refresh);
            }
        }
        command: ["python3", "-S", Quickshell.shellPath("services/slumber_backend.py"), "battery-status"]
        stdout: StdioCollector {
            onStreamFinished: {
                try {
                    const data=JSON.parse(text); root.supported=data.supported;
                    const battery=data.batteries.length ? data.batteries[0] : null;
                    root.actual=battery ? battery.end : 100;
                    root.enabled=battery ? battery.enforced : false;
                    root.statusLabel=battery ? battery.label : "Charge limits unavailable";
                    root.explanation=battery ? battery.explanation : "";
                    if (battery && !root.initialized) { root.requested=battery.preferred; root.initialized=true; }
                }
                catch (e) { root.supported = false; root.statusLabel = "Battery status unavailable"; }
            }
        }
    }
    Process {
        id: setter
        stdout: StdioCollector { id: resultOutput }
        stderr: StdioCollector {}
        onExited: (code, status) => {
            root.refresh();
            if (code !== 0) {
                let detail = "Authentication cancelled or helper unavailable.";
                try { detail = JSON.parse(resultOutput.text).error || detail; } catch (e) {}
                root.error = "Charge change failed. " + detail + " Check the actual limit above.";
            }
        }
    }
}
