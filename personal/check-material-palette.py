"""Verify exact output, atomic cache writes, and speedups for generate_colors_material.py vs 4673040f."""
import argparse
import importlib.util
import os
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
from PIL import Image

REPO_ROOT = Path(__file__).resolve().parents[1]
REL_SCRIPT = "dots/.config/quickshell/ii/scripts/colors/generate_colors_material.py"
CANDIDATE = REPO_ROOT / REL_SCRIPT
TERMSCHEME = REPO_ROOT / "dots/.config/quickshell/ii/scripts/colors/terminal/scheme-base.json"
DEFAULT_VENV_PY = Path.home() / ".local/state/quickshell/.venv/bin/python"
PYTHON = str(DEFAULT_VENV_PY if DEFAULT_VENV_PY.exists() else Path(sys.executable))


def load_head_script(dest: Path) -> Path:
    head_src = subprocess.check_output(
        ["git", "-C", str(REPO_ROOT), "show", f"4673040f:{REL_SCRIPT}"],
        text=True,
    )
    head_dir = dest / "head"
    head_dir.mkdir(exist_ok=True)
    head_path = head_dir / CANDIDATE.name
    head_path.write_text(head_src)
    return head_path


def make_fixtures(folder: Path) -> dict[str, Path]:
    rng = np.random.default_rng(42)
    yy, xx = np.mgrid[0:2160, 0:3840].astype(np.float32)
    r = ((np.sin(xx * 0.004) * 0.5 + 0.5) * 200 + rng.integers(0, 55, (2160, 3840))).clip(0, 255).astype(np.uint8)
    g = ((np.cos(yy * 0.005) * 0.5 + 0.5) * 200 + rng.integers(0, 55, (2160, 3840))).clip(0, 255).astype(np.uint8)
    b = (((xx + yy) / 6000.0) * 200 + rng.integers(0, 55, (2160, 3840))).clip(0, 255).astype(np.uint8)
    arr4k = np.stack([r, g, b], axis=-1)
    img4k = Image.fromarray(arr4k, "RGB")

    fixtures: dict[str, Path] = {}
    def save(name: str, im: Image.Image, fmt: str, **kw) -> Path:
        p = folder / name
        im.save(p, fmt, **kw)
        fixtures[name] = p
        return p

    save("wall_4k.jpg", img4k, "JPEG", quality=92)
    save("wall_4k.png", img4k, "PNG")
    save("wall_4k.webp", img4k, "WEBP", quality=90)

    rgba_op = np.dstack([arr4k, np.full((2160, 3840), 255, dtype=np.uint8)])
    save("wall_4k_rgba_opaque.png", Image.fromarray(rgba_op, "RGBA"), "PNG")

    rgba_semi = rgba_op.copy()
    rgba_semi[1080, 1920, 3] = 254  # single non-opaque pixel in center
    rgba_semi[0:32, 0:32, 3] = 0
    save("wall_4k_rgba_semi.png", Image.fromarray(rgba_semi, "RGBA"), "PNG")

    img1080 = img4k.resize((1920, 1080), Image.Resampling.BILINEAR)
    save("wall_1080.jpg", img1080, "JPEG", quality=92)
    save("wall_1080.png", img1080, "PNG")

    save("portrait_4k.png", img4k.transpose(Image.Transpose.ROTATE_90), "PNG")
    save("odd_3841x2161.png", Image.fromarray(rng.integers(0, 256, (2161, 3841, 3), dtype=np.uint8), "RGB"), "PNG")
    save("wide_10000x50.png", Image.fromarray(rng.integers(0, 256, (50, 10000, 3), dtype=np.uint8), "RGB"), "PNG")
    save("tall_50x10000.png", Image.fromarray(rng.integers(0, 256, (10000, 50, 3), dtype=np.uint8), "RGB"), "PNG")
    save("small_64.png", Image.fromarray(rng.integers(0, 256, (64, 64, 3), dtype=np.uint8), "RGB"), "PNG")
    save("tiny_1x1.png", Image.fromarray(np.array([[[12, 180, 240]]], dtype=np.uint8), "RGB"), "PNG")

    # Grayish / low-chroma image for --smart -> neutral
    gray_rgb = np.repeat(np.linspace(60, 190, 256, dtype=np.uint8)[:, None], 256, axis=1)
    save("low_chroma.png", Image.fromarray(np.stack([gray_rgb, gray_rgb, gray_rgb], axis=-1), "RGB"), "PNG")

    # L and P modes (converted to RGB by the script).
    save("mode_l.png", Image.fromarray(gray_rgb, "L"), "PNG")
    save("mode_p.png", Image.fromarray(rng.integers(0, 256, (256, 256, 3), dtype=np.uint8), "RGB").convert("P"), "PNG")

    # Solid color (fallback/single-hue edge case)
    save("solid_black.png", Image.new("RGB", (200, 200), (0, 0, 0)), "PNG")
    save("solid_teal.png", Image.new("RGB", (200, 200), (24, 148, 160)), "PNG")

    # Bytes containing 0x00, 0x0A, 0x0D, 0x23 ('#'), 0xFF
    special_bytes = np.array([
        [[0x00, 0x0A, 0x0D], [0x23, 0xFF, 0x00], [0xFF, 0x00, 0x23]],
        [[0x0A, 0x23, 0x0D], [0x0D, 0x0A, 0xFF], [0x80, 0x40, 0x20]],
    ], dtype=np.uint8)
    save("ppm_special_bytes.png", Image.fromarray(special_bytes, "RGB"), "PNG")

    # 2-frame GIF (frame 0 red, frame 1 blue)
    gif_path = folder / "anim.gif"
    frame0 = Image.new("RGB", (160, 160), (220, 20, 20))
    frame1 = Image.new("RGB", (160, 160), (20, 60, 220))
    frame0.save(gif_path, format="GIF", save_all=True, append_images=[frame1], duration=100, loop=0)
    fixtures["anim.gif"] = gif_path

    # High-contrast channel order check
    ch_arr = np.zeros((100, 150, 3), dtype=np.uint8)
    ch_arr[:, :50, 0] = 255
    ch_arr[:, 50:100, 1] = 200
    ch_arr[:, 100:, 2] = 160
    save("channel_order.png", Image.fromarray(ch_arr, "RGB"), "PNG")

    return fixtures


