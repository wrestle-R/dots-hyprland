"""Compose every guarded customization before touching a user's configuration."""
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile

from common import deploy
from services import wire_config

ROOT = Path(__file__).resolve().parents[1]
LAYERS = ("clipboard", "sidebar", "settings", "image-states", "slumber", "ocr")


def run_layer(script_root, destination, layer, action, env=None):
    script = script_root / "hypr/custom" / layer / "customizations.py"
    return subprocess.run([sys.executable, "-B", str(script), action, "--config-root", str(destination)],
                          env=env, text=True, capture_output=True)


def layer_installed(result):
    return result.returncode == 0 and result.stdout.startswith("Compatible: 0 ")


def check_layers(script_root, destination, env=None):
    def check(layer):
        return run_layer(script_root, destination, layer, "check", env)

    with ThreadPoolExecutor(max_workers=min(3, os.cpu_count() or 1)) as workers:
        return list(zip(LAYERS, workers.map(check, LAYERS)))


def stage(destination):
    shutil.copytree(ROOT / "dots/.config", destination, symlinks=False,
                    ignore=shutil.ignore_patterns(".git", "__pycache__", "*.pyc", ".qmlls.ini"))
    # The submodule is a required part of the shell, even in a fresh clone.
    shapes = destination / "quickshell/ii/modules/common/widgets/shapes"
    if not any(shapes.glob("*.js")):
        raise ValueError("Missing shell submodule. Run git submodule update --init --recursive")
    with tempfile.TemporaryDirectory(prefix="desktop-layer-state-") as state:
        # Some standalone helpers use Path.home() for rollback snapshots.
        env = {**os.environ, "HOME": state, "XDG_CONFIG_HOME": str(destination),
               "XDG_STATE_HOME": state, "XDG_CACHE_HOME": str(Path(state) / "cache")}
        # Layer writes depend on the preceding layer. Only checks are independent.
        for layer in LAYERS:
            if layer in ("clipboard", "sidebar", "settings"):
                # Only the fresh copy above is disposable. Reuse the same guarded
                # plan and rollback code, without snapshotting the entire tree.
                module = runpy.run_path(str(ROOT / "dots/.config/hypr/custom" / layer / "customizations.py"))
                module["apply_changes"](module["plan"](destination))
                continue
            result = run_layer(destination, destination, layer, "install", env)
            if result.returncode:
                raise RuntimeError(f"{layer} install failed:\n{result.stdout}{result.stderr}")

        for layer, result in check_layers(destination, destination, env):
            if not layer_installed(result):
                raise RuntimeError(f"{layer} check failed:\n{result.stdout}{result.stderr}")
    wire_config(destination)
    return destination


def install(home):
    with tempfile.TemporaryDirectory(prefix="personal-desktop-config-") as temp:
        return deploy_staged(home, stage(Path(temp) / "config"))


def deploy_staged(home, config):
    entries, originals = {}, {}
    for path in sorted(config.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(config)
        target = str(Path(".config") / relative)
        entries[target] = (path.read_bytes(), path.stat().st_mode & 0o777)
        source = ROOT / "dots/.config" / relative
        originals[target] = source
    for path in (ROOT / "dots/.local/share").rglob("*"):
        if path.is_file():
            relative = str(Path(".local/share") / path.relative_to(ROOT / "dots/.local/share"))
            entries[relative] = (path.read_bytes(), path.stat().st_mode & 0o777)
    return deploy(home, entries, "config", originals)
