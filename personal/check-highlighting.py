"""Replay the launcher's HTML highlighter in Qt without clipboard access."""
import os
from pathlib import Path
import subprocess
import tempfile


shell = Path(__file__).resolve().parents[1] / "dots/.config/quickshell/ii"
item = (shell / "modules/ii/overview/SearchItem.qml").read_text()
highlight = item[item.index("    function highlightContent"):item.index("    property string displayContent")]
utils = (shell / "modules/common/functions/StringUtils.qml").read_text()
start = utils.index("    function escapeHtml(")
escape = utils[start:utils.index("\n    }", start) + 6]
with tempfile.TemporaryDirectory() as td:
    qml = Path(td) / "check.qml"
    qml.write_text("""import QtQuick
Item {
    id: root
    property string fontType: "main"
    readonly property string highlightPrefix: "<u><font color='blue'>"
    readonly property string highlightSuffix: "</font></u>"
    function oldEscape(str) {
        if (typeof str !== "string") return str
        return str.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
                  .replace(/"/g, '&quot;').replace(/'/g, '&#39;')
    }
""" + escape + highlight.replace("StringUtils.", "root.") +
        highlight.replace("StringUtils.escapeHtml", "root.oldEscape").replace("highlightContent", "original") + """
    function bench(rows, needle) {
        const samples = [[],[]]
        for (let pair = 0; pair < 9; ++pair) {
            for (const n of [pair%2,1-pair%2]) {
                const fn = n ? highlightContent : original
                const t = Date.now()
                for (let i=0; i<500; ++i) for (const s of rows) fn(s,needle)
                samples[n].push(Date.now()-t)
            }
        }
        console.log("Median ms for",rows.length*500,"labels",samples.map(r=>r.sort((a,b)=>a-b)[4]))
    }
    Timer { running:true; interval:4000; onTriggered: Qt.quit() }
    Component.onCompleted: {
        const labels = ["Calculator","Calendar","Code Editor","Camera","Chromium","Color Picker","Chat","Character Map"]
        const mixed = labels.concat(["A&B", "&lt;&gt;", "a<b>c", "'test'", "a\\\"b", "Éditor", "🇮🇳 भारत", "東 京", "", "a<>b".repeat(80)])
        let count = 0
        for (const font of ["main","monospace"]) {
            fontType=font
            for (const s of mixed) for (const q of ["", "C", "ca", "aa", "b", "&", ">", "'", "🇮🇳", s]) {
                if (highlightContent(s,q) !== original(s,q)) throw Error("escaped markup changed")
                ++count
            }
        }
        fontType="main"
        bench(labels, "ca")
        bench(["<b>Hello</b>", "a&b", "<tag>".repeat(50)], "a")
        console.log("HIGHLIGHT_OK",count)
        Qt.callLater(Qt.quit)
    }
}
""")
    p = subprocess.run(["qml6", "-platform", "offscreen", qml], timeout=25, capture_output=True,
                       text=True, env=dict(os.environ, HOME=td, QT_FORCE_STDERR_LOGGING="1"))
    logs = p.stdout + p.stderr
    assert p.returncode == 0 and "HIGHLIGHT_OK" in logs and "Error:" not in logs, logs[-1400:]
    print(logs.strip())
