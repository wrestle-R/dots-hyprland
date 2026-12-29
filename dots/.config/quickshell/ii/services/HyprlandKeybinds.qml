pragma Singleton
pragma ComponentBehavior: Bound

import qs.modules.common
import qs.modules.common.functions
import QtQuick
import Quickshell
import Quickshell.Io
import Quickshell.Hyprland

// Group a snapshot once, retaining Hyprland's category and shortcut order.
Singleton {
    id: root
    property var categories: []
    property string lastReply: ""

    function containsNonFirstRepetitive(bind) {
        const key = bind.key ?? "";
        if (key.includes("mouse") || key.includes("page")) return false;
        // Contains non-1 number
        if (/\d/.test(key) && !key.includes("1")) return true;
        // Contains non-left direction
        if (/^(right|up|down)\b/i.test(key)) return true;
        return false;
    }

    function groupBindings(bindings) {
        const groups = new Map()
        const other = []
        for (let i = 0, n = bindings.length; i < n; ++i) {
            const bind = bindings[i]
            const label = bind?.description
            if (!label || typeof bind.key !== "string") continue
            const colon = label.indexOf(":")
            if (colon < 0) {
                if (!containsNonFirstRepetitive(bind)) other.push(bind)
            } else if (colon > 0) {
                const name = label.slice(0, colon)
                if (!groups.has(name)) groups.set(name, [])
                if (!containsNonFirstRepetitive(bind)) groups.get(name).push(bind)
            }
        }
        const result = []
        groups.forEach((bindings, name) => {
            if (bindings.length) result.push({name, bindings})
        })
        if (other.length) result.push({name: "", bindings: other})
        return result
    }

    Connections {
        target: Hyprland

        function onRawEvent(event) {
            if (event.name == "configreloaded") {
                if (getKeybinds.running) getKeybinds.pending = true
                else getKeybinds.running = true
            }
        }
    }

    Process {
        id: getKeybinds
        running: true
        command: ["hyprctl", "binds", "-j"]
        property bool pending: false
        stdout: StdioCollector {}
        onExited: code => {
            if (pending) {
                pending = false
                Qt.callLater(() => getKeybinds.running = true)
                return
            }
            if (code !== 0 || stdout.text === root.lastReply) return
            try {
                const bindings = JSON.parse(stdout.text)
                if (!Array.isArray(bindings)) return
                root.categories = root.groupBindings(bindings)
                root.lastReply = stdout.text
            } catch (error) {
                console.warn("Could not parse shortcut list")
            }
        }
    }
}
