"""Verify material-code-set-color.sh using isolated synthetic HOME/XDG directories."""
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import tempfile
import time

SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "dots/.config/quickshell/ii/scripts/colors/code/material-code-set-color.sh"
)
KEY = "material-code.primaryColor"
EDITOR_DIRS = (
    "Code",
    "VSCodium",
    "Code - OSS",
    "Code - Insiders",
    "Cursor",
    "Antigravity",
    "Windsurf",
)


def strip_jsonc(text: str) -> str:
    """Strip JSONC comments and trailing commas for validation."""
    out = []
    i = 0
    n = len(text)
    in_str = False
    while i < n:
        ch = text[i]
        if in_str:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 2
                continue
            if ch == '"':
                in_str = False
            i += 1
        elif ch == '"':
            in_str = True
            out.append(ch)
            i += 1
        elif text.startswith("//", i):
            while i < n and text[i] not in "\r\n":
                i += 1
        elif text.startswith("/*", i):
            end = text.find("*/", i + 2)
            assert end != -1, f"unterminated block comment in:\n{text}"
            i = end + 2
        else:
            out.append(ch)
            i += 1
    return re.sub(r",(\s*[}\]])", r"\1", "".join(out))


def parse_jsonc(text: str):
    if text.startswith("\ufeff"):
        text = text[1:]
    return json.loads(strip_jsonc(text))


def make_env(root: Path):
    home = root / "home"
    cfg = root / "xdg_config"
    state = root / "xdg_state"
    home.mkdir(exist_ok=True)
    cfg.mkdir(exist_ok=True)
    state.mkdir(exist_ok=True)
    return {
        "HOME": str(home),
        "XDG_CONFIG_HOME": str(cfg),
        "XDG_STATE_HOME": str(state),
        "PATH": os.environ["PATH"],
    }, cfg, state


def write_color(state: Path, value: str):
    p = state / "quickshell/user/generated/color.txt"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(value, encoding="utf-8")
    return p


def write_settings(cfg: Path, editor: str, content: bytes, mtime_ns: int = 1_700_000_000_000_000_000):
    p = cfg / editor / "User" / "settings.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(content)
    os.utime(p, ns=(mtime_ns, mtime_ns))
    return p


def run_script(env: dict):
    return subprocess.run(
        [str(SCRIPT)],
        env=env,
        capture_output=True,
        text=True,
        timeout=10,
    )


def test_no_settings_fast_exit():
    with tempfile.TemporaryDirectory() as tmp:
        env, _, _ = make_env(Path(tmp))
        # Even without color.txt, exiting cleanly with no editor settings files is fine.
        res = run_script(env)
        assert res.returncode == 0, res.stderr
    print("PASS no editor settings files exits cleanly without touching anything")


