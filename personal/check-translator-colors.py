"""Exercise the overlay sampler with local fixtures and no translation service."""
import json
import os
from pathlib import Path
import subprocess
import tempfile

shell = Path(__file__).resolve().parents[1] / "dots/.config/quickshell/ii"
source = (shell / "modules/ii/screenTranslator/ScreenTextOverlay.qml").read_text()
block = source[source.index("    property var sampledColors"):source.index("    property real windowWidth")]
helper = shell / "scripts/images/text-color-venv.sh"
venv = os.environ.get("ILLOGICAL_IMPULSE_VIRTUAL_ENV", str(Path.home()/".local/state/quickshell/.venv"))

with tempfile.TemporaryDirectory() as tmp:
    folder = Path(tmp)
    # The real screenshot path has no extension. Each block has a white stripe.
    frame = folder / "panel 'one'"
    row = b"".join(color*4 + b"\xff"*6 + color*4 for color in
                   [b"\xff\0\0", b"\0\xff\0", b"\0\0\xff"])
    frame.write_bytes(b"P6\n30 10\n255\n"+row*10)
    worker = folder / "sampler"
    worker.write_text("""#!/bin/sh
echo run >> "$HOME/runs"
tee -a "$HOME/input" | "$HELPER" "$@"
""")
    worker.chmod(0o700)
    (folder / "shell.qml").write_text("""pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import Quickshell.Io
ShellRoot {
    id: root
    property string textColorDetectionScriptPath: Quickshell.env("WORKER")
    property string screenshotPath: Quickshell.env("FRAME")
    property bool loading: true
    property var translation: ({})
    property var translationKeys: ["first", "skip", "last", "offscreen"]
    property var visionParagraphs: translationKeys.map((text,i) => ({
        text, boundingBox:{vertices:[i===0 ? {} : {x:i*10,y:0},{x:i*10+10},{},{y:10}]}
    }))
    function translate(s) { return translation[s] ?? s }
""" + block + """
    Component.onCompleted: root.applyTranslations(translationKeys.map(t=>({translatedText:t})))
    Timer {
        running:true; interval:40; repeat:true
        property int step:0
        onTriggered: {
            if (step===0) {
                if (sampler.active) throw Error("unchanged text should not launch")
                root.applyTranslations(["new", "skip", "other", "outside"].map(t=>({translatedText:t})))
                ++step
            } else if (root.sampledColors.length) {
                const [first,skip,last,outside] = root.sampledColors
                if (first.background!=="#ff0000" || first.text!=="#ffffff" ||
                    last.background!=="#0000ff" || skip!==null || outside!==null)
                    throw Error("incorrect overlay colors or paragraph order")
                console.log("BATCH_OK")
                Qt.quit()
            }
        }
    }
    Timer { running:true; interval:7000; onTriggered:Qt.quit() }
}
""")
    env = dict(HOME=tmp, XDG_RUNTIME_DIR=tmp, PATH=os.environ["PATH"], QT_QPA_PLATFORM="offscreen",
               DBUS_SESSION_BUS_ADDRESS=f"unix:path={tmp}/unused", WORKER=str(worker), HELPER=str(helper),
               FRAME=str(frame), ILLOGICAL_IMPULSE_VIRTUAL_ENV=venv)
    result = subprocess.run(["qs", "-p", tmp], env=env, capture_output=True, text=True, timeout=12)
    log = result.stdout + result.stderr
    assert result.returncode == 0 and "BATCH_OK" in log and "Error:" not in log, log[-1600:]
    assert (folder/"runs").read_text().splitlines() == ["run"]
    assert json.loads((folder/"input").read_text()) == [[0,0,10,10], None, [20,0,10,10], [30,0,10,10]]
    print("PASS one local worker, unchanged and off-screen rows, zero coordinates, geometry-only input")
