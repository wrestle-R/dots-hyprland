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
    property bool screenLocked: false
    property bool mediaControlsOpen: true
    component Player: QtObject {
        property string trackTitle: " radio "
        property string trackArtUrl: ""
        property real position: 5
        property real length: 180
    }
    Player { id: radio }
    Player { id: app; trackTitle: "Other" }
    Player { id: proxy; trackTitle: "RADIO"; trackArtUrl: "art" }
    Player { id: empty; trackTitle: "  " }
    property var realPlayers: [empty,radio,app,proxy]
"""
code += section("ii/mediaControls/MediaControls.qml", "    readonly property bool showPanel", "    readonly property real osdWidth").replace("GlobalStates.", "root.")
code += section("ii/mediaControls/MediaControls.qml", "    property var visualizerPoints", "    Process {")
code += section("common/widgets/WaveVisualizer.qml", "    function trace(", "    anchors.fill")
code += """
    Component.onCompleted: {
        function expect(players) {
            if (meaningfulPlayers.length !== players.length || players.some((p,i)=>p!==meaningfulPlayers[i]))
                throw Error("changed player grouping")
        }
        expect([proxy, app])
        const index = tracks
        for (let i=0; i<200; ++i) {
            proxy.position = 5 + i%5
            expect(i%5 <= 2 ? [proxy,app] : [radio,app,proxy])
            if (tracks !== index) throw Error("rebuilt title index")
        }
        proxy.position = 5
        proxy.trackArtUrl = ""
        expect([radio,app])
        proxy.length = 183
        expect([radio,app,proxy])
        screenLocked = true
        expect([])
        proxy.length = 180
        proxy.trackTitle = "Other"
        screenLocked = false
        expect([radio,app])
        proxy.trackArtUrl = "art"
        expect([radio,proxy])
        mediaControlsOpen = false
        expect([])
        realPlayers = [proxy,empty]
        mediaControlsOpen = true
        expect([proxy])
        console.log("PLAYERS_OK 200 position updates, art, duration, title, lock and reopen")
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
    if result.returncode or "PLAYERS_OK" not in logs or "VISUALIZER_OK" not in logs or "Error:" in logs:
        raise RuntimeError(logs)
    print(logs.strip())