def test_updates_and_noop_mtime():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        env, cfg, state = make_env(root)
        write_color(state, "#1a2b3c")

        cases = {
            "Code": (
                b'{\n  "editor.fontSize": 14,\n  "material-code.primaryColor": "#1a2b3c",\n}\n',
                True,  # exact no-op
            ),
            "VSCodium": (
                b'{\n  // keep comment\n  "editor.fontSize": 14, /* inline */\n  "material-code.primaryColor": "#000000",\n}\n',
                False,
            ),
            "Code - OSS": (
                b"{}",
                False,
            ),
            "Code - Insiders": (
                b'{\n  "editor.fontSize": 14 // line comment\n}\n',
                False,
            ),
            "Cursor": (
                b'{\n  "editor.fontSize": 14,\n  // trailing comment\n}\n',
                False,
            ),
            "Antigravity": (
                b'\xef\xbb\xbf{\r\n    "workbench.colorTheme": "Default Dark",\r\n    "nested": {\r\n        "material-code.primaryColor": "#999999"\r\n    },\r\n}\r\n',
                False,
            ),
            "Windsurf": (
                b'{"a": 1,}',
                False,
            ),
        }

        old_mtime = 1_700_000_000_123_456_789
        paths = {}
        stats_before = {}
        for editor, (content, _) in cases.items():
            p = write_settings(cfg, editor, content, mtime_ns=old_mtime)
            paths[editor] = p
            stats_before[editor] = p.stat()

        res = run_script(env)
        assert res.returncode == 0, res.stderr

        # Code: exact no-op (mtime, inode, bytes unchanged)
        code_stat = paths["Code"].stat()
        assert code_stat.st_mtime_ns == stats_before["Code"].st_mtime_ns
        assert code_stat.st_ino == stats_before["Code"].st_ino
        assert paths["Code"].read_bytes() == cases["Code"][0]

        # VSCodium: updated in place, comments and trailing comma preserved
        vsc = paths["VSCodium"].read_text(encoding="utf-8")
        assert "// keep comment" in vsc and "/* inline */" in vsc
        assert vsc.endswith(',\n}\n')
        assert parse_jsonc(vsc)[KEY] == "#1a2b3c"

        # Code - OSS: empty object handled cleanly
        oss = paths["Code - OSS"].read_text(encoding="utf-8")
        assert parse_jsonc(oss) == {KEY: "#1a2b3c"}

        # Code - Insiders: missing comma added before line comment
        ins = paths["Code - Insiders"].read_text(encoding="utf-8")
        assert '"editor.fontSize": 14, // line comment' in ins
        assert parse_jsonc(ins) == {"editor.fontSize": 14, KEY: "#1a2b3c"}

        # Cursor: trailing comma preserved without double comma
        cur = paths["Cursor"].read_text(encoding="utf-8")
        assert ",," not in cur
        assert "// trailing comment" in cur
        assert cur.endswith(',\n}\n')
        assert parse_jsonc(cur) == {"editor.fontSize": 14, KEY: "#1a2b3c"}

        # Antigravity: BOM, CRLF, 4-space indent, and nested key preserved
        ag_raw = paths["Antigravity"].read_bytes()
        assert ag_raw.startswith(b"\xef\xbb\xbf")
        assert b"\r\n" in ag_raw and b"\n" not in ag_raw.replace(b"\r\n", b"")
        ag_data = parse_jsonc(ag_raw.decode("utf-8"))
        assert ag_data["nested"][KEY] == "#999999"
        assert ag_data[KEY] == "#1a2b3c"
        assert f'    "{KEY}": "#1a2b3c",' in ag_raw.decode("utf-8")

        # Windsurf: single-line object with trailing comma updated cleanly
        ws = paths["Windsurf"].read_text(encoding="utf-8")
        assert ",," not in ws
        assert ws == '{"a": 1, "material-code.primaryColor": "#1a2b3c",}'
        assert parse_jsonc(ws) == {"a": 1, KEY: "#1a2b3c"}

        # Second run: EVERY file is an exact no-op (mtime and inode unchanged)
        stats_after_first = {e: p.stat() for e, p in paths.items()}
        time.sleep(0.02)
        res2 = run_script(env)
        assert res2.returncode == 0, res2.stderr
        for editor, p in paths.items():
            st = p.stat()
            assert st.st_mtime_ns == stats_after_first[editor].st_mtime_ns, f"{editor} mtime changed on no-op"
            assert st.st_ino == stats_after_first[editor].st_ino, f"{editor} inode changed on no-op"

        # Third run with trailing newline in color.txt -> still exact no-op
        write_color(state, "#1a2b3c\n")
        res3 = run_script(env)
        assert res3.returncode == 0, res3.stderr
        for editor, p in paths.items():
            st = p.stat()
            assert st.st_mtime_ns == stats_after_first[editor].st_mtime_ns, f"{editor} mtime changed on newline no-op"

    print("PASS updates, comments, trailing commas, empty object, BOM/CRLF, nested key, and exact no-op mtime/inode")


