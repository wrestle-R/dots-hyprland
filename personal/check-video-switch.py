"""Exercise video wallpaper switching with isolated HOME and stub desktop commands."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import tempfile

SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "dots/.config/quickshell/ii/scripts/colors/switchwall.sh"
)
REAL_FFMPEG = shutil.which("ffmpeg")
REAL_MV = shutil.which("mv")
assert REAL_FFMPEG, "ffmpeg is required"
assert REAL_MV, "mv is required"


def make_video(path: Path, color: str, duration: str = "0.4") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            REAL_FFMPEG,
            "-nostdin",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"color=c={color}:s=64x64:d={duration}",
            "-c:v",
            "mpeg4",
            str(path),
        ],
        check=True,
    )


def write_exec(path: Path, body: str) -> None:
    path.write_text(body)
    path.chmod(0o755)


def sha256_path(path: Path) -> str:
    return hashlib.sha256(str(path.resolve()).encode()).hexdigest()


def read_events(log_path: Path) -> list[dict]:
    if not log_path.exists():
        return []
    return [json.loads(line) for line in log_path.read_text().splitlines() if line]


def main() -> None:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        home = root / "home"
        config_home = home / ".config"
        cache_home = home / ".cache"
        state_home = home / ".local/state"
        bin_dir = root / "bin"
        venv_bin = root / "venv/bin"
        # Run a private copy so even absolute sibling commands use stubs.
        switcher = root / "switchwall.sh"
        shutil.copyfile(SCRIPT, switcher)
        (root / "code").mkdir()
        for tool in ("applycolor.sh", "code/material-code-set-color.sh"):
            write_exec(root / tool, "#!/bin/sh\nexit 0\n")
        log_path = root / "events.jsonl"
        mv_snapshots = root / "mv_snapshots"
        for d in (
            home,
            config_home / "quickshell/ii",
            cache_home,
            state_home / "quickshell/user/generated",
            bin_dir,
            venv_bin,
            mv_snapshots,
        ):
            d.mkdir(parents=True, exist_ok=True)
        (state_home / "quickshell/user/generated/color.txt").write_text("#112233\n")

        config_file = config_home / "illogical-impulse/config.json"
        config_file.parent.mkdir(parents=True, exist_ok=True)
        restore_dir = config_home / "hypr/custom/scripts"
        restore_script = restore_dir / "__restore_video_wallpaper.sh"
        thumb_dir = restore_dir / "mpvpaper_thumbnails"

        initial_config = {
            "appearance": {
                "palette": {"type": "scheme-tonal-spot", "accentColor": ""},
                "wallpaperTheming": {
                    "enableAppsAndShell": True,
                    "enableQtApps": False,
                    "enableTerminal": False,
                    "terminalGenerationProps": {
                        "forceDarkMode": False,
                        "harmony": 0.5,
                        "harmonizeThreshold": 100,
                        "termFgBoost": 0.35,
                    },
                },
            },
            "background": {
                "wallpaperPath": "",
                "thumbnailPath": "",
                "widgets": {"clock": {"cookie": {"aiStyling": False}}},
            },
        }
        config_file.write_text(json.dumps(initial_config, indent=2))
        config_file.chmod(0o644)

        logger = root / "log_event.py"
        logger.write_text(
            """import json, os, sys
p = os.environ["EVENT_LOG"]
with open(p, "a") as f:
    f.write(json.dumps({"tool": sys.argv[1], "args": sys.argv[2:]}) + "\\n")