def run_cli(script: Path, cli_args: list[str], env: dict[str, str], cwd: Path | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        [PYTHON, str(script), *cli_args],
        capture_output=True,
        text=True,
        env=env,
        cwd=str(cwd) if cwd else None,
        check=True,
    )


def verify_exact_outputs(head: Path, fixtures: dict[str, Path], work: Path, tmp_dir: Path) -> int:
    env = {**os.environ, "TMPDIR": str(tmp_dir)}
    cases: list[tuple[str, list[str], bool]] = []
    ts = str(TERMSCHEME)

    for name, path in fixtures.items():
        cases.append((f"{name} dark+term+blend+cache", ["--path", str(path), "--mode", "dark", "--scheme", "scheme-vibrant", "--termscheme", ts, "--blend_bg_fg"], True))
        cases.append((f"{name} light", ["--path", str(path), "--mode", "light", "--scheme", "scheme-tonal-spot", "--transparency", "transparent"], False))

    # Additional image option coverage
    wall_jpg = str(fixtures["wall_4k.jpg"])
    cases.extend([
        ("4k.jpg smart", ["--path", wall_jpg, "--smart", "--termscheme", ts, "--blend_bg_fg"], False),
        ("low_chroma smart", ["--path", str(fixtures["low_chroma.png"]), "--smart", "--termscheme", ts], False),
        ("4k.jpg size=64", ["--path", wall_jpg, "--size", "64", "--termscheme", ts], False),
        ("4k.jpg size=256", ["--path", wall_jpg, "--size", "256"], False),
        ("4k.jpg custom term params", ["--path", wall_jpg, "--mode", "light", "--termscheme", ts, "--harmony", "0.4", "--harmonize_threshold", "60", "--term_fg_boost", "0.2"], False),
        ("4k.jpg debug", ["--path", wall_jpg, "--termscheme", ts, "--blend_bg_fg", "--debug"], False),
    ])

    # Explicit --color across all schemes and options
    schemes = [
        "scheme-fruit-salad",
        "scheme-expressive",
        "scheme-monochrome",
        "scheme-rainbow",
        "scheme-tonal-spot",
        "scheme-neutral",
        "scheme-fidelity",
        "scheme-content",
        "scheme-vibrant",
        "monochrome",
        "unknown-scheme-fallback",
    ]
    for scheme in schemes:
        cases.append((f"color dark {scheme}", ["--color", "#336699", "--mode", "dark", "--scheme", scheme, "--termscheme", ts, "--blend_bg_fg"], False))
    cases.extend([
        ("color light no-blend", ["--color", "#C84B31", "--mode", "light", "--scheme", "scheme-expressive", "--termscheme", ts], False),
        ("color dark no-term", ["--color", "#1E8449", "--mode", "dark", "--scheme", "scheme-fidelity"], False),
        ("color debug", ["--color", "#7D3C98", "--mode", "dark", "--scheme", "scheme-vibrant", "--termscheme", ts, "--blend_bg_fg", "--debug"], False),
        ("cli --help", ["--help"], False),
    ])

    for idx, (label, cli_args, use_cache) in enumerate(cases):
        if use_cache:
            c_head = work / f"head_{idx}.txt"
            c_cand = work / f"cand_{idx}.txt"
            res_head = run_cli(head, [*cli_args, "--cache", str(c_head)], env)
            res_cand = run_cli(CANDIDATE, [*cli_args, "--cache", str(c_cand)], env)
            if c_head.read_bytes() != c_cand.read_bytes():
                raise AssertionError(f"Cache mismatch on {label}: head={c_head.read_bytes()!r} cand={c_cand.read_bytes()!r}")
        else:
            res_head = run_cli(head, cli_args, env)
            res_cand = run_cli(CANDIDATE, cli_args, env)

        if res_head.stdout != res_cand.stdout:
            raise AssertionError(f"Stdout mismatch on {label}\nHEAD len={len(res_head.stdout)} CAND len={len(res_cand.stdout)}")
        if res_head.stderr != res_cand.stderr:
            raise AssertionError(f"Stderr mismatch on {label}: {res_head.stderr!r} vs {res_cand.stderr!r}")

    leaked_ppm = list(tmp_dir.glob(".material-*.ppm"))
    if leaked_ppm:
        raise AssertionError(f"Leaked temp PPM files: {leaked_ppm}")

    return len(cases)


