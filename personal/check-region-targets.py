"""Exercise screenshot geometry and pointer targeting without taking screenshots."""
import os
from pathlib import Path
import subprocess
import tempfile

folder = Path(__file__).resolve().parents[1] / "dots/.config/quickshell/ii/modules/ii/regionSelector"
functions = (folder / "RegionFunctions.qml").read_text()
selector = (folder / "RegionSelection.qml").read_text()
source = """import QtQuick
Item {
    id: root
    property bool enableContentRegions: true
    property bool enableLayerRegions: true
    property bool enableWindowRegions: true
    property var imageRegions: []
    property var windowRegions: []
    property var layerRegions: []
    property real targetedRegionX
    property real targetedRegionY
    property real targetedRegionWidth
    property real targetedRegionHeight
"""
source += selector[selector.index("    function updateTargetedRegion"):selector.index("    property real regionWidth")].replace("RegionFunctions.", "root.")
source += functions[functions.index("    function layerTargets"):functions.rindex("}")]
source += """
    function check(ok, message) { if (!ok) throw Error(message); }
    Component.onCompleted: {
        const windows = [
            {workspace:{id:1}, at:[0,0], size:[100,70], class:"wrong"},
            {workspace:{id:5}, at:[-1720,220], size:[60,90], class:"occluded"},
            {workspace:{id:5}, at:[-1600,220], size:[800,400], class:"tile"},
            {workspace:{id:5}, at:[-1580,230], size:[60,90], floating:true, class:"popup"}
        ];
        layerRegions = layerTargets([{x:-1715, y:230, w:80, h:90, namespace:"layer"},
            {x:-1570, y:235, w:90,h:30,namespace:"ii:bar"}], -1920, 200);
        windowRegions = windowTargets(windows, 5, -1920, 200, layerRegions);
        check(layerRegions.length === 1 && layerRegions[0].at[0] === 205, "layer offset");
        check(windowRegions.map(w => w.class).join(",") === "popup,tile", "order/occlusion");
        imageRegions = [{at:[342,32],size:[3,4]}];
        updateTargetedRegion(343,33);
        check(targetedRegionWidth === 3, "image priority");
        enableContentRegions = false;
        updateTargetedRegion(343,33);
        check(targetedRegionWidth === 60, "floating priority");
        enableWindowRegions = false;
        updateTargetedRegion(343,33);
        check(targetedRegionX === -1, "disabled windows");
        updateTargetedRegion(205,30);
        check(targetedRegionWidth === 80, "layer boundary");
        enableLayerRegions = false;
        updateTargetedRegion(205,30);
        check(targetedRegionX === -1, "disabled layers");
        const points = [Qt.point(12,13), Qt.point(-1,0), Qt.point(7,20)];
        const box = circleBounds(points, 2, 0, 0);
        check(box.x === -3 && box.y === -2 && box.width === 17 && box.height === 24, "circle");
        check(circleBounds([], 1, 4, 8).y === 7, "empty circle");
        const regions = Array.from({length:110}, (_,i) => ({at:[i%17, i%13],size:[i%9,i%7]}));
        for (const a of regions) for (const b of regions)
            check(overlaps(a,b) === (intersectionOverUnion(a,b) > 0), "touching or degenerate");
        console.log("REGIONS_OK", regions.length ** 2, "overlap checks");
        Qt.callLater(Qt.quit);
    }
}
"""
with tempfile.TemporaryDirectory() as temp:
    entry = Path(temp) / "test.qml"
    entry.write_text(source)
    result = subprocess.run(["qml6", "-platform", "offscreen", entry], timeout=6, text=True,
                             capture_output=True, env=dict(os.environ, QT_FORCE_STDERR_LOGGING="1"))
    logs = result.stdout + result.stderr
    if result.returncode or "REGIONS_OK" not in logs or "Error:" in logs:
        raise RuntimeError(logs[-1000:])
    print(logs.strip())
