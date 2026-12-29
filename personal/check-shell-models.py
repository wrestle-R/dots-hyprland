"""Exercise the production list functions and media timers with synthetic Qt data."""
import os
from pathlib import Path
import subprocess
import tempfile

Q = Path(__file__).resolve().parents[1] / "dots/.config/quickshell/ii"


def part(path, start, stop):
    text = (Q / path).read_text()
    return text[text.index(start):text.index(stop, text.index(start))]


def check():
    source = """import QtQuick
Item {
    id: root
    property bool screenLocked: false
    property var activePlayer: first
    property bool isPlaying: activePlayer.playing
    property var player: first
    component FakePlayer: QtObject {
        property bool playing: true
        property int ticks: 0
        function positionChanged() { ticks++ }
    }
    FakePlayer {id: first}
    FakePlayer {id: second}
"""
    for widget, name in (("modules/ii/bar/Media.qml", "horizontal"),
                         ("modules/ii/verticalBar/VerticalMedia.qml", "vertical")):
        code = part(widget, "    property bool progressTracked", "    Component.onDestruction: trackProgress(false)")
        source += "    Item { id: " + name + "\n" + code.replace("MprisController.", "root.") + "    }\n"
    source += part("services/HyprlandKeybinds.qml", "    function containsNon", "    Connections")
    source += part("services/Audio.qml", "    function groupAudio", "    readonly property var groupedNodes")
    source += part("services/BluetoothStatus.qml", "    function sortFunction", "    readonly property var groups")
    source += part("services/MprisController.qml", "property int progressViews:", "property bool __reverse")
    source += part("modules/ii/mediaControls/PlayerControl.qml", "    Timer { // Force", "    onArtFilePathChanged")
    source = source.replace("GlobalStates", "root")
    source = source.replace("Config.options.resources.updateInterval", "100").replace("MprisController.", "root.")
    source = source.replace("root.player?.playbackState == MprisPlaybackState.Playing", "root.player.playing")
    source += """
    function assert(ok, message) { if (!ok) throw Error(message) }
    Component.onCompleted: {
        const rows = [
            {description:"A: Repeat", key:"3"}, {description:"B: Show", key:"K"},
            {description:"A: Keep", key:"1"}, {description:"B: Hide", key:"Right"},
            {description:"A: Mouse", key:"mouse:272"}, {description:"", key:"N"},
            {description:"Misc", key:"Left"}, {description:"[+]: Special", key:"Q"},
            {description:"__proto__: Edge", key:"P"}
        ]
        const groups = groupBindings(rows)
        assert(groups.map(g => g.name).join("|") === "A|B|[+]|__proto__|", "category order")
        assert(groups[0].bindings.map(b => b.key).join(",") === "1,mouse:272", "repeated keys")
        assert(groups[1].bindings.length === 1 && groups[4].bindings[0] === rows[6], "uncategorized")
        assert(groupAudio(undefined).outputs.length === 0, "PipeWire starting")
        assert(groupAudio([null, {audio:true, isSink:true}]).outputs.length === 1, "removed node")
        const nodes = Array.from({length:96}, (_, i) => ({
            audio: i % 5 !== 0, isSink: i % 2 === 0, isStream: i % 4 < 2,
            name: "speaker" + i, connected: i % 3 === 0, paired: i % 2 === 0
        }))
        const audio = groupAudio(nodes)
        const compare = (items, expected) => items.length === expected.length && items.every((v,i) => v === expected[i])
        for (const [key, sink, stream] of [["outputApps",true,true],["inputApps",false,true],
                                          ["outputs",true,false],["inputs",false,false]]) {
            assert(compare(audio[key], nodes.filter(n => n.audio && n.isSink === sink && n.isStream === stream)), key)
        }
        const bt = groupDevices(nodes)
        assert(compare(bt.connected, nodes.filter(d => d.connected)), "connected")
        assert(compare(bt.paired, nodes.filter(d => !d.connected && d.paired)), "paired")
        assert(compare(bt.other, nodes.filter(d => !d.connected && !d.paired)), "unpaired")
        assert(sortFunction({name:"AA-BB-CC-DD-EE-FF"}, {name:"Buds"}) > 0, "friendly names first")
    }
    Timer {
        interval: 350; running: true; repeat: true
        property int step: 0
        property int ticks: 0
        onTriggered: {
            switch (++step) {
            case 1:
                root.assert(root.progressViews === 2, "two visible bars")
                root.assert(first.ticks >= 2 && first.ticks <= 4, "duplicate position updates")
                root.player = second
                break
            case 2:
                root.assert(second.ticks > 0, "other popup player")
                first.playing = false
                ticks = first.ticks
                break
            case 3:
                root.assert(first.ticks === ticks, "paused bar")
                root.activePlayer = second
                horizontal.visible = false
                root.assert(root.progressViews === 1, "one visible bar")
                vertical.visible = false
                root.assert(root.progressViews === 0, "all bars hidden")
                ticks = second.ticks
                break
            case 4:
                root.assert(second.ticks > ticks, "popup without bar")
                root.player = first
                ticks = second.ticks
                break
            case 5:
                root.assert(second.ticks === ticks, "hidden media still ticking")
                horizontal.visible = true
                ticks = second.ticks
                break
            case 6:
                root.assert(second.ticks > ticks && root.progressViews === 1, "visible again")
                root.screenLocked = true
                ticks = second.ticks
                break
            case 7:
                root.assert(second.ticks === ticks, "bar ticked behind lock screen")
                root.screenLocked = false
                root.assert(second.ticks === ticks+1, "unlock did not refresh position")
                break
            case 8:
                root.assert(second.ticks > ticks+1, "progress did not resume")
                console.log("MODELS_OK")
                Qt.quit()
            }
        }
    }
}
"""
    with tempfile.TemporaryDirectory() as temp:
        entry = Path(temp) / "test.qml"
        entry.write_text(source)
        result = subprocess.run(["qml6", "-platform", "offscreen", str(entry)], timeout=5,
                                text=True, capture_output=True, env=dict(os.environ, QT_FORCE_STDERR_LOGGING="1"))
        logs = result.stdout + result.stderr
        if result.returncode or "MODELS_OK" not in logs or "Error:" in logs or "Binding loop" in logs:
            raise RuntimeError(logs)
    print("PASS shortcut groups, Bluetooth, audio and shared position timer")


if __name__ == "__main__":
    check()
