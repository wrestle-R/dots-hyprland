"""Test the staged clipboard thumbnail with synthetic frames and a fake decoder."""
from pathlib import Path
import os
import subprocess
import tempfile

import config


with tempfile.TemporaryDirectory() as td:
    home = Path(td)
    shell = config.stage(home / "cfg") / "quickshell/ii"
    cache = home / "preview cache's"
    cache.mkdir()
    (home / "frame").write_bytes(b"P6\n1920 1080\n255\n" + b"\x01\x23\x45" * (1920 * 1080))
    fake = home / "fake cliphist"
    fake.write_text("""#!/bin/bash
[[ "$1" == decode ]] || exit 2
IFS=$'\\t' read -r id rest
echo "$id" >> "$HOME/calls"
case "$id" in
    45) sleep .25 ;;
    42) echo incomplete; exit 1 ;;
    41|43|44) ;;
    *) exit 3 ;;
esac
cat "$HOME/frame"
""")
    fake.chmod(0o700)
    d = shell / "modules/common/Directories.qml"
    d.write_text(d.read_text().split("// Cleanup on init")[0] + "}\n")
    p = shell / "modules/common/widgets/CliphistImage.qml"
    code = p.read_text().replace("Directories.cliphistDecode", 'Quickshell.env("TEST_CACHE")')
    code = code.replace("Cliphist.cliphistBinary", 'Quickshell.env("TEST_DECODER")')
    code = code.replace("id: root", "id: root\n    readonly property var preview: image", 1)
    p.write_text(code)
    (cache / "44").touch()
    (shell / "shell.qml").write_text(r"""//@ pragma UseQApplication
import QtQuick
import Quickshell
import qs.modules.common.widgets
ShellRoot {
    id: test
    function check(ok, msg) { if (!ok) throw Error(msg) }
    function row(id) { return id + "\t[[ binary data 6 MiB ppm 1920x1080 ]]" }
    CliphistImage {
        id: thumb
        maxHeight: 140
        maxWidth: 0
        entry: test.row(41)
    }
    Timer {
        running:true; interval:300; repeat:true
        property int step:0
        onTriggered: {
            switch (++step) {
            case 1:
                test.check(thumb.preview.status===Image.Null && !thumb.source, "loaded before layout")
                thumb.maxWidth=600
                break
            case 2:
                if (thumb.preview.status!==Image.Ready) { --step; return }
                test.check(thumb.preview.implicitWidth<=250 && thumb.preview.implicitHeight<=140, "oversized")
                console.log("PREVIEW_SIZE",thumb.preview.implicitWidth,thumb.preview.implicitHeight)
                thumb.entry=test.row(42)
                break
            case 3:
                test.check(thumb.decodeFailed && !thumb.source, "failed decode left previous image")
                thumb.entry=test.row(45)
                change.restart()
                break
            case 4:
                if (thumb.preview.status!==Image.Ready) { --step; return }
                test.check(thumb.source.endsWith("/43") && thumb.preview.status===Image.Ready, "stale decode")
                thumb.entry=test.row(44)
                break
            case 5:
                test.check(thumb.source.endsWith("/44") && thumb.preview.status===Image.Ready, "empty cache")
                thumb.maxWidth=100
                break
            case 6:
                test.check(thumb.preview.implicitWidth<=100 && thumb.preview.status===Image.Ready, "resize")
                thumb.entry=test.row(43)
                break
            case 7:
                test.check(thumb.source.endsWith("/43") && thumb.preview.status===Image.Ready, "cache hit")
                thumb.entry="invalid"
                break
            case 8:
                test.check(!thumb.source && thumb.implicitHeight===0, "invalid dimensions")
                console.log("THUMB_OK")
                Qt.quit()
            }
        }
    }
    Timer { id: change; interval:70; onTriggered: thumb.entry=test.row(43) }
    Timer { running:true; interval:6000; onTriggered: Qt.quit() }
}
""")
    env = dict(HOME=td, PATH=os.environ["PATH"], XDG_RUNTIME_DIR=td, TEST_CACHE=str(cache),
               TEST_DECODER=str(fake), LANG="C.UTF-8", DBUS_SESSION_BUS_ADDRESS=f"unix:path={td}/unused",
               WAYLAND_DISPLAY=os.path.join(os.environ["XDG_RUNTIME_DIR"], os.environ["WAYLAND_DISPLAY"]))
    proc = subprocess.run(["qs", "-p", shell], env=env, capture_output=True, text=True, timeout=10)
    logs = proc.stdout + proc.stderr
    assert proc.returncode == 0 and "THUMB_OK" in logs and not any(
        msg in logs for msg in ["Error:", "Binding loop", "ERROR", "Unable to assign"]), logs[-1600:]
    assert (home / "calls").read_text().splitlines() == ["41", "42", "45", "43", "44"]
    assert sorted(p.name for p in cache.iterdir()) == ["41", "43", "44", "45"]
    print(*[s for s in logs.splitlines() if "PREVIEW_SIZE" in s or "THUMB_OK" in s], sep="\n")
