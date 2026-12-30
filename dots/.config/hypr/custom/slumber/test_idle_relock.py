"""Replay the native Slumber singleton offscreen. No real desktop or power commands."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import slumber_backend as backend

HERE = Path(__file__).resolve().parent


class IdleRelock(unittest.TestCase):
    def test_backend_delegates_or_falls_back_once(self):
        for error in (None, FileNotFoundError(), subprocess.TimeoutExpired("qs", 5),
                      subprocess.CalledProcessError(1, "qs")):
            with self.subTest(error=error), patch("sys.argv", ["test", "idle-suspend"]), \
                    patch.object(backend, "run", side_effect=[error, ""]) as run, \
                    patch.object(subprocess, "Popen", side_effect=AssertionError):
                backend.main()
                calls = [call.args[0] for call in run.call_args_list]
                self.assertEqual(calls[0][-3:], ["call", "slumber", "idleSuspend"])
                self.assertEqual(calls[1:], [["systemctl", "suspend"]] if error else [])

    def test_idle_policy(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shell = root / "ii"
            services = shell / "services"
            services.mkdir(parents=True)
            common = shell / "modules/common"
            common.mkdir(parents=True)
            (shell / "qmldir").write_text("module qs\nsingleton GlobalStates 1.0 GlobalStates.qml\n")
            (shell / "GlobalStates.qml").write_text("""pragma Singleton
import QtQuick
QtObject {
    property bool screenLocked: false
    property bool sidebarRightOpen: false
    property bool sessionOpen: false
}
""")
            (common / "qmldir").write_text("module qs.modules.common\nsingleton Config 1.0 Config.qml\n")
            (common / "Config.qml").write_text("""pragma Singleton
import QtQuick
QtObject { property var options: ({lock:{useHyprlock:false}}) }
""")
            (services / "qmldir").write_text("module qs.services\nsingleton Slumber 1.0 Slumber.qml\nsingleton Notifications 1.0 Notifications.qml\n")
            (services / "Notifications.qml").write_text("""pragma Singleton
import QtQuick
QtObject { signal notify(var notification) }
""")
            shutil.copy(HERE / "NotificationPolicy.js", services)
            env = dict(LANG="C.UTF-8", HOME=tmp, XDG_RUNTIME_DIR=tmp, XDG_STATE_HOME=tmp, PATH="/usr/bin",
                       DBUS_SESSION_BUS_ADDRESS=f"unix:path={tmp}/unused", QT_QPA_PLATFORM="offscreen")
            state = root / "quickshell"
            state.mkdir()
            (state / "slumber.json").write_text('{"lidAction":"sleep","allowedApps":[]}')
            # Compile the entire production singleton first, without hardware ownership.
            shutil.copy(HERE / "Slumber.qml", services)
            (shell / "shell.qml").write_text("""import QtQuick
import Quickshell
import qs.services
ShellRoot {
    Component.onCompleted: {
        if (!Slumber.hardwareOwner && !Slumber.active) console.log("LOAD_OK")
        Qt.callLater(Qt.quit)
    }
}
""")
            self.run_shell(shell, env, "LOAD_OK")
            source = (HERE / "Slumber.qml").read_text()
            # Keep the production state transitions and signal handlers. Stub hardware,
            # global shortcuts, IPC transport and all external command execution.
            source = source[:source.index("    Loader { active: root.hardwareOwner;")] + "}\n"
            source = source.replace("    IpcHandler {", "    QtObject { id: ipc; property string target")
            source = source.replace("    id: root", """    id: root
    property double clock: 100000000
    property int suspends: 0
    function requestIdle() { ipc.idleSuspend() }
    function cancelReturn() { ipc.cancelRelock() }
    function record(cmd) { if (cmd.join(" ") === "systemctl suspend") suspends++ }
""", 1).replace("Date.now()", "root.clock").replace("Quickshell.execDetached", "root.record")
            source = source[:source.index("    Process {\n        id: display")] + """
    QtObject { id: display; property bool running: false; property bool turningOff: false; property var command }
