"""Replay recording shortcuts using a private QuickShell and inert capture tools."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

import config


def stub(home, name, code):
    p = home / name
    p.write_text("#!/bin/bash\n" + code + "\n")
    p.chmod(0o700)


def run(home):
    shell = config.stage(home / "config") / "quickshell/ii"
    recorder = home / "with spaces/record.sh"
    recorder.parent.mkdir()
    shutil.copy(shell / "scripts/videos/record.sh", recorder)
    env = dict(HOME=str(home), PATH=str(home) + ":/usr/bin", LANG="C.UTF-8",
               QT_QPA_PLATFORM="offscreen", XDG_RUNTIME_DIR=str(home),
               HYPRLAND_INSTANCE_SIGNATURE="fixture", DBUS_SESSION_BUS_ADDRESS="unix:path=" + str(home / "unused"))
    if os.environ.get("WAYLAND_DISPLAY"):
        env["WAYLAND_DISPLAY"] = os.path.join(os.environ["XDG_RUNTIME_DIR"], os.environ["WAYLAND_DISPLAY"])
        env["QT_QPA_PLATFORM"] = "wayland"
    stub(home, "pgrep", 'exit "${CHECK:-1}"')
    stub(home, "pkill", 'exit "${STOP:-1}"')
    stub(home, "hyprctl", """echo '[{"focused":true,"name":"test screen"}]'""")
    stub(home, "pactl", '[[ $1 == get-default-sink ]] || exit 2; echo mock-sink')
    stub(home, "slurp", 'touch "$HOME/unexpected"; exit 1')
    stub(home, "notify-send", 'printf "%s|%s\\n" "$1" "$2" >> "$HOME/notices"')
    stub(home, "wf-recorder", '''printf '%s\\0' "$@" > "$HOME/argv"
while (( $# )); do
    if [[ $1 == -f ]]; then echo mock > "$2"; break; fi
    shift
done
sleep 0.1
exit "${RESULT:-0}"''')
    dest = home / "output folder"
    cfg = home / ".config/illogical-impulse/config.json"
    cfg.parent.mkdir(parents=True)
    cfg.write_text(json.dumps({"screenRecord": {"savePath": str(dest)}}))
    for args in (["--region", ""], ["--region", "--sound"], ["--region"], ["--region", "1,2 0x2"]):
        assert subprocess.run([recorder, *args], env=env).returncode == 2
    assert not (home / "unexpected").exists() and not (home / "argv").exists()
    subprocess.run([recorder, "--sound", "--fullscreen"], env=env, check=True)
    args = (home / "argv").read_bytes().decode().split("\0")
    assert args[args.index("-o")+1] == "test screen" and args.count("--audio=mock-sink.monitor") == 1
    file = next(dest.glob("*.mp4"))
    assert args[args.index("-f")+1] == "./" + file.name
    assert "Starting recording|" + file.name in (home / "notices").read_text()
    assert subprocess.run([recorder, "--region", "-75,1 80x90"], env=dict(env, RESULT="9")).returncode == 9
    args = (home / "argv").read_bytes().decode().split("\0")
    assert args[args.index("--geometry")+1] == "-75,1 80x90" and not any(a.startswith("--audio") for a in args)
    (home / "argv").unlink()

    # Retain actual IPC, shared toggle logic, selector, action and detached
    # recorder. Replace panel windows and global shortcuts to avoid live input.
    globals_file = shell / "GlobalStates.qml"
    src = globals_file.read_text()
    globals_file.write_text(src[:src.index("    property bool searchOpen:")] + "}\n")
    dirs = shell / "modules/common/Directories.qml"
    src = dirs.read_text().split("// Cleanup on init")[0]
    src = "\n".join('    property string recordScriptPath: Quickshell.env("HOME") + "/with spaces/record.sh"'
                    if "property string recordScriptPath:" in line else line for line in src.splitlines())
    dirs.write_text(src + "\n}\n")
    region = shell / "modules/ii/regionSelector"
    selector = region / "RegionSelector.qml"
    src = selector.read_text().split("    GlobalShortcut {")[0]
    selector.write_text(src.replace("model: Quickshell.screens", "model: [1,2]") + "}\n")
    (region / "RegionSelection.qml").write_text("""import QtQuick