"""
        )

        # Stub desktop commands; wrap real ffmpeg and mv for exact verification.
        write_exec(
            bin_dir / "mpvpaper",
            '#!/bin/bash\n/usr/bin/python3 "$EVENT_LOGGER" mpvpaper "$@"\n',
        )
        write_exec(
            bin_dir / "pkill",
            '#!/bin/bash\n/usr/bin/python3 "$EVENT_LOGGER" pkill "$@"\n',
        )
        write_exec(
            bin_dir / "hyprctl",
            '#!/bin/bash\n/usr/bin/python3 "$EVENT_LOGGER" hyprctl "$@"\n[[ -z $NO_MONITORS ]] || { echo "[]"; exit 0; }\necho \'[{"name":"DP-1"},{"name":"HDMI-A-1"}]\'\n',
        )
        write_exec(
            bin_dir / "gsettings",
            '#!/bin/bash\nif [[ "$1" == "get" ]]; then echo "\'prefer-dark\'"; else /usr/bin/python3 "$EVENT_LOGGER" gsettings "$@"; fi\n',
        )
        write_exec(
            bin_dir / "notify-send",
            '#!/bin/bash\n/usr/bin/python3 "$EVENT_LOGGER" notify-send "$@"\n',
        )
        write_exec(
            bin_dir / "matugen",
            '#!/bin/bash\n/usr/bin/python3 "$EVENT_LOGGER" matugen "$@"\n',
        )
        write_exec(
            bin_dir / "ffmpeg",
            f"""#!/bin/bash
/usr/bin/python3 "$EVENT_LOGGER" ffmpeg "$@"
if [[ "${{FAKE_CORRUPT_FFMPEG:-0}}" == "1" && "${{@: -1}}" != "-" ]]; then
    out="${{@: -1}}"
    printf 'not a jpeg at all' > "$out"
    exit 0
fi
exec "{REAL_FFMPEG}" "$@"
""",
        )
        write_exec(
            bin_dir / "mv",
            f"""#!/bin/bash
dest="${{@: -1}}"
src="${{@: -2:1}}"
if [[ "$dest" == "$TEST_CONFIG_FILE" && -f "$src" ]]; then
    snap="$MV_SNAPSHOT_DIR/$(date +%s%N).json"
    cp "$src" "$snap"
    /usr/bin/python3 "$EVENT_LOGGER" mv_config "$snap" "$dest"
elif [[ "$dest" == "$TEST_RESTORE_SCRIPT" ]]; then
    /usr/bin/python3 "$EVENT_LOGGER" mv_restore "$src" "$dest"
