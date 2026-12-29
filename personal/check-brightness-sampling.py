"""Exercise the real anti-flashbang pipeline with synthetic pixels and no hardware."""
import os
from pathlib import Path
import subprocess
import tempfile


source = (Path(__file__).resolve().parents[1] / "dots/.config/quickshell/ii/services/Brightness.qml").read_text()
sample = source[source.index("    property int workspaceAnimationDelay"):source.index("    // External trigger")]
sample = sample.replace("model: Quickshell.screens", """model: [{name:"panel 'one'"}]""")
sample = sample.replace("Config.options.light.antiFlashbang.enable && Appearance.m3colors.darkmode", "root.active")
sample = sample.replace("target: Hyprland", "target: root")
sample = sample.replace("id: screenshotProc", """id: screenshotProc
                onRunningChanged: if (running) root.started++""")
sample = sample.replace("onExited: code => {", """onExited: code => {
                    root.finished++""")
with tempfile.TemporaryDirectory() as tmp:
    home = Path(tmp)
    # Use an absolute fixture path so even an unexpected PATH cannot capture a screen.
    capture = home / "fake-grim"
    capture.write_text(r"""#!/bin/bash
[[ "$*" == "-o panel 'one' -t ppm -" ]] || exit 2
echo sample >> "$HOME/calls"
case $(wc -l < "$HOME/calls") in
  1) sleep .35; printf 'P6\n1 1\n255\n\0\0\0' ;;
  2) printf 'P6\n1 1\n255\n\377\377\377' ;;
  3) printf 'P6\n1 1\n255\n\0\0\0'; exit 1 ;;
  4) sleep .2; printf 'P6\n1 1\n255\n\0\0\0' ;;
  5) printf 'P6\n1 1\n255\n\0\0\0' ;;
  *) exit 3 ;;
esac
""")
    capture.chmod(0o700)
    assert sample.count("grim -o") == 1
    sample = sample.replace("grim -o", str(capture) + " -o")
    (home / "shell.qml").write_text("""import QtQuick
import Quickshell
import Quickshell.Io
ShellRoot {
    id: root
    property bool active: true
    property int started: 0
    property int finished: 0
    property int writes: 0
    property real last: -1
    signal rawEvent(var event)
    function getMonitorForScreen(screen) { return root }
    function setBrightnessMultiplier(value) { writes++; last = value }
""" + sample + """
    function check(ok, why) { if (!ok) throw Error(why) }
    function burst() {
        for (let i=0; i<50; ++i) rawEvent({name:"windowtitlev2"})
    }
    Timer {
        interval: 25; running: true; repeat: true
        property int step: 0
        onTriggered: {
            if (step===0) { root.burst(); ++step }
            else if (step===1 && root.started===1) { root.burst(); ++step }
            else if (step===2 && root.finished===2) {
                root.check(root.writes===1 && root.last===root.brightnessMultiplierForLightness(100), "stale result")
                root.burst(); ++step
            } else if (step===3 && root.finished===3) {
                root.check(root.writes===1, "failed capture applied")
                root.burst(); ++step
            } else if (step===4 && root.started===4) {
                root.active=false; root.burst(); ++step
            } else if (step===5 && root.finished===4) {
                root.check(root.writes===1, "disabled capture applied")
                root.active=true; root.burst(); ++step
            } else if (step===6 && root.finished===5) {
                root.check(root.writes===2 && root.last===root.brightnessMultiplierForLightness(0), "black sample")
                console.log("SAMPLES_OK")
                Qt.quit()
            }
        }
    }
    Timer { running: true; interval: 6000; onTriggered: {
        console.log("stalled", root.started, root.finished, root.writes); Qt.quit()
    } }
}
""")
    env = dict(HOME=tmp, XDG_RUNTIME_DIR=tmp, PATH=os.environ["PATH"], QT_QPA_PLATFORM="offscreen",
               LANG="C.UTF-8", DBUS_SESSION_BUS_ADDRESS="unix:path=" + tmp + "/unused")
    run = subprocess.run(["qs", "-p", tmp], env=env, capture_output=True, text=True, timeout=10)
    logs = run.stdout + run.stderr
    assert run.returncode == 0 and "SAMPLES_OK" in logs and "Error:" not in logs, logs[-1600:]
    assert (home / "calls").read_text().splitlines() == ["sample"] * 5
    print("PASS coalesced captures, quoted output, failed pipeline, disable/re-enable and black/white pixels")
