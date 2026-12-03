#!/usr/bin/env python3
"""Exercise the real published installers in a disposable home, without a GUI."""
import argparse
import hashlib
from pathlib import Path
import tempfile

import apps
import services


def snapshot(home):
    return {str(p.relative_to(home)): (p.lstat().st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest())
            for p in home.rglob("*") if p.is_file() and not p.is_symlink()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, default=Path.home() / ".cache/personal-desktop/downloads")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="desktop-release-test with spaces ") as temp:
        home = Path(temp)
        apps.install(home, args.cache)
        before = snapshot(home)
        apps.install(home, args.cache)
        assert before == snapshot(home), "A repeat install changed app files"
        services.install(home)
        assert services.install(home) == 0, "Session services are not idempotent"
        for name in ("tick-and-done", "task-tick", "hyprtrack-desktop.AppImage", "hyprland-camera",
                     "internet-swap.AppImage", "spotify-tui", "spotify-tui-playback", "pingora", "workspace-restorer"):
            assert (home / ".local/bin" / name).is_file(), name
        print("PASS: all real releases, sidebar helpers and services installed; reruns changed nothing.")
        print("No GUI, personal accounts or host services were started.")


if __name__ == "__main__":
    main()