fi
exec "{REAL_MV}" "$@"
""",
        )
        write_exec(
            venv_bin / "python",
            '#!/bin/bash\n/usr/bin/python3 "$EVENT_LOGGER" py_helper "$@"\necho palette\nexit "${FAIL_PALETTE:-0}"\n',
        )

        env = dict(
            os.environ,
            HOME=str(home),
            XDG_CONFIG_HOME=str(config_home),
            XDG_CACHE_HOME=str(cache_home),
            XDG_STATE_HOME=str(state_home),
            ILLOGICAL_IMPULSE_VIRTUAL_ENV=str(root / "venv"),
            PATH=f"{bin_dir}:{os.environ.get('PATH', '/usr/bin:/bin')}",
            EVENT_LOG=str(log_path),
            EVENT_LOGGER=str(logger),
            TEST_CONFIG_FILE=str(config_file),
            TEST_RESTORE_SCRIPT=str(restore_script),
            MV_SNAPSHOT_DIR=str(mv_snapshots),
        )

        def run_switch(*args: str, extra_env: dict | None = None) -> tuple[subprocess.CompletedProcess, list[dict]]:
            log_path.unlink(missing_ok=True)
            call_env = env if extra_env is None else {**env, **extra_env}
            res = subprocess.run(
                ["bash", str(switcher), *args],
                env=call_env,
                text=True,
                capture_output=True,
                timeout=15,
            )
            return res, read_events(log_path)

        # Synthetic fixtures: same basename in two directories, symlink, corrupt file.
        video_a = root / "dir_a/loop.mp4"
        video_b = root / "dir_b/loop.mp4"
        video_a_link = root / "link_to_a.mp4"
        video_a_rel = root / "dir_a/../dir_a/loop.mp4"
        corrupt = root / "dir_c/broken.mp4"
        make_video(video_a, "red")
        make_video(video_b, "blue")
        video_a_link.symlink_to(video_a)
        corrupt.parent.mkdir(parents=True, exist_ok=True)
        corrupt.write_bytes(b"definitely not a valid mp4 container")

        thumb_a = thumb_dir / f"{sha256_path(video_a)}.jpg"
        thumb_b = thumb_dir / f"{sha256_path(video_b)}.jpg"
        stamp_a = thumb_dir / f"{sha256_path(video_a)}.stamp"
        assert thumb_a != thumb_b

        # 1. Cold switch to Video A.
        res, events = run_switch("--mode", "dark", "--type", "scheme-expressive", str(video_a))
        assert res.returncode == 0, res.stderr + res.stdout
        assert thumb_a.is_file() and thumb_a.stat().st_size > 0
        assert stamp_a.is_file()
        assert restore_script.is_file() and (restore_script.stat().st_mode & stat.S_IXUSR)

        tools = [e["tool"] for e in events]
        ffmpeg_events = [e for e in events if e["tool"] == "ffmpeg"]
        mv_cfg = [e for e in events if e["tool"] == "mv_config"]
        mv_rst = [e for e in events if e["tool"] == "mv_restore"]
        assert len(ffmpeg_events) == 2, f"expected extract+verify ffmpeg calls, got {ffmpeg_events}"
        assert len(mv_cfg) == 1, f"expected single atomic config write, got {mv_cfg}"
        assert len(mv_rst) == 1

        # Verify ordering: ffmpeg finishes before config commit, pkill, mpvpaper, and restore.
        last_ffmpeg = max(i for i, t in enumerate(tools) if t == "ffmpeg")
        idx_cfg = tools.index("mv_config")
        idx_pkill = tools.index("pkill")
        idx_mpv = tools.index("mpvpaper")
        idx_rst = tools.index("mv_restore")
        assert last_ffmpeg < idx_cfg < idx_pkill < idx_mpv < idx_rst, tools

        # Verify snapshot written atomically contains both new paths and preserved permissions.
        snap_cfg = json.loads(Path(mv_cfg[0]["args"][0]).read_text())
        assert snap_cfg["background"]["wallpaperPath"] == str(video_a)
        assert snap_cfg["background"]["thumbnailPath"] == str(thumb_a)
        assert stat.S_IMODE(config_file.stat().st_mode) == 0o644

        matugen_evt = next(e for e in events if e["tool"] == "matugen")
        assert str(thumb_a) in matugen_evt["args"]
        assert "--mode" in matugen_evt["args"] and "dark" in matugen_evt["args"]
        assert "--type" in matugen_evt["args"] and "scheme-expressive" in matugen_evt["args"]
        py_evt = next(e for e in events if e["tool"] == "py_helper")
        assert str(thumb_a) in py_evt["args"]
        assert "scheme-expressive" in py_evt["args"]
        print("PASS cold switch, verification ordering, atomic config write, and theme flags")

        # 2. Warm reuse (same path, symlink, and non-normalized path) skips ffmpeg.
        thumb_a_bytes = thumb_a.read_bytes()
        thumb_a_mtime_ns = thumb_a.stat().st_mtime_ns
        for path in (video_a, video_a_link, video_a_rel):
            res, events = run_switch(str(path))
            assert res.returncode == 0, res.stderr + res.stdout
            assert not any(e["tool"] == "ffmpeg" for e in events), events
            assert len([e for e in events if e["tool"] == "mv_config"]) == 1
            assert thumb_a.read_bytes() == thumb_a_bytes
            assert thumb_a.stat().st_mtime_ns == thumb_a_mtime_ns
            cfg = json.loads(config_file.read_text())
            assert cfg["background"]["wallpaperPath"] == str(path)
            assert cfg["background"]["thumbnailPath"] == str(thumb_a)
        print("PASS warm reuse across direct, symlink, and unnormalized paths")

        # 3. Same basename in different directory does not collide.
        res, events = run_switch(str(video_b))
        assert res.returncode == 0, res.stderr + res.stdout
        assert thumb_b.is_file() and thumb_b.read_bytes() != thumb_a_bytes
        assert thumb_a.read_bytes() == thumb_a_bytes
        assert len([e for e in events if e["tool"] == "mv_config"]) == 1
        cfg = json.loads(config_file.read_text())
        assert cfg["background"]["wallpaperPath"] == str(video_b)
        assert cfg["background"]["thumbnailPath"] == str(thumb_b)

        # Switching back to Video A reuses cached thumbnail with 0 ffmpeg calls.
        res, events = run_switch(str(video_a))
        assert res.returncode == 0, res.stderr + res.stdout
        assert not any(e["tool"] == "ffmpeg" for e in events), events
        print("PASS full-path thumbnail isolation prevents basename collisions")

        # 4. --noswitch preserves playback, config, restore, and passes theme flags.
        before_cfg = config_file.read_bytes()
        before_rst = restore_script.read_bytes()
        res, events = run_switch("--noswitch", "--mode", "light", "--type", "scheme-neutral")
        assert res.returncode == 0, res.stderr + res.stdout
        tools = [e["tool"] for e in events]
        for forbidden in ("ffmpeg", "pkill", "mpvpaper", "mv_config", "mv_restore"):
            assert forbidden not in tools, f"unexpected {forbidden} during --noswitch: {tools}"
        assert config_file.read_bytes() == before_cfg
        assert restore_script.read_bytes() == before_rst
        matugen_evt = next(e for e in events if e["tool"] == "matugen")
        assert str(thumb_a) in matugen_evt["args"]
        assert "light" in matugen_evt["args"] and "scheme-neutral" in matugen_evt["args"]
        py_evt = next(e for e in events if e["tool"] == "py_helper")
        assert str(thumb_a) in py_evt["args"] and "scheme-neutral" in py_evt["args"]
        print("PASS --noswitch recolors from cached thumbnail without disruption")

        palette = state_home / "quickshell/user/generated/material_colors.scss"
        palette.write_text("keep")
        res, _ = run_switch("--noswitch", extra_env={"FAIL_PALETTE":"1"})
        assert res.returncode != 0 and palette.read_text() == "keep"
        assert not list(palette.parent.glob(".material_colors.*"))
        res, events = run_switch("--noswitch", "--type", "auto")
        assert res.returncode == 0
        assert len([e for e in events if e["tool"] == "py_helper"]) == 1
        assert palette.read_text() == "palette\n"
        print("PASS failed palette preservation and video auto-mode shortcut")

        res, events = run_switch(str(video_b), extra_env={"NO_MONITORS":"1"})
        assert res.returncode == 1
        assert config_file.read_bytes() == before_cfg and restore_script.read_bytes() == before_rst
        assert not any(e["tool"] in ("pkill","mpvpaper","mv_config") for e in events)
        print("PASS no connected monitor keeps playback and settings intact")

        # 5. Corrupt input leaves working playback, config (including accentColor), and restore intact.
        cfg = json.loads(config_file.read_text())
        cfg["appearance"]["palette"]["accentColor"] = "#112233"
        config_file.write_text(json.dumps(cfg, indent=2))
        before_cfg = config_file.read_bytes()
        before_rst = restore_script.read_bytes()
        res, events = run_switch(str(corrupt))
        assert res.returncode == 1, res.stderr + res.stdout
        tools = [e["tool"] for e in events]
        for forbidden in ("pkill", "mpvpaper", "mv_config", "mv_restore", "matugen", "py_helper"):
            assert forbidden not in tools, f"unexpected {forbidden} on corrupt input: {tools}"
        assert config_file.read_bytes() == before_cfg
        assert restore_script.read_bytes() == before_rst
        assert not [p for p in thumb_dir.iterdir() if p.name.startswith(".")]
        print("PASS corrupt video fails cleanly with no disruption")

        # 6. Stub ffmpeg exiting 0 with corrupt output fails verification without disruption.
        thumb_b_bytes = thumb_b.read_bytes()
        (thumb_dir / f"{sha256_path(video_b)}.stamp").unlink()
        res, events = run_switch(str(video_b), extra_env={"FAKE_CORRUPT_FFMPEG": "1"})
        assert res.returncode == 1, res.stderr + res.stdout
        tools = [e["tool"] for e in events]
        for forbidden in ("pkill", "mpvpaper", "mv_config", "mv_restore", "matugen", "py_helper"):
            assert forbidden not in tools, f"unexpected {forbidden} on bad thumbnail: {tools}"
        assert thumb_b.read_bytes() == thumb_b_bytes
        assert config_file.read_bytes() == before_cfg
        assert restore_script.read_bytes() == before_rst
        assert not [p for p in thumb_dir.iterdir() if p.name.startswith(".")]
        print("PASS invalid ffmpeg output rejected before replacing cache or state")

        # 7. Valid switch with accentColor set clears it in the SAME atomic config write.
        res, events = run_switch(str(video_b))
        assert res.returncode == 0, res.stderr + res.stdout
        mv_cfg = [e for e in events if e["tool"] == "mv_config"]
        assert len(mv_cfg) == 1, f"expected single atomic config write clearing accent, got {mv_cfg}"
        snap_cfg = json.loads(Path(mv_cfg[0]["args"][0]).read_text())
        assert snap_cfg["background"]["wallpaperPath"] == str(video_b)
        assert snap_cfg["background"]["thumbnailPath"] == str(thumb_b)
        assert snap_cfg["appearance"]["palette"]["accentColor"] == ""
        print("PASS accentColor cleared in the same atomic config write")

        # 8. Invalidation: video replaced in place (same mtime forced) triggers regeneration.
        orig_stat = video_a.stat()
        replacement = root / "dir_a/replacement.mp4"
        make_video(replacement, "green")
        os.utime(replacement, ns=(orig_stat.st_atime_ns, orig_stat.st_mtime_ns))
        os.replace(replacement, video_a)
        res, events = run_switch(str(video_a))
        assert res.returncode == 0, res.stderr + res.stdout
        assert len([e for e in events if e["tool"] == "ffmpeg"]) == 2
        assert thumb_a.read_bytes() != thumb_a_bytes
        print("PASS invalidation on replaced video even with preserved mtime")

        # 9. Invalidation: corrupted cached thumbnail is rejected and regenerated.
        valid_green = thumb_a.read_bytes()
        thumb_a.write_bytes(b"corrupted thumbnail payload")
        res, events = run_switch(str(video_a))
        assert res.returncode == 0, res.stderr + res.stdout
        assert len([e for e in events if e["tool"] == "ffmpeg"]) == 2
        assert thumb_a.read_bytes() == valid_green
        print("PASS invalidation on corrupted cached thumbnail")

        # 10. Replacing Video A with corrupt bytes leaves previous valid thumbnail intact.
        before_cfg = config_file.read_bytes()
        before_rst = restore_script.read_bytes()
        video_a.write_bytes(b"corrupted video payload")
        res, events = run_switch(str(video_a))
        assert res.returncode == 1, res.stderr + res.stdout
        assert thumb_a.read_bytes() == valid_green
        assert config_file.read_bytes() == before_cfg
        assert restore_script.read_bytes() == before_rst
        tools = [e["tool"] for e in events]
        for forbidden in ("pkill", "mpvpaper", "mv_config", "mv_restore", "matugen", "py_helper"):
            assert forbidden not in tools, f"unexpected {forbidden} on replaced corrupt video: {tools}"
        print("PASS replacing cached video with corrupt input preserves working cache and state")

        # 11. --noswitch with missing thumbnail fails cleanly without disruption.
        thumb_a.unlink()
        res, events = run_switch("--noswitch")
        assert res.returncode == 1, res.stderr + res.stdout
        assert not [e for e in events if e["tool"] in ("ffmpeg", "pkill", "mpvpaper", "mv_config", "mv_restore")]
        print("PASS --noswitch fails cleanly when thumbnail is missing")


if __name__ == "__main__":
    main()
