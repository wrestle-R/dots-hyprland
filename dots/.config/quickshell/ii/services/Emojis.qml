pragma Singleton
pragma ComponentBehavior: Bound

import qs.modules.common
import qs.modules.common.functions
import QtQuick
import Quickshell
import Quickshell.Io

/**
 * Emojis.
 */
Singleton {
    id: root
    property string emojiScriptPath: `${Directories.config}/hypr/hyprland/scripts/fuzzel-emoji.sh`
	property string lineBeforeData: "### DATA ###"
    property list<var> list
    // Build the fuzzy index only on the first nonempty search. A list change
    // replaces the closure, dropping both the old index and prefix results.
    Timer {
        id: releaseEmojiIndex
        interval: 30000
        onTriggered: root.searchIndex(null)
    }
    readonly property var searchIndex: {
        const rows = Array.from(root.list);
        const recent = new Map();
        let targets;
        return query => {
            if (query === null) {
                recent.clear();
                targets = undefined;
                return rows;
            }
            if (!query) return rows;
            releaseEmojiIndex.restart();
            if (recent.has(query)) return recent.get(query);
            if (!targets) targets = rows.map(row => Fuzzy.prepare(row));
            const matches = Fuzzy.go(query, targets, {all:true}).map(r => r.target);
            if (query.length <= 32) {
                if (recent.size >= 8) recent.delete(recent.keys().next().value);
                recent.set(query, matches);
            }
            return matches;
        };
    }
    function fuzzyQuery(search: string): var {
        return root.searchIndex(search);
    }

    function load() {
        emojiFileView.reload()
    }

    function updateEmojis(fileContent) {
        const lines = fileContent.split("\n")
        const dataIndex = lines.indexOf(root.lineBeforeData)
        if (dataIndex === -1) {
            console.warn("No data section found in emoji script file.")
            return
        }
        const emojis = lines.slice(dataIndex + 1).filter(line => line.trim() !== "")
        root.list = emojis.map(line => line.trim())
    }

    FileView { 
        id: emojiFileView
        path: Qt.resolvedUrl(root.emojiScriptPath)
        onLoadedChanged: {
            const fileContent = emojiFileView.text()
            root.updateEmojis(fileContent)
        }
    }
}
