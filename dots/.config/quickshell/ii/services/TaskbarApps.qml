pragma Singleton

import qs.modules.common
import QtQuick
import Quickshell
import Quickshell.Wayland

Singleton {
    id: root

    function isPinned(appId) {
        return Config.options.dock.pinnedApps.indexOf(appId) !== -1;
    }

    function togglePin(appId) {
        if (root.isPinned(appId)) {
            Config.options.dock.pinnedApps = Config.options.dock.pinnedApps.filter(id => id !== appId)
        } else {
            Config.options.dock.pinnedApps = Config.options.dock.pinnedApps.concat([appId])
        }
    }

    readonly property var ignoredPatterns: Config.options.dock.ignoredAppRegexes.map(pattern => new RegExp(pattern, "i"))
    // Keep unchanged entries stable across window opens, closes and pin changes.
    // The map is replaced on each pass so a closed app cannot retain its windows.
    readonly property var buildEntries: {
        let previous = new Map()
        return (pins, windows, ignored) => {
            const groups = new Map()
            for (const pin of pins) {
                const key = pin.toLowerCase()
                if (!groups.has(key)) groups.set(key, {pinned: true, toplevels: []})
            }
            if (pins.length) groups.set("SEPARATOR", {pinned: false, toplevels: []})
            for (const window of windows) {
                const id = window.appId
                if (ignored.some(re => re.test(id))) continue
                const key = id.toLowerCase()
                if (!groups.has(key)) groups.set(key, {pinned: false, toplevels: []})
                groups.get(key).toplevels.push(window)
            }

            const next = new Map()
            const rows = []
            groups.forEach((group, key) => {
                const cached = previous.get(key)
                const same = cached && cached.pinned === group.pinned &&
                    cached.toplevels.length === group.toplevels.length &&
                    group.toplevels.every((window, i) => window === cached.toplevels[i])
                group.entry = same ? cached.entry : appEntryComp.createObject(null, {
                    appId: key, toplevels: group.toplevels, pinned: group.pinned
                })
                next.set(key, group)
                rows.push(group.entry)
            })
            previous = next
            return rows
        }
    }
    readonly property list<var> apps: buildEntries(Config.options.dock.pinnedApps,
        ToplevelManager.toplevels.values, ignoredPatterns)

    component TaskbarAppEntry: QtObject {
        id: wrapper
        required property string appId
        required property list<var> toplevels
        required property bool pinned
    }
    Component {
        id: appEntryComp
        TaskbarAppEntry {}
    }
}
