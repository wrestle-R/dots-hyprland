"""Exercise the placement process and color requests without changing a wallpaper."""
from pathlib import Path
import os
import subprocess
import tempfile

shell = Path(__file__).resolve().parents[1]/'dots/.config/quickshell/ii'
source = (shell/'modules/ii/background/widgets/AbstractBackgroundWidget.qml').read_text()
block = source[source.index('    property bool sampledColorReady'):]
block = block.replace('Quickshell.shellPath("scripts/images/least-busy-region-venv.sh")','Quickshell.env("FAKE")')
block = block.replace('Config.ready', 'root.ready').replace('target: Config', 'target: root')
with tempfile.TemporaryDirectory() as tmp:
    folder = Path(tmp)
    fake = folder/'placement'
    fake.write_text("""#!/bin/bash
case "$*" in
    *--placement-only*) echo placement >> "$HOME/log"; echo '{"center_x":44,"center_y":54}' ;;
    *) echo color >> "$HOME/log"; echo '{"center_x":44,"center_y":54,"dominant_color":"#112233"}' ;;
esac
""")
    fake.chmod(0o700)
    (folder/'shell.qml').write_text("""import QtQuick
import Quickshell
import Quickshell.Io
ShellRoot {
    id: root
    property bool ready: false
    property string wallpaperPath: "example"
    property string placementStrategy: "free"
    property string dominantColor: "unset"
    property bool needsColText: false
    property int width: 8
    property int height: 8
    property int scaledScreenWidth: 1920
    property int scaledScreenHeight: 1080
    property real wallpaperScale: 1
    property real targetX: 0
    property real targetY: 0
    Component.onCompleted: ready = true
    Timer {
        running:true; repeat:true; interval:300
        property int step:0
        onTriggered: {
            if (step===0) root.placementStrategy="leastBusy"
            if (step===1) {
                if (root.targetX!==40 || root.targetY!==50 || root.dominantColor!=="unset")
                    throw Error("placement mismatch")
                root.needsColText=true
            }
            if (step===2) {
                if (!root.sampledColorReady || root.dominantColor!=="#112233") throw Error("missing color")
                root.needsColText=false
            }
            if (step===3) root.needsColText=true
            if (step===4) root.wallpaperPath="replacement"
            if (step===5) { console.log("PLACEMENT_OK"); Qt.quit() }
            ++step
        }
    }
}
""".rsplit('}',1)[0] + block)
    env=dict(HOME=tmp,PATH='/usr/bin',XDG_RUNTIME_DIR=tmp,DBUS_SESSION_BUS_ADDRESS=f'unix:path={tmp}/unused',
             QT_QPA_PLATFORM='offscreen',FAKE=str(fake))
    result=subprocess.run(['qs','-p',tmp],env=env,text=True,capture_output=True,timeout=8)
    logs=result.stdout+result.stderr
    assert result.returncode==0 and 'PLACEMENT_OK' in logs and 'Error:' not in logs, logs[-1400:]
    assert (folder/'log').read_text().splitlines()==['placement','color','color']
    print('PASS free, auto, color on demand, style reuse and wallpaper replacement')
