"""Isolated regression checks for generate-thumbnails-magick.sh."""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
from urllib.parse import quote

from PIL import Image, ImageDraw

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT_REL = "dots/.config/quickshell/ii/scripts/thumbnails/generate-thumbnails-magick.sh"
SCRIPT_PATH = REPO_ROOT / SCRIPT_REL
BASELINE_COMMIT = "4673040f"


def expected_thumb_path(cache_root: Path, size_name: str, source: Path) -> Path:
    encoded = quote(str(source).encode("utf-8"), safe=b"/.~_!()*'-")
    digest = hashlib.md5(f"file://{encoded}".encode("ascii")).hexdigest()
    return cache_root / "thumbnails" / size_name / f"{digest}.png"


def make_fixture_image(path: Path, width: int = 64, height: int = 48, color=(40, 120, 200)) -> None:
    image = Image.new("RGB", (width, height), color)
    draw = ImageDraw.Draw(image)
    draw.rectangle([4, 4, width - 5, height - 5], outline=(240, 220, 100), width=2)
    image.save(path)


def isolated_env(home: Path, cache: Path, path_value: str, **extra: str) -> dict[str, str]:
    env = {
        "HOME": str(home),
        "XDG_CACHE_HOME": str(cache),
        "PATH": path_value,
        "LANG": "C.UTF-8",
    }
    env.update(extra)
    return env


def parse_file_notifications(stdout: str) -> list[str]:
    lines = []
    for line in stdout.splitlines():
        assert line.startswith("FILE "), f"Unexpected stdout line: {line!r}"
        lines.append(line[5:])
    return lines


