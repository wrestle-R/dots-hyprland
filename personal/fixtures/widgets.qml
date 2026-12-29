import Quickshell
import QtQuick
import qs.modules.common.widgets

ShellRoot {
    id: root
    function check(value, reason) { if (!value) throw Error(reason); }
    function wave(item) {
        if (item.objectName === "wave") return item;
        for (const child of item.children) {
            const found = wave(child);
            if (found) return found;
        }
        return null;
    }
    Window {
        id: win
        width: 320; height: 180; visible: true
        Item {
            id: panel
            anchors.fill: parent
            MaterialLoadingIndicator { id: spinner }
            StyledSlider { id: slider; width: 300; height: 30; y: 58; value: 0.5 }
            StyledProgressBar { id: bar; width: 300; height: 4; y: 100; wavy: true; value: 0.7 }
        }
    }
    Timer {
        running: true; interval: 270; repeat: true
        property int step: 0
        property int seen: 0
        property real angle: 0
        property int barSeen: 0
        onTriggered: {
            const track = slider.background;
            switch (++step) {
                case 1:
                    root.check(!track.segments && track.leftCount === 1 && track.rightCount === 1, "undivided");
                    slider.dividerValues = [0.25, 0.5, 0.75];
                    break;
                case 2:
                    root.check(track.leftCount === 2 && track.rightCount === 2, "divider at handle");
                    const spans = track.children.filter(o => o.points).map(o => [o.x, o.width]);
                    root.check(JSON.stringify(spans) === "[[0,75],[79,65.5],[155.5,65.5],[225,75]]", "geometry " + JSON.stringify(spans));
                    slider.dividerValues = [];
                    slider.wavy = true;
                    break;
                case 3:
                    root.check(root.wave(slider).frames > 0 && root.wave(bar).frames > 0, "visible waves");
                    root.check(spinner.animating && spinner.continuousRotation > 0, "visible spinner");
                    panel.visible = false;
                    seen = root.wave(slider).frames;
                    barSeen = root.wave(bar).frames;
                    angle = spinner.continuousRotation;
                    break;
                case 4:
                    root.check(root.wave(slider).frames === seen && root.wave(bar).frames === barSeen, "hidden waves");
                    root.check(!spinner.animating && spinner.continuousRotation === angle, "hidden spinner");
                    panel.visible = true;
                    break;
                case 5:
                    root.check(root.wave(slider).frames > seen && root.wave(bar).frames > barSeen && spinner.animating, "resume");
                    win.visible = false;
                    seen = root.wave(slider).frames;
                    break;
                case 6:
                    root.check(root.wave(slider).frames === seen && !spinner.animating, "hidden window");
                    win.visible = true;
                    slider.wavy = false;
                    bar.animateWave = false;
                    spinner.loading = false;
                    barSeen = root.wave(bar).frames;
                    break;
                case 7:
                    root.check(!root.wave(slider) && root.wave(bar).frames === barSeen && !spinner.animating, "paused");
                    console.log("WIDGETS_OK", seen, "visible frames, zero hidden frames");
                    Qt.quit();
            }
        }
    }
    Timer { running: true; interval: 3500; onTriggered: Qt.quit() }
}
