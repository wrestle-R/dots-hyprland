"""Send synthetic events to a private session bus and check on-disk history."""
import json
import os
from pathlib import Path
import subprocess
import tempfile


def check():
    source = Path(__file__).resolve().parents[1] / "dots/.config/quickshell/ii/services/Notifications.qml"
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        history = root / "history.json"
        history.write_text("[]")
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
    Connections {
        target: Notifications
        function onNotify(item) {
            console.log("RECEIVED", item.summary, item.isTransient);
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
notify-send -t 0 keep
notify-send -t 0 --transient temporary
notify-send -t 0 --transient mixed
notify-send -t 0 remove
wait "$pid"
trap - EXIT
"""
        result = subprocess.run(["dbus-run-session", "sh", "-c", script, "test", str(services.parent)],
                                capture_output=True, text=True, timeout=12, env={"HOME": temp, "XDG_RUNTIME_DIR": temp,
                                     "PATH": os.environ["PATH"], "QT_QPA_PLATFORM": "offscreen"})
        logs = result.stdout + result.stderr
        assert result.returncode == 0 and "Error:" not in logs and logs.count("RECEIVED") == 4, logs[:1800]
        assert [row["summary"] for row in json.loads(history.read_text())] == ["keep"], logs
        assert logs.count("SAVE_HISTORY") == 3, logs
        print("PASS: four notifications, two dismissals, three persistent history writes")


if __name__ == "__main__":
    check()