def verify_atomic_cache_and_resize(head: Path, fixtures: dict[str, Path], work: Path) -> None:
    # 1. Bare relative cache filename and no leftover temp files
    cache_dir = work / "cache_test"
    cache_dir.mkdir()
    env = {**os.environ, "TMPDIR": str(cache_dir)}
    run_cli(
        CANDIDATE,
        ["--path", str(fixtures["small_64.png"]), "--cache", "color.txt"],
        env,
        cwd=cache_dir,
    )
    entries = sorted(p.name for p in cache_dir.iterdir())
    if entries != ["color.txt"]:
        raise AssertionError(f"Unexpected files in cache dir: {entries}")
    content = (cache_dir / "color.txt").read_text()
    if len(content) != 7 or not content.startswith("#"):
        raise AssertionError(f"Unexpected cache content: {content!r}")

    # A one-frame GIF has no second frame, and LA supplies only two channels.
    # Compare each against the same grayscale pixels represented in RGB.
    reference = Image.new("RGB",(40,40),(140,140,140))
    for mode, name in [("LA", "gray-alpha.png"), ("P", "single.gif")]:
        reference.convert(mode).save(work/name)
        # GIF palette conversion can dither the source image.
        with Image.open(work/name) as decoded:
            decoded.convert("RGB").save(work/"reference.png")
        expected = run_cli(head, ["--path", str(work/"reference.png")], env)
        actual = run_cli(CANDIDATE, ["--path", str(work/name)], env)
        assert actual.stdout == expected.stdout, name

    # Import the helper in isolation with synthetic arguments for failure injection.
    helper_check = f"""
import importlib.util, os, sys, tempfile
from pathlib import Path
from unittest import mock
import numpy as np

sys.argv = [{str(CANDIDATE)!r}, "--color", "#336699"]
spec = importlib.util.spec_from_file_location("gen_mat", {str(CANDIDATE)!r})
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

# Atomic cache failure keeps original file intact and leaves no temp file
with tempfile.TemporaryDirectory() as d:
    target = Path(d) / "color.txt"
    target.write_text("#ABCDEF")
    real_replace = os.replace
    seen = []
    def spy_replace(src, dst):
        seen.append((Path(src).parent, Path(dst)))
        return real_replace(src, dst)
    with mock.patch("os.replace", side_effect=spy_replace):
        mod._write_file_atomic(str(target), "#112233")
    assert target.read_text() == "#112233"
    assert len(seen) == 1 and seen[0][0] == target.parent and seen[0][1] == target
    assert sorted(p.name for p in Path(d).iterdir()) == ["color.txt"]

    with mock.patch("os.replace", side_effect=OSError("simulated failure")):
        try:
            mod._write_file_atomic(str(target), "#445566")
            raise AssertionError("expected OSError")
        except OSError:
            pass
    assert target.read_text() == "#112233"
    assert sorted(p.name for p in Path(d).iterdir()) == ["color.txt"]

# Compare Pillow's direct resize with the parallel path pixel for pixel.
from PIL import Image
rng = np.random.default_rng(99)
for mode, channels in [("RGB",3),("RGBA",4)]:
    for height, width in [(741,849), (2049,1625), (2160,3840)]:
        image = Image.fromarray(rng.integers(0,256,(height,width,channels),dtype=np.uint8))
        expected = image.resize((107,91), Image.Resampling.BICUBIC)
        actual = mod._resize_exact_bicubic(image,107,91,Image)
        assert expected.tobytes() == actual.tobytes(), (mode,height,width)
"""
    subprocess.run([PYTHON, "-c", helper_check], check=True, stdout=subprocess.DEVNULL)