Item {
    enum SnipAction { Copy, Edit, Search, CharRecognition, Record, RecordWithSound }
    enum SelectionMode { RectCorners, Circle }
    property var screen
    property var submitOcr
    property var action
    property var selectionMode
    signal recordRegion(var command)
    signal dismiss()
}
""")
    (shell / "shell.qml").write_text("""//@ pragma UseQApplication
import QtQuick
import Quickshell
import qs
import qs.modules.common
import qs.modules.common.utils
import qs.modules.ii.regionSelector
ShellRoot {
    id: test
    RegionSelector { id: selector }
    Component.onCompleted: {
        Config.blockWrites = true;
        selector.recordWithSound();
    }
    Timer {
        id: probe
        property int step: 0
        interval: 50; running: true; repeat: true
        onTriggered: {
            if (step === 0 && GlobalStates.regionSelectorOpen) {
                if (selector.action !== RegionSelection.SnipAction.RecordWithSound) throw Error("wrong action");
                selector.record();
                step++;
            } else if (step === 1 && !GlobalStates.regionSelectorOpen) {
                selector.recordWithSound();
                step++;
            } else if (step === 2 && GlobalStates.regionSelectorOpen) {
                const cmd = ScreenshotAction.getCommand(12, 20, 128, 256, "", ScreenshotAction.Action.RecordWithSound);
                selector.startRecording(1, cmd);
                step++;
            } else if (step === 3 && !GlobalStates.regionSelectorOpen) {
                console.log("RECORD_OK");
                Qt.quit();
            }
        }
    }
    Timer { running: true; interval: 5000; onTriggered: { console.log("TIMEOUT", probe.step); Qt.quit(); } }
}
""")
    result = subprocess.run(["qs", "-p", shell], cwd=home, env=env, capture_output=True, text=True, timeout=9)
    logs = result.stdout + result.stderr
    if result.returncode or "RECORD_OK" not in logs or "Error:" in logs:
        raise RuntimeError(logs[-1800:])
    args = (home / "argv").read_bytes().decode().split("\0")
    assert args[args.index("--geometry")+1] == "12,20 128x256" and "--audio=mock-sink.monitor" in args
    assert "Recording failed|Recorder exited with status 9." in (home / "notices").read_text()
    print("PASS recorder arguments, filename, audio, failure, cancellation and completion IPC")

    waffle = shell / "modules/waffle/screenSnip"
    controller = waffle / "WScreenSnip.qml"
    controller.write_text(controller.read_text().split("    GlobalShortcut {")[0] + "}\n")
    (waffle / "WRegionSelectionPanel.qml").write_text("""import QtQuick
Item {
    enum MediaType { Image, Video }
    enum VideoAction { Record, RecordWithSound }
    signal closed()
    property int mediaType
    property int videoAction
    Component.onCompleted: console.log("PANEL_OPEN")
    onVideoActionChanged: console.log("PANEL_AUDIO", videoAction)
}
""")
    (shell / "shell.qml").write_text("""//@ pragma UseQApplication
import QtQuick
import Quickshell
import qs
import qs.modules.waffle.screenSnip
ShellRoot {
    WScreenSnip { id: controller }
    Component.onCompleted: controller.recordWithSound()
    Timer {
        running: true; interval: 600
        onTriggered: { console.log("WAFFLE_DONE", GlobalStates.regionSelectorOpen); Qt.quit(); }
    }
}
""")
    for check, stop, opens in [(1, 0, True), (0, 0, False), (0, 1, False), (2, 0, False)]:
        result = subprocess.run(["qs", "-p", shell], cwd=home, env=dict(env, CHECK=str(check), STOP=str(stop)),
                                capture_output=True, text=True, timeout=6)
        logs = result.stdout + result.stderr
        assert "WAFFLE_DONE " + str(opens).lower() in logs and "Error:" not in logs, logs[-1400:]
        assert ("PANEL_OPEN" in logs) == opens and ("PANEL_AUDIO 1" in logs) == opens
    print("PASS Waffle recording selection, active recorder, failed stop and failed lookup")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        run(Path(tmp))