""" + source[source.index("    Connections {\n        target: GlobalStates"):]
            source = source[:source.index("    // Poll only")] + source[source.index("    QtObject { id: ipc;"):]
            assert "Process {" not in source and "execDetached" not in source and "GlobalShortcut" not in source
            (services / "Slumber.qml").write_text(source)
            (shell / "shell.qml").write_text(REPLAY)
            self.run_shell(shell, env, "RELOCK_OK")

    def run_shell(self, shell, env, marker):
        proc = subprocess.run(["qs", "--no-color", "-p", shell], env=env, text=True,
                              capture_output=True, timeout=8)
        logs = proc.stdout + proc.stderr
        self.assertTrue(proc.returncode == 0 and marker in logs
                        and "Error:" not in logs and "ERROR" not in logs, logs[-1500:])


REPLAY = """import QtQuick
import Quickshell
import qs
import qs.services
ShellRoot {
    function check(ok, why) { if (!ok) throw Error(why) }
    function unlock() {
        GlobalStates.screenLocked = false
        Slumber.lockSecure = false
    }
    function startSlumber() {
        Slumber.enter()
        Slumber.lockSecure = true
        Slumber.intro = false
        Slumber.dark = true
    }
    function checkIn() {
        startSlumber()
        unlock()
    }
    function relock(seconds, secure=true) {
        Slumber.clock += seconds * 1000
        GlobalStates.screenLocked = true
        Slumber.lockSecure = secure
    }
    function idle(seconds, expectSleep, why) {
        Slumber.clock += seconds * 1000
        const before = Slumber.suspends
        Slumber.requestIdle()
        check(Slumber.suspends === before + (expectSleep ? 1 : 0), why)
    }
    Timer {
        interval: 100; running: true
        onTriggered: {
            Slumber.hardwareOwner = true
            Slumber.lidReady = true
            Slumber.ready = true
            Slumber.lidAction = "slumber"
            startSlumber()
            idle(900, false, "active")
            unlock()
            check(!Slumber.active && !GlobalStates.screenLocked, "unlock")
            relock(331)
            idle(600, false, "overnight incident")
            check(GlobalStates.screenLocked && Slumber.lockSecure, "secure relock retained")
            unlock()
            relock(300)
            idle(600, true, "ordinary lock after second unlock")
            unlock()
            checkIn()
            relock(300)
            idle(600, false, "automatic lock")
            idle(900, true, "single use")
            unlock()
            checkIn()
            relock(30)
            idle(900, true, "immediate manual lock")
            unlock()
            checkIn()
            relock(430)
            idle(600, true, "longer return to work")
            unlock()
            checkIn()
            relock(305)
            idle(900, true, "late idle event")
            unlock()
            checkIn()
            relock(331, false)
            idle(600, true, "missing lock confirmation")
            unlock()
            checkIn()
            idle(931, true, "unlocked")
            checkIn()
            Slumber.cancelReturn()
            relock(331)
            idle(600, true, "cancel")
            unlock()
            Slumber.enter(false)
            Slumber.lockSecure = true
            Slumber.intro = false
            unlock()
            relock(331)
            idle(600, true, "lid-only entry")
            unlock()
            Slumber.enter()
            unlock()
            relock(331)
            idle(600, true, "aborted intro")
            unlock()
            checkIn()
            Slumber.lidAction = "sleep"
            relock(331)
            idle(600, true, "lid preference changed")
            unlock()
            checkIn()
            relock(331)
            idle(600, false, "manual Slumber with sleep lid preference")
            check(!Slumber.active && Slumber.lidAction === "sleep", "no new lid inhibitor")
            unlock()
            checkIn()
            relock(300)
            unlock()
            relock(31)
            idle(600, true, "second unlock before idle")
            unlock()
            console.log("RELOCK_OK")
            Qt.quit()
        }
    }
    Timer { interval: 550; running: true; onTriggered: Qt.quit() }
}
"""

if __name__ == "__main__":
    unittest.main()
