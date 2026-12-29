"""Compare Qt search ranking and first-query timing against the original accent check or a Git revision."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parents[1]
path = "dots/.config/quickshell/ii/modules/common/functions/fuzzysort.js"
data = (root / "dots/.config/hypr/hyprland/scripts/fuzzel-emoji.sh").read_text().split("\n### DATA ###\n", 1)[1]
emoji = [line.strip() for line in data.splitlines() if line.strip()]
with tempfile.TemporaryDirectory() as td:
    folder = Path(td)
    current = (root / path).read_text()
    if len(sys.argv) > 1:
        original = subprocess.check_output(["git", "show", sys.argv[1] + ":" + path], cwd=root, text=True)
    else:
        original = current.replace("needsNormalization.test(str)", r"/[^\x00-\x7f]/.test(str)")
        assert original != current
    (folder / "before.js").write_text(original)
    (folder / "after.js").write_text(current)
    (folder / "check.qml").write_text("""import QtQuick
import "before.js" as Old
import "after.js" as New
Item {
    function prepare(engine, rows) { return rows.map(row => engine.prepare(row)) }
    function run(engine, rows) { return engine.go("h", prepare(engine, rows)).length }
    function result(engine, rows, query, limit) {
        const found = engine.go(query, rows, {limit:limit, all:true})
        return JSON.stringify([found.total, found.map(row => [row.target,row.score,row.indexes])])
    }
    function bench(rows) {
        const samples = [[], []]
        for (let pair=0; pair<12; ++pair) {
            for (const i of [pair%2,1-pair%2]) {
                const start = Date.now()
                for (let pass=0; pass<2; ++pass) run(i ? New : Old, rows)
                if (pair) samples[i].push((Date.now()-start)/2)
            }
        }
        console.log("MEDIAN_MS", samples.map(list => list.sort((a,b) => a-b)[5]))
    }
    Component.onCompleted: {
        const emoji = """ + json.dumps(emoji) + """
        const mixed = emoji.concat(["İstanbul", "東京🍓", "हिन्दी", "café", "café", "AbcÉdîteur",
            "Ångström", "Ångström 日本語", "oﬃce", "ガ", "🧑‍💻Code", "ひらがな", "áb", "Ⅷ", "éXÖ", "Åβa"])
        for (const text of mixed)
            if (Old.remove_accents(text) !== New.remove_accents(text)) throw Error("normalization: "+text)
        const a = prepare(Old, mixed), b = prepare(New, mixed)
        let checks=0
        for (const query of ["h","he","heart","a","smile","face smile","🏳️","क","東京","i","an","é","café","café",
                "éx","ø","o","c","e","Å","Åβ","が","ガ","ガ","ひ","💻","1","ab","ha","tea", "👩‍💻","h"]) {
            for (const n of [1, 15, 5000]) {
                if (result(Old,a,query,n) !== result(New,b,query,n)) throw Error("different rankings for "+query)
                ++checks
            }
        }
        bench(emoji)
        console.log("PREP_OK",checks,emoji.length)
        Qt.callLater(Qt.quit)
    }
}
""")
    proc = subprocess.run(["qml6", "-platform", "offscreen", folder / "check.qml"], capture_output=True,
                          text=True, env=dict(os.environ, HOME=td, QT_FORCE_STDERR_LOGGING="1"), timeout=35)
    logs = proc.stdout + proc.stderr
    assert proc.returncode == 0 and "PREP_OK" in logs and "Error:" not in logs, logs[-1500:]
    print(logs.strip())
