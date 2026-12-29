"""Exercise Slumber's monitor reader with a fake compositor and no display controls."""
import os
from pathlib import Path
import socket
import subprocess
import tempfile
import time

SOURCE = Path(__file__).resolve().parents[1] / "dots/.config/hypr/custom/slumber/Slumber.qml"


def run(case):
    with tempfile.TemporaryDirectory() as temp:
        home = Path(temp)
        path = home / "hypr/test/mock.sock"
        path.parent.mkdir(parents=True)
        code = SOURCE.read_text()
        poll = code[code.index("    // Poll only"):code.index("    // A fresh answer")]
        poll = poll.replace("/.socket.sock", "/mock.sock").replace("interval: 2000", "interval: 300")
        poll = poll.replace("interval: 750", "interval: 120")
        (home / "shell.qml").write_text('''import QtQuick
import Quickshell
import Quickshell.Io
ShellRoot {
    id: root
    property bool hardwareOwner: true
    property bool active: true
    property bool dark: true
    property bool wantsDark: true
    property bool lockSecure: true
    property bool lidReady: true
    property bool lidClosed: false
    property int wakes: 0
    QtObject { id: display; property bool running: false }
    function interact() { wakes++ }
    Timer {
        running: true; interval: 350
        onTriggered: if (Quickshell.env("CASE") === "lid") root.lidClosed = true
    }
    Timer {
        running: true; interval: 850
        onTriggered: { console.log("WAKES", root.wakes); Qt.quit() }
    }
''' + poll + '}')
        cli = home / "hyprctl"
        cli.write_text("""#!/bin/sh
echo "$@" >> "$HOME/calls"
echo '[{"dpmsStatus":true}]'
test "$CASE" != failure
""")
        cli.chmod(0o700)
        env = dict(HOME=temp, LANG="C.UTF-8", PATH=temp + ":/usr/bin", QT_QPA_PLATFORM="offscreen",
                   XDG_RUNTIME_DIR=temp, HYPRLAND_INSTANCE_SIGNATURE="test", CASE=case)
        with socket.socket(socket.AF_UNIX) as server:
            server.bind(str(path))
            server.listen()
            server.settimeout(2)
            if case == "missing":
                path.unlink()
            with subprocess.Popen(["qs", "-p", home], env=env, text=True, stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT) as process:
                try:
                    count = 0 if case == "missing" else 2 if case in ("split", "failure") else 1
                    for n in range(count):
                        connection, _ = server.accept()
                        with connection:
                            connection.settimeout(1)
                            assert connection.recv(1024) == b"j/monitors"
                            if case == "split":
                                connection.sendall(b'[{"modes": []')
                                time.sleep(.02)
                                connection.sendall(b', "dpmsStatus":false}]' if n == 0 else b', "dpmsStatus":true}]')
                            elif case == "lid":
                                time.sleep(.09)
                                try:
                                    connection.sendall(b'[{"dpmsStatus":true}]')
                                except BrokenPipeError:
                                    pass
                            elif case == "timeout":
                                time.sleep(.17)
                            else:
                                connection.sendall(b'[{"dpmsStatus":')
                    logs, _ = process.communicate(timeout=3)
                finally:
                    if process.poll() is None:
                        process.kill()
        expected = 0 if case in ("failure", "lid") else 1
        assert process.returncode == 0 and f"WAKES {expected}" in logs and "Error:" not in logs, logs
        calls = home / "calls"
        expected_calls = 0 if case in ("split", "lid") else 2 if case == "failure" else 1
        assert (calls.read_text().splitlines() if calls.exists() else []) == ["-j monitors"] * expected_calls
        print("PASS", case)


if __name__ == "__main__":
    for case in ("split", "missing", "truncated", "timeout", "lid", "failure"):
        run(case)
