"""Install reviewed release assets without copying accounts or private state."""
import hashlib
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tarfile
import tempfile
from urllib.parse import urlparse

from common import deploy, digest

HERE = Path(__file__).resolve().parent


def download(asset, cache):
    expected = asset["sha256"]
    if len(expected) != 64 or any(c not in "0123456789abcdef" for c in expected):
        raise ValueError("Invalid pinned checksum")
    url = asset["url"]
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.hostname not in ("github.com", "raw.githubusercontent.com"):
        raise ValueError("Untrusted release URL")
    cache.mkdir(parents=True, exist_ok=True)
    target = cache / expected
    if target.exists() and digest(target.read_bytes()) == expected:
        return target
    fd, name = tempfile.mkstemp(prefix=".download-", dir=cache)
    os.close(fd)
    try:
        # curl uses Happy Eyeballs, avoiding a long stall per file on hosts with
        # an advertised but unreachable IPv6 route. Downloads still require HTTPS.
        subprocess.run(["curl", "--fail", "--silent", "--show-error", "--location",
                        "--proto", "=https", "--proto-redir", "=https",
                        "--connect-timeout", "15", "--max-time", "300",
                        "--max-filesize", str(600 * 1024 * 1024),
                        "--user-agent", "rdp-desktop-setup", "--output", name, url], check=True)
        with Path(name).open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
                raise ValueError("Checksum mismatch: " + url)
            os.fsync(stream.fileno())
        os.replace(name, target)
    finally:
        Path(name).unlink(missing_ok=True)
    return target


def unpack(archive, destination):
    with tarfile.open(archive, "r:gz") as tar:
        members = tar.getmembers()
        if len(members) > 20000 or sum(m.size for m in members) > 1500 * 1024 * 1024:
            raise ValueError("Oversized release archive")
        # data_filter rejects absolute traversal, external links and special files.
        for member in members:
            tarfile.data_filter(member, str(destination))
        tar.extractall(destination, members=members, filter="data")


def launcher(path):
    return ("#!/bin/sh\nexport APPIMAGE_EXTRACT_AND_RUN=1\nexec " +
            shlex.quote(str(path)) + ' "$@"\n').encode()


def desktop(title, executable):
    escaped = str(executable)
    for old, new in [("\\", "\\\\"), ('"', '\\"'), ("`", "\\`"), ("$", "\\$"), ("%", "%%")]:
        escaped = escaped.replace(old, new)
    return (f'[Desktop Entry]\nType=Application\nName={title}\nExec="{escaped}"\n'
            'Terminal=false\nCategories=Utility;\nX-Personal-Desktop=true\n').encode()


def install(home, cache):
    entries = {}
    native = []
    for app in json.loads((HERE / "apps.lock.json").read_text()):
        print("Verifying", app["id"], app["version"], flush=True)
        artifact = download(app, cache)
        if app["kind"] in ("pingly", "spotify"):
            native.append((app, artifact))
            continue
        base = Path(".local/share/personal-desktop/apps") / app["id"] / app["version"]
        if app["kind"] != "appimage":
            raise ValueError("Unknown release format: " + app["kind"])
        executable = base / app["asset"]
        entries[str(executable)] = (artifact.read_bytes(), 0o755)
        binary = Path(".local/bin") / app["binary"]
        entries[str(binary)] = (launcher(home / executable), 0o755)
        entries[str(Path(".local/share/applications") / app["desktop"])] = (desktop(app["title"], home / binary), 0o644)
        if app["id"] == "task-tick":
            entries[".local/bin/tick-and-done"] = (launcher(home / binary), 0o755)
    for source in json.loads((HERE / "sources.lock.json").read_text()):
        print("Verifying runtime:", source["target"], flush=True)
        artifact = download(source, cache)
        entries[source["target"]] = (artifact.read_bytes(), source["mode"])
    entries[".local/bin/workspace-restorer"] = (launcher(home / ".local/lib/workspace-restorer/workspace-restorer"), 0o755)
    changed = deploy(home, entries, "apps")
    for app, artifact in native:
        if app["kind"] == "pingly":
            link = home / ".local/bin/pingora"
            version_dir = home / ".local/share/pingora/versions" / app["version"].removeprefix("v")
            if link.is_symlink() and link.resolve() == version_dir / "Pingora/pingora-desktop":
                print("Pingly already installed at the pinned version")
                continue
            config = json.loads((HERE / "pingly.lock.json").read_text())
            script = download(config["installer"], cache)
            with tempfile.TemporaryDirectory(prefix="pingly-assets-") as temp:
                directory = Path(temp)
                shutil.copy2(artifact, directory / app["asset"])
                for metadata in config["metadata"]:
                    shutil.copy2(download(metadata, cache), directory / metadata["name"])
                subprocess.run([sys.executable, str(script), "--tag", app["version"],
                                "--source", str(directory), "--home", str(home)], check=True,
                               env={**os.environ, "HOME": str(directory / "installer-home")})
        else:
            with tempfile.TemporaryDirectory(prefix="spotify-release-") as temp:
                unpack(artifact, Path(temp))
                scripts = list(Path(temp).rglob("release.py"))
                if len(scripts) != 1:
                    raise ValueError("Spotify release installer missing")
                directory = scripts[0].parent
                binaries = ("spotify-tui", "spotify-tui-playback")
                installed = all((home / ".local/bin" / b).is_symlink() and
                                (home / ".local/bin" / b).exists() and
                                digest((home / ".local/bin" / b).read_bytes()) == digest((directory / b).read_bytes())
                                for b in binaries)
                if installed:
                    print("Spotify TUI already matches the pinned release")
                else:
                    subprocess.run([sys.executable, str(scripts[0]), "install", "--from", str(directory),
                                    "--prefix", str(home / ".local")], check=True)
                entry = ".local/share/applications/" + app["desktop"]
                deploy(home, {entry: (desktop(app["title"], home / ".local/bin/spotify-tui"), 0o644)}, "spotify-menu")
    return changed