def test_decoded_content_matches_baseline() -> None:
    real_magick = shutil.which("magick")
    assert real_magick, "real magick binary not found in PATH"
    baseline_bytes = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "show", f"{BASELINE_COMMIT}:{SCRIPT_REL}"],
        check=True,
        capture_output=True,
    ).stdout

    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        baseline_script = root / "baseline.sh"
        baseline_script.write_bytes(baseline_bytes)
        baseline_script.chmod(0o755)

        fixtures = root / "fixtures"
        fixtures.mkdir()

        # Diverse fixture images exercising scaling, alpha, JPEG, BMP, spaces, '#', '%' and UTF-8.
        wide = Image.new("RGB", (320, 180))
        wide.putdata([((x * 255) // 319, (y * 255) // 179, (x + y) % 256) for y in range(180) for x in range(320)])
        wide_path = fixtures / "gradient wide.png"
        wide.save(wide_path)

        alpha = Image.new("RGBA", (200, 300), (0, 0, 0, 0))
        draw = ImageDraw.Draw(alpha)
        draw.rectangle([20, 30, 180, 260], fill=(20, 180, 240, 200), outline=(255, 100, 50, 255), width=8)
        alpha_path = fixtures / "alpha #1.png"
        alpha.save(alpha_path)

        photo = Image.new("RGB", (400, 250), (30, 40, 60))
        pdraw = ImageDraw.Draw(photo)
        pdraw.ellipse([40, 30, 240, 220], fill=(220, 90, 60))
        pdraw.polygon([(220, 210), (360, 180), (300, 40)], fill=(90, 210, 140))
        photo_path = fixtures / "photo%20🌊.jpg"
        photo.save(photo_path, quality=92)

        bmp = Image.new("RGB", (64, 48), (180, 90, 200))
        bdraw = ImageDraw.Draw(bmp)
        bdraw.line([0, 0, 63, 47], fill=(255, 255, 255), width=3)
        bmp_path = fixtures / "small.bmp"
        bmp.save(bmp_path)

        sources = [wide_path, alpha_path, photo_path, bmp_path]
        system_path = f"{Path(real_magick).parent}:/usr/bin:/bin"

        for size_name in ("normal", "large"):
            ref_home, ref_cache = root / f"ref_home_{size_name}", root / f"ref_cache_{size_name}"
            cur_home, cur_cache = root / f"cur_home_{size_name}", root / f"cur_cache_{size_name}"
            for directory in (ref_home, ref_cache, cur_home, cur_cache):
                directory.mkdir()

            ref = subprocess.run(
                [str(baseline_script), "--size", size_name, "--directory", str(fixtures)],
                env=isolated_env(ref_home, ref_cache, system_path),
                text=True,
                capture_output=True,
                timeout=30,
            )
            cur = subprocess.run(
                [str(SCRIPT_PATH), "--size", size_name, "--directory", str(fixtures)],
                env=isolated_env(cur_home, cur_cache, system_path),
                text=True,
                capture_output=True,
                timeout=30,
            )
            assert ref.returncode == 0, f"baseline {size_name} exit={ref.returncode}, stderr={ref.stderr!r}"
            assert cur.returncode == 0, f"current {size_name} exit={cur.returncode}, stderr={cur.stderr!r}"
            assert sorted(parse_file_notifications(cur.stdout)) == sorted(parse_file_notifications(ref.stdout)), (
                f"FILE output mismatch for {size_name}"
            )

            expected_cur = {expected_thumb_path(cur_cache, size_name, src) for src in sources}
            assert set((cur_cache / "thumbnails" / size_name).iterdir()) == expected_cur, (
                f"unexpected cache files for {size_name}"
            )

            for src in sources:
                ref_path = expected_thumb_path(ref_cache, size_name, src)
                cur_path = expected_thumb_path(cur_cache, size_name, src)
                assert ref_path.is_file(), f"baseline missing {src.name} ({size_name})"
                assert cur_path.is_file(), f"current missing {src.name} ({size_name})"
                with Image.open(ref_path) as ref_img, Image.open(cur_path) as cur_img:
                    ref_img.load()
                    cur_img.load()
                    assert ref_img.size == cur_img.size, (
                        f"size mismatch for {src.name} ({size_name}): ref={ref_img.size}, cur={cur_img.size}"
                    )
                    assert ref_img.mode == cur_img.mode, (
                        f"mode mismatch for {src.name} ({size_name}): ref={ref_img.mode}, cur={cur_img.mode}"
                    )
                    assert ref_img.tobytes() == cur_img.tobytes(), (
                        f"decoded pixel mismatch for {src.name} ({size_name})"
                    )


FAKE = r"""
import os
from pathlib import Path
import sys
import time

root = Path.home()
source = Path(sys.argv[-4].removesuffix('[0]'))
out = Path(sys.argv[-1])
out.write_bytes(b'partial')
def log(event):
    with (root/'events').open('a') as f:
        f.write(f"{event} {os.getpid()}\n")
log('start')
time.sleep(float(os.environ.get('HOLD', '0.1')))
if source.name == 'broken.png':
    log('end')
    sys.exit(1)
out.write_bytes(source.read_bytes())
if source.name == 'replaced.png':
    source.write_bytes(b'changed during decode')
log('end')
"""


def test_workers(root):
    images, cache = root/'fixtures', root/'cache'
    images.mkdir()
    wrapper = root/'magick'
    wrapper.write_text(f'#!{sys.executable} -I\n'+FAKE)
    wrapper.chmod(0o755)
    env = isolated_env(root, cache, f'{root}:/usr/bin:/bin')
    valid = [images/f'image {n}.png' for n in range(12)]
    bad = [images/'broken.png', images/'replaced.png']
    for i, path in enumerate(valid+bad):
        make_fixture_image(path, color=(30,50,i))
    args = [SCRIPT_PATH, '-d', images]
    with subprocess.Popen(args, env=env, stdout=subprocess.PIPE, text=True) as proc:
        seen = set()
        for line in proc.stdout:
            source = Path(parse_file_notifications(line)[0])
            assert source in valid and source not in seen
            assert expected_thumb_path(cache, 'normal', source).read_bytes() == source.read_bytes()
            seen.add(source)
        assert proc.wait(timeout=5) == 1 and seen == set(valid)
    active = peak = 0
    log = root/'events'
    for line in log.read_text().splitlines():
        active += 1 if line.startswith('start ') else -1
        peak = max(peak, active)
    assert active == 0 and 1 < peak <= 4, peak
    out = cache/'thumbnails/normal'
    assert set(out.iterdir()) == {expected_thumb_path(cache,'normal',src) for src in valid}
    print('PASS bounded workers, corrupt peers, source replacement and publication order')

    for path in bad:
        path.unlink()
    log.unlink()
    timestamps = {p:p.stat().st_mtime_ns for p in out.iterdir()}
    for command in (args, [SCRIPT_PATH, '-f', valid[0]]):
        assert subprocess.check_output(command, env=env, timeout=5) == b''
    assert not log.exists() and timestamps == {p:p.stat().st_mtime_ns for p in out.iterdir()}
    print('PASS zero warm decodes')

    with subprocess.Popen([*args, '-s', 'large'], env=dict(env,HOLD='6'), stdout=subprocess.PIPE) as proc:
        try:
            deadline = time.monotonic()+4
            while time.monotonic()<deadline:
                if log.exists() and len(log.read_text().splitlines()) >= 2:
                    break
                time.sleep(.01)
            assert log.exists()
            proc.terminate()
            stdout, _ = proc.communicate(timeout=3)
            assert proc.returncode and not stdout
            for line in log.read_text().splitlines():
                assert not (Path('/proc')/line.split()[1]).exists(), line
            assert not list((cache/'thumbnails/large').iterdir())
        finally:
            if proc.poll() is None:
                proc.kill()
    print('PASS cancellation reaped workers and removed partial thumbnails')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as td:
        test_workers(Path(td))
    test_decoded_content_matches_baseline()
    print('PASS decoded pixels match the baseline')
