"""Replay local clock changes against the actual calendar row and date bindings."""
from pathlib import Path
import os
import subprocess
import tempfile

source = Path(__file__).resolve().parents[1] / "dots/.config/quickshell/ii"
with tempfile.TemporaryDirectory() as tmp:
    shell = Path(tmp) / "ii"
    for directory in ("services", "modules/common/functions"):
        (shell / directory).mkdir(parents=True)
    utils = "modules/common/functions/DateUtils.qml"
    (shell / utils).write_bytes((source / utils).read_bytes())
    row = (source / "modules/common/widgets/WeekRow.qml").read_text()
    (shell / "WeekRow.qml").write_text(row)
    data = (source / "services/DateTime.qml").read_text()
    data = data[:data.index("    property var clock:")] + """
    property QtObject clock: QtObject { property date date: new Date(2026, 0, 1) }
""" + data[data.index("    // Local calendar"):data.index("    property string uptime:")]
    (shell / "services/DateTime.qml").write_text(data + "}\n")
    (shell / "modules/common/Config.qml").write_text("""pragma Singleton
import QtQuick
QtObject {
    property var options: ({time:{format:"hh:mm", shortDateFormat:"dd/MM",
        dateWithYearFormat:"dd/MM/yyyy", dateFormat:"ddd hh:mm:ss"}})
}
""")
    (shell / "shell.qml").write_text("""import QtQuick
import Quickshell
import qs.services
ShellRoot {
    id: test
    property int changes: 0
    WeekRow {
        id: week
        date: new Date(2026, 0, 1)
        locale: Qt.locale()
        onModelChanged: test.changes++
    }
    function check(ok, why) { if (!ok) throw Error(why) }
    Component.onCompleted: {
        test.changes = 0
        for (let i = 1; i <= 1440; i++) {
            DateTime.clock.date = new Date(2026, 0, 1, 0, i)
            check(week.model.find(d => d.today)?.day === (i === 1440 ? 2 : 1), "day")
        }
        console.log("ROW_CHANGES", test.changes)
        check(test.changes === 1, "repeated rebuild")
        for (const d of [new Date(2026,2,8,1,59,59), new Date(2026,2,8,3,0,0),
                         new Date(2026,11,31,23,59,59), new Date(2027,0,1), new Date(2024,1,29)]) {
            DateTime.clock.date = d
            check(DateTime.date === Qt.locale().toString(d, "dd/MM/yyyy"), "date")
            check(DateTime.shortDate === Qt.locale().toString(d, "dd/MM"), "short")
            check(DateTime.time === Qt.locale().toString(d, "hh:mm"), "minute")
            check(DateTime.longDate === Qt.locale().toString(d, "ddd hh:mm:ss"), "seconds")
        }
        console.log("CALENDAR_OK")
    }
    Timer { running: true; interval: 10; onTriggered: Qt.quit() }
}
""")
    for zone in ("Asia/Kolkata", "America/New_York"):
        env = dict(HOME=tmp, XDG_RUNTIME_DIR=tmp, PATH=os.environ["PATH"], QT_QPA_PLATFORM="offscreen",
                   TZ=zone, LC_ALL="C.UTF-8", DBUS_SESSION_BUS_ADDRESS="unix:path=" + tmp + "/unused")
        run = subprocess.run(["qs", "-p", shell], env=env, capture_output=True, text=True, timeout=10)
        logs = run.stdout + run.stderr
        assert run.returncode == 0 and "CALENDAR_OK" in logs and "Error:" not in logs, logs[-1200:]
        print("PASS", zone, "calendar rollover, leap day, custom formats")