def test_escaped_keys_comments_and_edge_cases():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        env, cfg, state = make_env(root)
        write_color(state, "#abcdef")

        # Key appears only in comments and a string value -> should add top-level key
        c1 = (
            b'{\n'
            b'  // "material-code.primaryColor": "#000000"\n'
            b'  /* "material-code.primaryColor": "#111111" */\n'
            b'  "note": "material-code.primaryColor",\n'
            b'  "arr": [1, 2,],\n'
            b'}\n'
        )
        p1 = write_settings(cfg, "Code", c1)

        # Escaped key with identical escaped value -> exact no-op
        c2 = b'{\n  "material-code\\u002eprimaryColor": "\\u0023abcdef"\n}\n'
        p2 = write_settings(cfg, "VSCodium", c2, mtime_ns=1_700_000_000_555_555_555)
        st2 = p2.stat()

        # Empty object with comment inside
        c3 = b'{\n  // empty for now\n}\n'
        p3 = write_settings(cfg, "Cursor", c3)

        # Symlink target preserved (not replaced with a regular file)
        real_target = root / "real-settings.json"
        real_target.write_bytes(b'{"a": 1}\n')
        link_path = cfg / "Windsurf" / "User" / "settings.json"
        link_path.parent.mkdir(parents=True, exist_ok=True)
        link_path.symlink_to(real_target)

        # Tab indentation and footer comment after closing brace
        c5 = b'{\n\t"tabbed": true\n} // footer\n'
        p5 = write_settings(cfg, "Antigravity", c5)

        res = run_script(env)
        assert res.returncode == 0, res.stderr

        t1 = p1.read_text(encoding="utf-8")
        assert '// "material-code.primaryColor": "#000000"' in t1
        assert '/* "material-code.primaryColor": "#111111" */' in t1
        assert parse_jsonc(t1)[KEY] == "#abcdef"

        assert p2.stat().st_mtime_ns == st2.st_mtime_ns
        assert p2.read_bytes() == c2

        t3 = p3.read_text(encoding="utf-8")
        assert "// empty for now" in t3
        assert parse_jsonc(t3) == {KEY: "#abcdef"}

        assert link_path.is_symlink()
        assert parse_jsonc(real_target.read_text(encoding="utf-8")) == {"a": 1, KEY: "#abcdef"}

        t5 = p5.read_text(encoding="utf-8")
        assert '\t"material-code.primaryColor": "#abcdef"' in t5
        assert "} // footer\n" in t5
        assert parse_jsonc(t5) == {"tabbed": True, KEY: "#abcdef"}

        # Multi-line nested object as last property preserves its indent for the new key
        c6 = b'{\n  "nested": {\n    "deep": 1\n  }\n}\n'
        p6 = write_settings(cfg, "Code - OSS", c6)
        # Object with empty-object inline comment
        c7 = b'{ /* c */ }\n'
        p7 = write_settings(cfg, "Code - Insiders", c7)
        res2 = run_script(env)
        assert res2.returncode == 0, res2.stderr
        t6 = p6.read_text(encoding="utf-8")
        assert '  "material-code.primaryColor": "#abcdef"' in t6
        assert parse_jsonc(t6) == {"nested": {"deep": 1}, KEY: "#abcdef"}
        t7 = p7.read_text(encoding="utf-8")
        assert "/* c */" in t7
        assert parse_jsonc(t7) == {KEY: "#abcdef"}

        # Block comment containing an indented quoted string before the last property
        c8 = b'{\n  /*\n      "fake": true\n  */\n  "real": 1\n}\n'
        p8 = write_settings(cfg, "Code - OSS", c8)
        res3 = run_script(env)
        assert res3.returncode == 0, res3.stderr
        t8 = p8.read_text(encoding="utf-8")
        assert '\n  "material-code.primaryColor": "#abcdef"\n' in t8
        assert parse_jsonc(t8) == {"real": 1, KEY: "#abcdef"}

    print("PASS escaped keys/values, comment lookalikes, symlinks, tabs, nested last value, inline comment empty object")


