"""Exercise the real wallpaper model and navigation with a harmless switch command."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


def check(home):
    source = Path(__file__).resolve().parents[1] / "dots/.config/quickshell/ii"
    shell = home / "ii"
    for name in ("services/Wallpapers.qml", "modules/common/Images.qml",
                 "modules/common/models/FolderListModelWithHistory.qml", "modules/common/functions/FileUtils.qml"):
        (shell / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(source / name, shell / name)
    common = shell / "modules/common"
    (common / "Directories.qml").write_text("""pragma Singleton
import Quickshell
Singleton {
    readonly property string pictures: Quickshell.env("HOME")
    readonly property string scriptPath: pictures
    readonly property string wallpaperSwitchScriptPath: pictures + "/capture"
}
""")
    (common / "Appearance.qml").write_text("""pragma Singleton
import Quickshell
Singleton { property var m3colors: ({darkmode: true}) }
""")
    capture = home / "capture"
    capture.write_text('#!/usr/bin/python3 -I\nimport json, os, sys\n'
                       'with open(os.environ["HOME"] + "/events","a") as log: print(json.dumps(sys.argv[1:]), file=log)\n')
    capture.chmod(0o700)
    files = home / "Wallpapers"
    folder = files / "sub folder"
    folder.mkdir(parents=True)
    first = files / "🌊 light blue #1.png"
    first.touch()
    (files / "ignore.txt").touch()
    (folder / "winter.jpg").touch()
    (folder / "sunny day.JPG").touch()
    (shell / "shell.qml").write_text("""import QtQuick
import Qt.labs.folderlistmodel
import Quickshell
import qs.services

ShellRoot {
    id: root
    property int step: 0
    property int calls: 0
    Connections {
        target: Wallpapers
        function onChanged() { ++root.calls; }
    }
    Component.onCompleted: Wallpapers.load()
    Timer {
        running: true; repeat: true; interval: 50
        onTriggered: {
            const model = Wallpapers.folderModel;
            if (root.step === 0) {
                if (model) throw Error("Unexpected startup scan");
                Wallpapers.randomFromCurrentFolder(false);
            } else if (!model || model.status !== FolderListModel.Ready) return;
            else if (root.step === 1) {
                if (root.calls !== 1 || model.count !== 2) return;
                if (Wallpapers.selectIndex(-1) || Wallpapers.selectIndex(2)) throw Error("Invalid row");
                Wallpapers.selectIndex(model.isFolder(0) ? 0 : 1);
            } else if (root.step === 2) {
                if (!Wallpapers.effectiveDirectory.endsWith("/sub folder") || model.count !== 2 ||
                        model.isFolder(0) || model.isFolder(1)) return;
                Wallpapers.searchQuery = "sun  day";
            } else if (root.step === 3) {
                if (model.count !== 1 || model.get(0, "fileName") !== "sunny day.JPG") return;
                Wallpapers.selectIndex(0, true);
                Wallpapers.searchQuery = "";
                Wallpapers.navigateBack();
            } else if (root.step === 4) {
                if (!Wallpapers.effectiveDirectory.endsWith("/Wallpapers") || root.calls !== 2 || model.count !== 2 ||
                        !(model.isFolder(0) || model.isFolder(1))) return;
                Wallpapers.navigateForward();
            } else if (root.step === 5) {
                if (!Wallpapers.effectiveDirectory.endsWith("/sub folder") || model.count !== 2 ||
                        model.isFolder(0) || model.isFolder(1)) return;
                Wallpapers.searchQuery = "nomatch";
            } else if (root.step === 6) {
                if (model.count !== 0) return;
                Wallpapers.randomFromCurrentFolder();
            } else {
                if (root.calls !== 2 || Wallpapers.browse() !== model) throw Error("Unexpected selection");
                console.log("BROWSER_OK");
                Qt.quit();
            }
            ++root.step;
        }
    }
    Timer {
        interval: 3500; running: true
        onTriggered: {
            console.log("TIMEOUT", root.step, root.calls, Wallpapers.effectiveDirectory, Wallpapers.folderModel?.count);
            Qt.quit();
        }
    }
}
""")
    env = dict(HOME=str(home), PATH="/usr/bin", LANG="C.UTF-8", XDG_RUNTIME_DIR=str(home),
               QT_QPA_PLATFORM="offscreen", DBUS_SESSION_BUS_ADDRESS="unix:path=" + str(home / "unused"))
    result = subprocess.run(["qs", "-p", shell], cwd=home, env=env, text=True, capture_output=True, timeout=6)
    log = result.stdout + result.stderr
    if result.returncode or "BROWSER_OK" not in log or "Error:" in log or "Binding loop" in log:
        raise RuntimeError(log[-1500:])
    assert [json.loads(line) for line in (home / "events").read_text().splitlines()] == [
        ["--mode", "light", "--image", str(first)],
        ["--mode", "dark", "--image", str(folder / "sunny day.JPG")]]
    print("PASS deferred scan, cold random, files, navigation, filters and empty folder")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        check(Path(directory))
