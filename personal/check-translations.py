"""Exercise the actual translation singleton in an isolated QuickShell configuration."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


def check(home, service, extra):
    shell = home / "ii"
    services = shell / "services"
    services.mkdir(parents=True)
    shutil.copy(service, services)
    common = shell / "modules/common"
    common.mkdir(parents=True)
    (common / "Config.qml").write_text("""pragma Singleton
import QtQuick
QtObject {
    property string locale: "fr_FR"
    property var options: ({language: {ui: locale}})
}
""")
    (common / "Directories.qml").write_text("""pragma Singleton
import Quickshell
Singleton { readonly property string shellConfig: Quickshell.env("HOME") }
""")
    builtin = shell / "translations"
    builtin.mkdir()
    (builtin / "fr_FR.json").write_text(json.dumps({"Hello": "Bonjour /*keep*/", "Go": ""}))
    (builtin / "de_DE.json").write_text('{"Hello": "Hallo"}')
    (builtin / "ignore.txt").touch()
    if extra:
        user = home / "translations"
        user.mkdir()
        (user / "fr_FR.json").write_text('{"Hello":"Other","Go":"Aller","New":"Nouveau"}')
        (user / "xy.json").write_text('{"New":"Local"}')
    wrapper = home / "find"
    wrapper.write_text('#!/bin/sh\necho find >> "$HOME/calls"\nexec /usr/bin/find "$@"\n')
    wrapper.chmod(0o700)
    # A JSON file in the working directory must never become a locale.
    (home / "unrelated.json").write_text("{}")
    expected = "de_DE,fr_FR,xy" if extra else "de_DE,fr_FR"
    fixture = """import QtQuick
import Quickshell
import qs.services
import qs.modules.common

ShellRoot {
    id: root
    property string hello: Translation.tr("Hello")
    property string other: Translation.tr("New")
    property bool extra: Quickshell.env("EXTRA") === "yes"
    property int step: -1
    Timer {
        interval: 25; running: true; repeat: true
        onTriggered: {
            if (root.step === -1) {
                if (root.hello !== "Bonjour" || root.other !== (root.extra ? "Nouveau" : "New")) return;
                console.log("DESKTOP_READY");
                Translation.discoverLanguages();
                Translation.discoverLanguages();
            } else if (root.step === 0) {
                if (root.hello !== "Bonjour" || root.other !== (root.extra ? "Nouveau" : "New") ||
                        Translation.tr("Go") !== (root.extra ? "Aller" : "Go") ||
                        Translation.allAvailableLanguages.join(",") !== Quickshell.env("EXPECTED")) return;
                Config.locale = "de_DE";
            } else if (root.step === 1) {
                if (root.hello !== "Hallo" || root.other !== "New") return;
                Config.locale = "xy";
            } else if (root.step === 2) {
                if (root.hello !== "Hello" || root.other !== (root.extra ? "Local" : "New")) return;
                Config.locale = "fr_FR";
            } else {
                if (root.hello !== "Bonjour" || root.other !== (root.extra ? "Nouveau" : "New")) return;
                console.log("LANGUAGES_OK");
                Qt.quit();
            }
            ++root.step;
        }
    }
    Timer {
        running: true; interval: 2600
        onTriggered: {
            console.log("TIMEOUT", root.step, root.hello, root.other, Translation.allAvailableLanguages);
            Qt.quit();
        }
    }
}
"""
    env = dict(HOME=str(home), LANG="C.UTF-8", PATH=str(home) + ":/usr/bin", XDG_RUNTIME_DIR=str(home),
               EXTRA="yes" if extra else "no", EXPECTED=expected, QT_QPA_PLATFORM="offscreen",
               DBUS_SESSION_BUS_ADDRESS="unix:path=" + str(home / "unused"))
    # A desktop session reads the selected language without starting find.
    entry = shell / "shell.qml"
    entry.write_text(fixture.replace("console.log(\"DESKTOP_READY\");", 'console.log("DESKTOP_READY"); Qt.quit(); return;'))
    desktop = subprocess.run(["qs", "-p", shell], cwd=home, env=env, text=True, capture_output=True, timeout=6)
    assert desktop.returncode == 0 and "DESKTOP_READY" in desktop.stdout + desktop.stderr
    assert not (home / "calls").exists()
    entry.write_text(fixture)
    result = subprocess.run(["qs", "-p", shell], cwd=home, env=env, text=True, capture_output=True, timeout=6)
    log = result.stdout + result.stderr
    if result.returncode or "LANGUAGES_OK" not in log or "Error:" in log or "Binding loop" in log:
        raise RuntimeError(log[-1500:])
    assert (home / "calls").read_text().splitlines() == ["find"]
    print("PASS language changes, fallback and list with" + ("" if extra else "out") + " user catalogs")


if __name__ == "__main__":
    source = Path(__file__).resolve().parents[1] / "dots/.config/quickshell/ii/services/Translation.qml"
    for extra in (False, True):
        with tempfile.TemporaryDirectory() as folder:
            check(Path(folder), source, extra)