def test_unsafe_and_ambiguous_inputs_untouched():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        env, cfg, state = make_env(root)
        write_color(state, "#123456")

        unsafe = {
            "Code": b'{\n  "material-code.primaryColor": "#000000",\n  "material-code.primaryColor": "#111111"\n}\n',  # duplicate key
            "VSCodium": b'{\n  "material-code.primaryColor": 123\n}\n',  # non-string value
            "Code - OSS": b'["not", "an", "object"]\n',  # non-object root
            "Code - Insiders": b'{\n  "broken": /* unclosed comment\n}\n',  # unclosed block comment
            "Cursor": b'{\n  "missing_comma": 1\n  "b": 2\n}\n',  # malformed JSONC
            "Antigravity": b"",  # empty file (no object)
            "Windsurf": b'{\n  "valid": true\n}\n',  # valid control file MUST still update
        }

        before = {}
        paths = {}
        for editor, content in unsafe.items():
            p = write_settings(cfg, editor, content)
            paths[editor] = p
            before[editor] = (content, p.stat().st_mtime_ns)

        res = run_script(env)
        assert res.returncode == 1, "expected non-zero when unsafe files are skipped"

        for editor in EDITOR_DIRS[:-1]:
            content, mtime = before[editor]
            assert paths[editor].read_bytes() == content, f"{editor} was modified!"
            assert paths[editor].stat().st_mtime_ns == mtime, f"{editor} mtime changed!"

        # Valid file in the same batch must still have been updated.
        assert parse_jsonc(paths["Windsurf"].read_text(encoding="utf-8")) == {"valid": True, KEY: "#123456"}

        # Duplicate escaped key also rejected
        dup = write_settings(
            cfg,
            "Code",
            b'{\n  "material-code.primaryColor": "#111111",\n  "material-code\\u002eprimaryColor": "#222222"\n}\n',
        )
        dup_before = (dup.read_bytes(), dup.stat().st_mtime_ns)
        # Missing/invalid color.txt must leave all files untouched
        write_color(state, "not-a-color")
        ws_before = (paths["Windsurf"].read_bytes(), paths["Windsurf"].stat().st_mtime_ns)
        res_bad = run_script(env)
        assert res_bad.returncode == 1
        assert paths["Windsurf"].read_bytes() == ws_before[0]
        assert paths["Windsurf"].stat().st_mtime_ns == ws_before[1]

        # Empty color.txt
        write_color(state, "   \n")
        res_empty = run_script(env)
        assert res_empty.returncode == 1
        assert paths["Windsurf"].read_bytes() == ws_before[0]

        # Unreadable/missing color.txt
        (state / "quickshell/user/generated/color.txt").unlink()
        res_missing = run_script(env)
        assert res_missing.returncode == 1
        assert paths["Windsurf"].read_bytes() == ws_before[0]

        # Restore valid color and verify escaped duplicate stays untouched
        write_color(state, "#654321")
        res_dup = run_script(env)
        assert res_dup.returncode == 1
        assert dup.read_bytes() == dup_before[0]
        assert dup.stat().st_mtime_ns == dup_before[1]

        # Verify malformed UTF-8 is untouched
        bad_utf8 = write_settings(cfg, "Code", b'{\xff\xfe}\n')
        bad_before = (bad_utf8.read_bytes(), bad_utf8.stat().st_mtime_ns)
        res_utf8 = run_script(env)
        assert res_utf8.returncode == 1
        assert bad_utf8.read_bytes() == bad_before[0]
        assert bad_utf8.stat().st_mtime_ns == bad_before[1]

    print("PASS duplicate/non-string/non-object/malformed/empty/invalid-utf8/bad-color files left untouched while valid siblings update")


