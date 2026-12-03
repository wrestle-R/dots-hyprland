"""Small file transactions shared by the personal desktop installers."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile


def digest(data):
    return hashlib.sha256(data).hexdigest()


def atomic(path, data, mode=0o644):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".desktop-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(name, mode)
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def safe_target(home, relative):
    relative = Path(relative)
    if relative.is_absolute() or ".." in relative.parts:
        raise ValueError("Invalid managed path: " + str(relative))
    path = home / relative
    for part in [path, *path.parents]:
        if part == home:
            break
        if part.is_symlink():
            raise ValueError("Refusing a symlink in managed path: " + str(path))
    return path


def deploy(home, entries, namespace, originals=None):
    """Preflight all writes; back up and roll back failures; refuse unknown edits.

    Entries map home-relative paths to (bytes, permissions). State contains only
    hashes and permissions, never the contents of app databases or credentials.
    """
    home = home.resolve()
    state_dir = home / ".local/state/personal-desktop"
    safe_target(home, ".local/state/personal-desktop")
    state_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    record = safe_target(home, f".local/state/personal-desktop/{namespace}.json")
    previous = json.loads(record.read_text()) if record.exists() else {}
    changes = []
    for relative, (content, mode) in entries.items():
        path = safe_target(home, relative)
        old = path.read_bytes() if path.exists() else None
        old_mode = path.stat().st_mode & 0o777 if old is not None else None
        if old is not None and old != content:
            allowed = previous.get(str(relative), {}).get("sha256") == digest(old)
            allowed |= (originals or {}).get(str(relative)) == old
            if not allowed:
                raise ValueError("Personal file differs; no files installed: " + str(path))
        if old != content or old_mode != mode:
            changes.append((path, old, old_mode, content, mode))
    backup = None
    if changes:
        backup = Path(tempfile.mkdtemp(prefix=namespace + "-", dir=state_dir))
        backup.chmod(0o700)
        for path, old, old_mode, _, _ in changes:
            if old is not None:
                saved = backup / path.relative_to(home)
                saved.parent.mkdir(parents=True, exist_ok=True)
                saved.write_bytes(old)
                saved.chmod(old_mode)
    written = []
    try:
        for path, old, old_mode, content, mode in changes:
            safe_target(home, path.relative_to(home))
            if (path.read_bytes() if path.exists() else None) != old:
                raise ValueError("File changed during installation: " + str(path))
            written.append((path, old, old_mode))
            atomic(path, content, mode)
        current = {str(p): {"sha256": digest(data), "mode": mode}
                   for p, (data, mode) in entries.items()}
        # Retain prior ownership when a component is deselected, without deleting it.
        current = {**previous, **current}
        encoded = (json.dumps(current, indent=2, sort_keys=True) + "\n").encode()
        if not record.exists() or record.read_bytes() != encoded:
            atomic(record, encoded, 0o600)
    except BaseException:
        for path, old, mode in reversed(written):
            if old is None:
                path.unlink(missing_ok=True)
            else:
                atomic(path, old, mode)
        raise
    print(f"{namespace}: {len(changes)} files changed" + (f"; backup {backup}" if backup else ""))
    return len(changes)
