"""Verify Cava frame parsing and every smoothed canvas vertex using synthetic data."""
import os
from pathlib import Path
import subprocess
import tempfile


def section(name, start, end):
    source = Path(__file__).resolve().parents[1] / "dots/.config/quickshell/ii/modules" / name
    code = source.read_text()
    return code[code.index(start):code.index(end, code.index(start))]


code = """import QtQuick
Item {
    id: root
"""
code += section("ii/mediaControls/MediaControls.qml", "    property var visualizerPoints", "    function filterDuplicate")
code += section("common/widgets/WaveVisualizer.qml", "    function trace(", "    anchors.fill")
code += """
    Component.onCompleted: {
        updateVisualizer("24; 43.5;bad;99;");
        const first = visualizerPoints;
        if (JSON.stringify(first) !== "[24,43.5,99]") throw Error("invalid samples");
        updateVisualizer("24; 43.5;bad;99;");
        if (first !== visualizerPoints) throw Error("republished the same frame");
        updateVisualizer("");
        if (visualizerPoints.length) throw Error("did not clear");
        let count = 0;
        for (const n of [2, 3, 7, 50, 200]) {
            const points = Array.from({length:n}, (_, i) => (i * 743 + 9) % 1000);
            updateVisualizer(points.join(";") + ";");
            for (const radius of [0, 1, 2, 3, 10]) {
                let cursor = 0;
                const ctx = {
                    moveTo: (x,y) => { if (x || y !== 120) throw Error("origin"); },
                    lineTo: (x,y) => {
                        let sum = 0;
                        for (let j = -radius; j <= radius; ++j)
                            sum += points[Math.max(0, Math.min(n - 1, cursor + j))];
                        const expected = 120 - sum / (2 * radius + 1) / 1000 * 120;
                        if (x !== cursor * 300 / (n - 1) || y !== expected) throw Error("geometry");
                        ++cursor; ++count;
                    }
                };
                trace(ctx, visualizerPoints, radius, 1000, 300, 120);
                if (cursor !== n) throw Error("missing sample");
            }
        }
        console.log("VISUALIZER_OK", count, "vertices");
        Qt.callLater(Qt.quit);
    }
}
"""
with tempfile.TemporaryDirectory() as directory:
    entry = Path(directory) / "test.qml"
    entry.write_text(code)
    result = subprocess.run(["qml6", "-platform", "offscreen", entry], timeout=6,
                            text=True, capture_output=True, env=dict(os.environ, QT_FORCE_STDERR_LOGGING="1"))
    logs = result.stdout + result.stderr
    if result.returncode or "VISUALIZER_OK" not in logs or "Error:" in logs:
        raise RuntimeError(logs)
    print(logs.strip())