def test_abrupt_failure_and_permission_safety():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        env, cfg, state = make_env(root)
        write_color(state, "#ff00aa")

        # 1. Read-only target file should not be overwritten or leave temp files
        ro = write_settings(cfg, "Code", b'{\n  "editor.fontSize": 14\n}\n')
        ro_bytes = ro.read_bytes()
        ro_mtime = ro.stat().st_mtime_ns
        ro.chmod(0o444)
        try:
            res = run_script(env)
            assert res.returncode == 1
            assert ro.read_bytes() == ro_bytes
            assert ro.stat().st_mtime_ns == ro_mtime
            leftovers = [p for p in ro.parent.iterdir() if p.name.startswith(".material-code-")]
            assert not leftovers, f"leftover temp files: {leftovers}"
        finally:
            ro.chmod(0o644)

        # 2. Read-only file that already matches is a clean no-op (exit 0!)
        ro_match = write_settings(cfg, "Code", b'{\n  "material-code.primaryColor": "#ff00aa"\n}\n')
        ro_match_mtime = ro_match.stat().st_mtime_ns
        ro_match.chmod(0o444)
        try:
            res = run_script(env)
            assert res.returncode == 0, res.stderr
            assert ro_match.stat().st_mtime_ns == ro_match_mtime
        finally:
            ro_match.chmod(0o644)

        # 3. File mode preserved on update (e.g. 0600)
        priv = write_settings(cfg, "VSCodium", b'{\n  "a": 1\n}\n')
        priv.chmod(0o600)
        res = run_script(env)
        assert res.returncode == 0, res.stderr
        assert (priv.stat().st_mode & 0o777) == 0o600
        assert parse_jsonc(priv.read_text(encoding="utf-8")) == {"a": 1, KEY: "#ff00aa"}

        # 4. Abrupt write failure via injected IO::Handle::sync error leaves original intact and no temp file
        victim = write_settings(cfg, "Cursor", b'{\n  "keep": "intact"\n}\n')
        victim_bytes = victim.read_bytes()
        victim_mtime = victim.stat().st_mtime_ns
        script_text = SCRIPT.read_text(encoding="utf-8")
        perl_src = script_text.split("<<'PERL'\n", 1)[1].rsplit("\nPERL", 1)[0]
        injected = (
            "require IO::Handle;\n"
            "no warnings 'redefine';\n"
            "local *IO::Handle::sync = sub { die 'simulated crash' };\n"
            + perl_src
        )
        color_path = state / "quickshell/user/generated/color.txt"
        res_fail = subprocess.run(
            ["perl", "-e", injected, "--", str(color_path), str(victim)],
            capture_output=True,
            text=True,
            timeout=10,
        )
        assert res_fail.returncode == 1
        assert victim.read_bytes() == victim_bytes
        assert victim.stat().st_mtime_ns == victim_mtime
        leftovers = [p for p in victim.parent.iterdir() if p.name.startswith(".material-code-")]
        assert not leftovers, f"leftover temp files after simulated crash: {leftovers}"

        # The editor saves its own edit while the replacement is being flushed.
        injected = """require IO::Handle;
no warnings 'redefine';
local *IO::Handle::sync = sub {
    open my $fh, '>', $ENV{VICTIM} or die;
    print {$fh} '{"concurrent":true}';
    close $fh;
    return 1;
};
""" + perl_src
        race = subprocess.run(["perl", "-e", injected, "--", str(color_path), str(victim)],
                              env=dict(env, VICTIM=str(victim)), capture_output=True, timeout=10)
        assert race.returncode == 1 and json.loads(victim.read_text()) == {"concurrent":True}
        assert not list(victim.parent.glob(".material-code-*"))

        # 5. Repeated SIGKILL stress test: target is always valid JSONC (never partial/corrupt)
        stress = write_settings(cfg, "Antigravity", b'{\n  "material-code.primaryColor": "#111111",\n  "k": "' + b"x" * 65536 + b'"\n}\n')
        colors = ["#222222", "#333333"]
        for i in range(10):
            color = colors[i % 2]
            write_color(state, color)
            proc = subprocess.Popen([str(SCRIPT)], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            time.sleep(0.002 * (i % 5 + 1))
            if proc.poll() is None:
                proc.send_signal(signal.SIGKILL)
                proc.wait(timeout=5)
            data = parse_jsonc(stress.read_text(encoding="utf-8"))
            assert data[KEY] in ("#111111", "#222222", "#333333")
            assert len(data["k"]) == 65536
        # Clean up any temp file left behind by an external SIGKILL during the stress loop.
        # (An uncatchable SIGKILL can leave a temp file, never a corrupt target.)
        for p in stress.parent.iterdir():
            if p.name.startswith(".material-code-"):
                p.unlink()

    print("PASS read-only safety, mode preservation, simulated fsync failure cleanup, and SIGKILL integrity")


if __name__ == "__main__":
    test_no_settings_fast_exit()
    test_updates_and_noop_mtime()
    test_escaped_keys_comments_and_edge_cases()
    test_unsafe_and_ambiguous_inputs_untouched()
    test_abrupt_failure_and_permission_safety()
    print("ALL CHECKS PASSED")