def benchmark(head: Path, fixtures: dict[str, Path], work: Path, tmp_dir: Path, rounds: int) -> None:
    env = {**os.environ, "TMPDIR": str(tmp_dir)}
    ts = str(TERMSCHEME)
    benches = [
        ("4K JPG + term + cache", ["--path", str(fixtures["wall_4k.jpg"]), "--mode", "dark", "--scheme", "scheme-vibrant", "--termscheme", ts, "--blend_bg_fg", "--cache", str(work / "bench_cache.txt")]),
        ("4K PNG + term", ["--path", str(fixtures["wall_4k.png"]), "--mode", "dark", "--scheme", "scheme-vibrant", "--termscheme", ts, "--blend_bg_fg"]),
        ("4K WEBP + term", ["--path", str(fixtures["wall_4k.webp"]), "--mode", "dark", "--scheme", "scheme-vibrant", "--termscheme", ts, "--blend_bg_fg"]),
        ("4K RGBA opaque + term", ["--path", str(fixtures["wall_4k_rgba_opaque.png"]), "--mode", "dark", "--scheme", "scheme-vibrant", "--termscheme", ts, "--blend_bg_fg"]),
        ("4K RGBA semi + term", ["--path", str(fixtures["wall_4k_rgba_semi.png"]), "--mode", "dark", "--scheme", "scheme-vibrant", "--termscheme", ts, "--blend_bg_fg"]),
        ("1080 JPG + term", ["--path", str(fixtures["wall_1080.jpg"]), "--mode", "dark", "--scheme", "scheme-vibrant", "--termscheme", ts, "--blend_bg_fg"]),
        ("Portrait 4K PNG + term", ["--path", str(fixtures["portrait_4k.png"]), "--mode", "dark", "--scheme", "scheme-vibrant", "--termscheme", ts, "--blend_bg_fg"]),
        ("color + term", ["--color", "#336699", "--mode", "dark", "--scheme", "scheme-vibrant", "--termscheme", ts, "--blend_bg_fg"]),
        ("color (no term)", ["--color", "#336699", "--mode", "dark", "--scheme", "scheme-vibrant"]),
    ]

    print(f"\nBenchmark ({rounds} paired alternating cold runs, python={PYTHON}):")
    print(f"  {'Case':24s} {'BASE med':>10s} {'NEW med':>10s} {'Delta':>10s} {'Speedup':>9s} {'BASE min':>10s} {'NEW min':>10s}")
    for label, cli_args in benches:
        # Warm filesystem/pyc cache once
        run_cli(head, cli_args, env)
        run_cli(CANDIDATE, cli_args, env)
        t_head: list[float] = []
        t_new: list[float] = []
        for i in range(rounds):
            order = [("head", head, t_head), ("new", CANDIDATE, t_new)]
            if i % 2 == 1:
                order.reverse()
            for _, script, bucket in order:
                t0 = time.perf_counter()
                run_cli(script, cli_args, env)
                bucket.append((time.perf_counter() - t0) * 1000.0)
        hm = statistics.median(t_head)
        nm = statistics.median(t_new)
        delta = nm - hm
        speedup = hm / nm
        print(f"  {label:24s} {hm:8.1f}ms {nm:8.1f}ms {delta:+8.1f}ms {speedup:8.2f}x {min(t_head):8.1f}ms {min(t_new):8.1f}ms")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rounds", type=int, default=7, help="paired benchmark rounds per case")
    ap.add_argument("--skip-bench", action="store_true", help="only run exactness and atomic cache checks")
    args = ap.parse_args()

    with tempfile.TemporaryDirectory(prefix="check-material-palette-") as tmp:
        root = Path(tmp)
        work = root / "work"
        tmp_dir = root / "tmpdir"
        work.mkdir()
        tmp_dir.mkdir()
        head = load_head_script(work)
        fixtures = make_fixtures(root)

        case_count = verify_exact_outputs(head, fixtures, work, tmp_dir)
        verify_atomic_cache_and_resize(head, fixtures, work)
        print(f"PASS: {case_count} exact CLI/output/cache cases + atomic write + resize parity")

        if not args.skip_bench:
            benchmark(head, fixtures, work, tmp_dir, args.rounds)


if __name__ == "__main__":
    main()
