"""Replay the picker with synthetic windows and a private compositor socket."""
import json
import os
from pathlib import Path
import socket
import subprocess
import tempfile
import time

HERE = Path(__file__).resolve().parent
WIN = dict(address="0x123", pid=34, stableId="abc", mapped=True, workspace={"id": 2})


def exercise(mode):
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        shell = root / "ii"
        shell.mkdir()
        # Exercise the installed session component with a fake picker owner.
        edits = json.loads((HERE.parent / "dots/.config/hypr/custom/clipboard/clipboard-integration.json").read_text())
        service = next(item["after"] for item in edits if item["path"].endswith("/Cliphist.qml"))
        picker = service[service.index("    function closePicker"):service.index("    // A copy only")]
        picker = picker.replace("GlobalStates", "states").replace("/.socket.sock", "/picker.sock")
        (shell / "shell.qml").write_text('''import QtQuick
import Quickshell
import Quickshell.Io
ShellRoot {
    id: root
    property var picker: null
    property int callbacks: 0
    property string mode: Quickshell.env("MODE")
    QtObject { id: states; property bool screenLocked: false }
    function refreshPins() {}
    function completed() {
        callbacks++
        const dest = picker.destination
        const valid = ["split", "missing", "reopen"].includes(mode)
        if (valid ? dest?.stableId !== "abc" : dest !== null) throw Error("Wrong destination")
        finish.start()
    }
    Component.onCompleted: {
        beginPicker(root, completed)
        if (mode === "reopen" || mode === "lock") cancel.start()
    }
    Timer {
        id: cancel
        interval: 100
        onTriggered: {
            if (mode === "lock") { states.screenLocked = true; finish.start() }
            else root.beginPicker(root, root.completed)
        }
    }
    Timer {
        id: finish
        interval: 150
        onTriggered: {
            if (root.callbacks !== (root.mode === "lock" ? 0 : 1)) throw Error("Callback count")
            if (root.mode === "lock" && root.picker !== null) throw Error("Still open")
            console.log("PICKER_OK")
            Qt.quit()
        }
    }
    Timer { running: true; interval: 3500; onTriggered: Qt.quit() }
''' + picker + '}')
        cli = root / "hyprctl"
        cli.write_text('#!/bin/sh\necho "$@" >> "$HOME/log"\ncat "$HOME/window"\n')
        cli.chmod(0o700)
        (root / "window").write_text(json.dumps(WIN))
        address = root / "hypr/test/picker.sock"
        address.parent.mkdir(parents=True)
        env = dict(HOME=folder, PATH=folder + ":/usr/bin", XDG_RUNTIME_DIR=folder,
                   MODE=mode, HYPRLAND_INSTANCE_SIGNATURE="test", QT_QPA_PLATFORM="offscreen")
        with socket.socket(socket.AF_UNIX) as server:
            server.bind(str(address))
            server.listen()
            server.settimeout(3)
            if mode == "missing":
                address.unlink()
            with subprocess.Popen(["qs", "-p", str(shell)], env=env, text=True,
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as process:
                try:
                    if mode != "missing":
                        for step in range(2 if mode == "reopen" else 1):
                            connection, _ = server.accept()
                            with connection:
                                connection.settimeout(2)
                                assert connection.recv(64) == b"j/activewindow"
                                if mode == "timeout":
                                    time.sleep(2.1)
                                elif mode == "lock" or mode == "reopen" and step == 0:
                                    time.sleep(.17)
                                elif mode == "broken":
                                    connection.sendall(b'{"pid":12,')
                                else:
                                    connection.sendall(b'{"nested":{}, "extra":{}')
                                    time.sleep(.025)
                                    connection.sendall(b',' + json.dumps(WIN).encode()[1:])
                    logs, _ = process.communicate(timeout=5)
                finally:
                    if process.poll() is None:
                        process.kill()
        assert process.returncode == 0 and "PICKER_OK" in logs and "Error:" not in logs, logs
        calls = root / "log"
        assert (calls.read_text().splitlines() if calls.exists() else []) == (["-j activewindow"] if mode == "missing" else [])
        print("PASS", mode)


if __name__ == "__main__":
    for case in ("split", "missing", "broken", "timeout", "reopen", "lock"):
        exercise(case)
