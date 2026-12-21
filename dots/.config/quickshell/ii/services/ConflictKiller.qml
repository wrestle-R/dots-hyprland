pragma Singleton

import qs.modules.common
import qs.modules.common.functions
import QtQuick
import Quickshell
import Quickshell.Io

Singleton {
    id: root

    property string killDialogQmlPath: FileUtils.trimFileProtocol(Quickshell.shellPath("killDialog.qml"))

    function load() {
        // dummy to force init
    }

    Connections {
        target: Config
        function onReadyChanged() {
            // Quickshell can host tray items with an existing watcher.
            // Unloading KDE's module loses registrations while KDE retains the bus name.
            if (Config.ready) checkConflictsProc.running = true;
        }
    }

    function showDialog() {
        if (!dialog.running) dialog.running = true;
    }
    Process {
        id: dialog
        command: ["qs", "-p", root.killDialogQmlPath]
    }
    Process {
        id: checkConflictsProc
        command: ["pidof", "mako", "dunst"]
        onExited: code => {
            if (code !== 0) return;
            if (Config.options.conflictKiller.autoKillNotificationDaemons)
                Quickshell.execDetached(["killall", "mako", "dunst"]);
            else root.showDialog();
        }
    }
}
