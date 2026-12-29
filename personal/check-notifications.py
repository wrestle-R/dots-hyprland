"""Send synthetic events to a private session bus and check on-disk history."""
import json
import os
from pathlib import Path
import subprocess
import tempfile


def check(saved_count):
    source = Path(__file__).resolve().parents[1] / "dots/.config/quickshell/ii/services/Notifications.qml"
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        history = root / "history.json"
        history.write_text(json.dumps([{
            "notificationId": i, "time": i, "body": "sample", "appName": "Test",
            "actions": [{"identifier": "expired", "text": "Expired"}], "summary": "saved", "appIcon": "", "image": "", "urgency": "normal"
        } for i in range(saved_count, 0, -1)]))
        services = root / "ii/services"
        services.mkdir(parents=True)
        # Replace desktop settings with fixtures, and count serialization calls.
        code = source.read_text().replace("import qs.modules.common", "").replace("import qs\n", "")
        code = code.replace("Directories.notificationsPath", json.dumps(history.as_uri()))
        code = code.replace("GlobalStates?.sidebarRightOpen", "false").replace("Config?.options.notifications.timeout", "7000")
        code = code.replace("function stringifyList(list) {", 'function stringifyList(list) { console.log("SAVE_HISTORY");')
        (services / source.name).write_text(code)
        (services.parent / "shell.qml").write_text('''
import QtQuick
import Quickshell
import qs.services
ShellRoot {
    id: test
    property int popupChanges: 0
    property int groupChanges: 0
    property var expired: []
    Connections {
        target: Notifications
        function onPopupListChanged() { test.popupChanges++ }
        function onPopupGroupsByAppNameChanged() { test.groupChanges++ }
        function onTimeout(id) { test.expired.push(id) }
        function onInitDone() {
            if (Notifications.list.some(item => item.actions.length || item.isTransient))
                throw Error("Restored notification still has active controls");
        }
        function onNotify(item) {
            if (item.summary === "keep" && item.actions[0]?.identifier !== "show")
                throw Error("Missing live action");
            const saved = Number(Quickshell.env("SAVED_COUNT"));
            if (item.notificationId <= saved || Notifications.idOffset !== saved) throw Error("Restored ID collision");
            console.log("RECEIVED", item.summary, item.isTransient);
            if (item.summary === "mixed") {
                const pending = Notifications.popupList.slice()
                if (pending.length !== 11 || !item.isTransient || !item.timer) throw Error("incoming popups")
                test.popupChanges = 0; test.groupChanges = 0
                Notifications.timeoutAll()
                if (test.popupChanges !== 1 || test.groupChanges !== 1)
                    throw Error("repeated popup or group updates")
                if (Notifications.popupList.length || Notifications.popupAppNameList.length ||
                    test.expired.join() !== pending.map(n => n.notificationId).join() ||
                    pending.some(n => n.popup || (!n.isTransient && n.timer)) || !item.timer)
                    throw Error("batch, timers or expiry order")
                Notifications.timeoutAll()
                if (test.expired.length !== pending.length) throw Error("double timeout")
                Notifications.silent = true
            }
            if (item.summary === "quiet") {
                if (item.popup || Notifications.popupList.length) throw Error("inhibited popup")
                if (Notifications.list.some(n => n.summary === "mixed")) throw Error("transient never expired")
                if (Notifications.list.filter(n => n.summary.startsWith("popup")).length !== 9)
                    throw Error("persistent rows expired")
                Notifications.silent = false
            }
            if (item.summary === "remove" && (!item.popup || Notifications.popupList.length !== 1))
                throw Error("new popup after expiry")
            if (item.summary === "temporary") Notifications.discardNotification(item.notificationId);
            if (item.summary === "remove") {
                const ids = Notifications.list.filter(n => n.summary !== "keep").map(n => n.notificationId);
                Notifications.discardNotifications(ids);
                done.start();
            }
        }
    }
    Timer { id: done; interval: 400; onTriggered: Qt.quit() }
    Timer { running: true; interval: 6000; onTriggered: Qt.quit() }
}
''')
        script = """
set -eu
qs -p "$1" &
pid=$!
trap 'kill "$pid" 2>/dev/null || true' EXIT
gdbus wait --session --timeout 4 org.freedesktop.Notifications
sleep .25
gdbus call --session -d org.freedesktop.Notifications -o /org/freedesktop/Notifications -m org.freedesktop.Notifications.Notify test 0 '' keep body "['show', 'Show']" '{}' 0
notify-send -t 0 --transient temporary
for i in 1 2 3 4 5 6 7 8 9; do notify-send -a "app$i" -t 6000 "popup$i"; done
notify-send -t 300 --transient mixed
sleep .65
notify-send -t 0 quiet
notify-send -t 0 remove
wait "$pid"
trap - EXIT
"""
        result = subprocess.run(["dbus-run-session", "sh", "-c", script, "test", str(services.parent)],
                                capture_output=True, text=True, timeout=12, env={"HOME": temp, "SAVED_COUNT": str(saved_count), "XDG_RUNTIME_DIR": temp,
                                     "PATH": os.environ["PATH"], "QT_QPA_PLATFORM": "offscreen"})
        logs = result.stdout + result.stderr
        assert result.returncode == 0 and "Error:" not in logs and "Unable to assign" not in logs and logs.count("RECEIVED") == 14, logs[:1800]
        assert logs.count("[Notifications] File loaded") == 1, logs
        assert [row["summary"] for row in json.loads(history.read_text())] == ["keep"], logs
        persisted = json.loads(history.read_text())[0]
        assert persisted["actions"] == [{"identifier": "show", "text": "Show"}], logs
        assert logs.count("SAVE_HISTORY") == 13, logs
        print("PASS", saved_count, "restored, 14 incoming, 11 popups expired in one update, 13 history writes")


if __name__ == "__main__":
    check(0)
    check(50)
