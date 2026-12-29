"""Exercise the actual slider, wave and loading indicator in an offscreen window."""
import shutil
from pathlib import Path
import subprocess
import tempfile

import config


def check(home):
    staged = config.stage(home / "cfg") / "quickshell/ii/modules/common/widgets"
    shell = home / "ii"
    common = shell / "modules/common"
    widgets = common / "widgets"
    widgets.mkdir(parents=True)
    # Keep the controls and shape renderer, stub the desktop theme and tooltip backend.
    for name in ["WavyLine", "StyledSlider", "StyledProgressBar", "MaterialShape", "MaterialLoadingIndicator"]:
        src = staged / (name + ".qml")
        (widgets / src.name).write_text(src.read_text().replace("import qs.services", "")
                                       .replace("import qs.modules.common.functions", ""))
    shutil.copytree(staged / "shapes", widgets / "shapes")
    (widgets / "StyledToolTip.qml").write_text("import QtQuick\nText { property bool extraVisibleCondition }")
    (common / "Appearance.qml").write_text("""pragma Singleton
import QtQuick
QtObject {
    property var colors: ({colPrimary:'red',colPrimaryContainer:'blue',colOnPrimaryContainer:'red',colSecondaryContainer:'blue'})
    property var m3colors: ({m3onPrimary:'red',m3onSecondaryContainer:'blue',m3secondaryContainer:'blue'})
    property var rounding: ({full:99,unsharpen:1})
    property var font: ({family:{numbers:'sans'},variableAxes:{numbers:{}}})
    property var animationCurves: ({standard:[.4,0,.2,1,1,1]})
    property Component number: Component { NumberAnimation { duration: 40 } }
    property Component tint: Component { ColorAnimation { duration: 40 } }
    property var animation: ({elementMoveFast:{numberAnimation:number,colorAnimation:tint,velocity:80},
                              elementMoveEnter:{numberAnimation:number}})
}
""")
    # Count animated frames even if the window manager suppresses rendering.
    wave = shell / "modules/common/widgets/WavyLine.qml"
    wave.write_text(wave.read_text().replace("onTriggered: root.requestPaint()",
        "onTriggered: { root.frames++; root.requestPaint() }").replace("    id: root",
        '    id: root\n    property int frames: 0\n    objectName: "wave"'))
    (shell / "shell.qml").write_text((Path(__file__).parent / "fixtures/widgets.qml").read_text())
    env = dict(HOME=str(home), XDG_RUNTIME_DIR=str(home), PATH="/usr/bin", LANG="C.UTF-8",
               QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software",
               DBUS_SESSION_BUS_ADDRESS="unix:path=" + str(home / "unused"), HYPRLAND_INSTANCE_SIGNATURE="test")
    result = subprocess.run(["qs", "-p", shell], env=env, text=True, capture_output=True, timeout=12)
    logs = result.stdout + result.stderr
    errors = [line for line in logs.splitlines() if any(token in line for token in
              ("Error:", "ERROR", "Binding loop", "Unable to assign", "Cannot assign", "Cannot read"))]
    if result.returncode or errors or "WIDGETS_OK" not in logs:
        raise RuntimeError(errors[-5:] or logs[-1800:])
    print(next(line for line in logs.splitlines() if "WIDGETS_OK" in line))


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        check(Path(folder))
