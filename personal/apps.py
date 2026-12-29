"""Install reviewed release assets without copying accounts or private state."""
from concurrent.futures import ThreadPoolExecutor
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

from common import VerifiedFile, deploy, file_digest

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
    if target.is_file():
        with target.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() == expected:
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


def launcher(path, *, appimage=False):
    script = "#!/bin/sh\n"
    if appimage:
        # Allow the runtime to mount on Arch. Avoid extracting the whole image
        # per launch, but keep extraction for hosts without usable FUSE devices.
        script += """if [ ! -c /dev/fuse ] || [ ! -r /dev/fuse ] || [ ! -w /dev/fuse ] ||
   ! { command -v fusermount >/dev/null || command -v fusermount3 >/dev/null; }; then
    export APPIMAGE_EXTRACT_AND_RUN=1
fi
"""
    return (script + "exec " + shlex.quote(str(path)) + ' "$@"\n').encode()


def desktop(title, executable, *, spotify=False):
    escaped = str(executable)
    for old, new in [("\\", "\\\\"), ('"', '\\"'), ("`", "\\`"), ("$", "\\$"), ("%", "%%")]:
        escaped = escaped.replace(old, new)
    if spotify:
        return (f'[Desktop Entry]\nType=Application\nName={title}\nExec="{escaped}" open\n'
                'Terminal=false\nStartupWMClass=spotify-tui\nCategories=AudioVideo;Audio;Player;\n'
                'X-Personal-Desktop=true\n').encode()
    return (f'[Desktop Entry]\nType=Application\nName={title}\nExec="{escaped}"\n'
            'Terminal=false\nCategories=Utility;\nX-Personal-Desktop=true\n').encode()


def install(home, cache):
    entries = {}
    native = []
    releases = json.loads((HERE / "apps.lock.json").read_text())
    sources = json.loads((HERE / "sources.lock.json").read_text())
    # Only independent downloads overlap. No deployment until all hashes pass.
    print("Checking release and runtime downloads…", flush=True)
    with ThreadPoolExecutor(max_workers=4) as pool:
        artifacts = list(pool.map(lambda item: download(item, cache), releases + sources))
    for app, artifact in zip(releases, artifacts[:len(releases)], strict=True):
        print("Verified", app["id"], app["version"], flush=True)
        if app["kind"] in ("pingly", "spotify"):
            native.append((app, artifact))
            continue
        base = Path(".local/share/personal-desktop/apps") / app["id"] / app["version"]
        if app["kind"] != "appimage":
            raise ValueError("Unknown release format: " + app["kind"])
        executable = base / app["asset"]
        entries[str(executable)] = (VerifiedFile(artifact, app["sha256"]), 0o755)
        binary = Path(".local/bin") / app["binary"]
        entries[str(binary)] = (launcher(home / executable, appimage=True), 0o755)
        entries[str(Path(".local/share/applications") / app["desktop"])] = (desktop(app["title"], home / binary), 0o644)
        if app["id"] == "task-tick":
            entries[".local/bin/tick-and-done"] = (launcher(home / binary), 0o755)
    for source, artifact in zip(sources, artifacts[len(releases):], strict=True):
        print("Verified runtime:", source["target"], flush=True)
        entries[source["target"]] = (VerifiedFile(artifact, source["sha256"]), source["mode"])
    entries[".local/bin/workspace-restorer"] = (launcher(home / ".local/lib/workspace-restorer/workspace-restorer"), 0o755)
    changed = deploy(home, entries, "apps")
    for app, artifact in native:
        if app["kind"] == "pingly":
            link = home / ".local/bin/pingora"
            version_dir = home / ".local/share/pingora/versions" / app["version"].removeprefix("v")
            if link.is_symlink() and link.resolve() == version_dir / "Pingora/pingora-desktop":
                if not link.is_file() or not os.access(link, os.X_OK):
                    raise ValueError(f"Broken Pingly installation at {version_dir}. "
                                     "Review the version directory and launcher before reinstalling.")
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
                                file_digest(home / ".local/bin" / b) == file_digest(directory / b)
                                for b in binaries)
                if installed:
                    print("Spotify TUI already matches the pinned release")
                else:
                    subprocess.run([sys.executable, str(scripts[0]), "install", "--from", str(directory),
                                    "--prefix", str(home / ".local")], check=True)
                entry = ".local/share/applications/" + app["desktop"]
                deploy(home, {entry: (desktop(app["title"], home / ".local/bin/spotify-tui", spotify=True), 0o644)}, "spotify-menu")
    return changed
