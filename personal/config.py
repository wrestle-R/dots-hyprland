"""Compose every guarded customization before touching a user's configuration."""
import os
from pathlib import Path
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


def stage(destination):
    shutil.copytree(ROOT / "dots/.config", destination, symlinks=False,
                    ignore=shutil.ignore_patterns(".git", "__pycache__", "*.pyc", ".qmlls.ini"))
    # The submodule is a required part of the shell, even in a fresh clone.
    shapes = destination / "quickshell/ii/modules/common/widgets/shapes"
    if not any(shapes.glob("*.js")):
        raise ValueError("Missing shell submodule. Run git submodule update --init --recursive")
    with tempfile.TemporaryDirectory(prefix="desktop-layer-state-") as state:
        env = {**os.environ, "XDG_CONFIG_HOME": str(destination), "XDG_STATE_HOME": state}
        for action in ("install", "check"):
            for layer in LAYERS:
                result = run_layer(destination, destination, layer, action, env)
                if result.returncode or (action == "check" and not layer_installed(result)):
                    raise RuntimeError(f"{layer} {action} failed:\n{result.stdout}{result.stderr}")
    wire_config(destination)
    return destination


def install(home):
    with tempfile.TemporaryDirectory(prefix="personal-desktop-config-") as temp:
        config = stage(Path(temp) / "config")
        entries, originals = {}, {}
        for path in sorted(config.rglob("*")):
            if not path.is_file():
                continue
            relative = path.relative_to(config)
            target = str(Path(".config") / relative)
            entries[target] = (path.read_bytes(), path.stat().st_mode & 0o777)
            source = ROOT / "dots/.config" / relative
            if source.is_file():
                originals[target] = source.read_bytes()
        for path in (ROOT / "dots/.local/share").rglob("*"):
            if path.is_file():
                relative = str(Path(".local/share") / path.relative_to(ROOT / "dots/.local/share"))
                entries[relative] = (path.read_bytes(), path.stat().st_mode & 0o777)
        return deploy(home, entries, "config", originals)
