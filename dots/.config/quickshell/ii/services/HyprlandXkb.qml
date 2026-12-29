pragma Singleton

import QtQuick
import Quickshell
import Quickshell.Io
import Quickshell.Hyprland
import qs.modules.common

/**
 * Exposes the active Hyprland Xkb keyboard layout name and code for indicators.
 */
Singleton {
    id: root
    // You can read these
    property list<string> layoutCodes: []
    property string currentLayoutName: ""
    property var baseLayoutFilePath: "/usr/share/X11/xkb/rules/base.lst"
    property bool needsLayoutRefresh: false
    property var cachedLayoutCodes: new Map()
    readonly property string currentLayoutCode: cachedLayoutCodes.get(currentLayoutName) ?? ""

    // Index the layout and variant sections together, including descriptions
    // with commas. A keyboard change only needs a lookup in this map.
    function layoutIndex(text) {
        const result = new Map()
        const lines = text.split("\n")
        let section = ""
        for (let i = 0; i < lines.length; ++i) {
            const line = lines[i]
            if (line.startsWith("!")) {
                section = line.slice(1).trim()
                continue
            }
            if (section !== "layout" && section !== "variant") continue
            const match = section === "layout"
                ? line.match(/^\s*(\S+)\s+(.+)$/)
                : line.match(/^\s*(\S+)\s+(\S+:)\s+(.+)$/)
            if (!match) continue
            const name = match[match.length - 1].trim()
            if (!result.has(name)) result.set(name, section === "layout" ? match[1] : match[2] + match[1])
        }
        return result
    }

    FileView {
        path: root.baseLayoutFilePath
        watchChanges: true
        onFileChanged: reload()
        onLoaded: root.cachedLayoutCodes = root.layoutIndex(text())
    }

    // Find out available layouts and current active layout. Should only be necessary on init
    Process {
        id: fetchLayoutsProc
        running: true
        command: ["hyprctl", "-j", "devices"]

        stdout: StdioCollector {
            id: devicesCollector
            onStreamFinished: {
                let keyboard
                try { keyboard = JSON.parse(text).keyboards.find(kb => kb.main === true) }
                catch (error) { return }
                if (!keyboard?.layout || !keyboard.active_keymap) return
                root.layoutCodes = keyboard.layout.split(",")
                root.currentLayoutName = keyboard.active_keymap
            }
        }
    }

    // Update the layout name when it changes
    Connections {
        target: Hyprland
        function onRawEvent(event) {
            if (event.name === "activelayout") {
                if (root.needsLayoutRefresh) {
                    root.needsLayoutRefresh = false;
                    fetchLayoutsProc.running = true;
                }

                // If there's only one layout, the updated layout is always the same
                if (root.layoutCodes.length <= 1) return;

                // Update when layout might have changed
                const dataString = event.data;
                root.currentLayoutName = dataString.substring(dataString.indexOf(",") + 1);

                // Update layout for on-screen keyboard (osk)
                Config.options.osk.layout = root.currentLayoutName.split(" (")[0];
            } else if (event.name == "configreloaded") {
                // Mark layout code list to be updated when config is reloaded
                root.needsLayoutRefresh = true;
            }
        }
    }
}
