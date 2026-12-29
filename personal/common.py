"""Small file transactions shared by the personal desktop installers."""
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile


def digest(data):
    return hashlib.sha256(data).hexdigest()


def file_digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


@dataclass(frozen=True)
class VerifiedFile:
    path: Path
    sha256: str

    def copy_to(self, stream):
        # The cache can change after download verification. Check the bytes
        # we actually write before publishing the temporary file.
        checksum = hashlib.sha256()
        with self.path.open("rb") as source:
            while chunk := source.read(256 * 1024):
                checksum.update(chunk)
                stream.write(chunk)
        if checksum.hexdigest() != self.sha256:
            raise ValueError("File changed during installation: " + str(self.path))


def atomic(path, data, mode=0o644):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".desktop-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            if isinstance(data, VerifiedFile):
                data.copy_to(stream)
            else:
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

    Entries map home-relative paths to (bytes or VerifiedFile, permissions). State contains only
    hashes and permissions, never the contents of app databases or credentials.
    """
    home = home.resolve()
    state_dir = home / ".local/state/personal-desktop"
    safe_target(home, ".local/state/personal-desktop")
    state_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    record = safe_target(home, f".local/state/personal-desktop/{namespace}.json")
    previous = json.loads(record.read_text()) if record.exists() else {}
    changes = []
    current = previous.copy()
    for relative, (content, mode) in entries.items():
        path = safe_target(home, relative)
        streamed = isinstance(content, VerifiedFile)
        expected = content.sha256 if streamed else digest(content)
        current[str(relative)] = {"sha256": expected, "mode": mode}
        old = None
        old_mode = None
        if path.exists():
            old_mode = path.stat().st_mode & 0o777
            if streamed:
                old = VerifiedFile(path, file_digest(path))
                same = old.sha256 == expected
            else:
                old = path.read_bytes()
                same = old == content
            if same and old_mode == mode:
                continue
            if not same:
                checksum = old.sha256 if streamed else digest(old)
                if previous.get(str(relative), {}).get("sha256") != checksum:
                    original = (originals or {}).get(str(relative))
                    if isinstance(original, Path):
                        original = original.read_bytes() if original.is_file() else None
                    if original is None or digest(original) != checksum:
                        raise ValueError("Personal file differs; no files installed: " + str(path))
        changes.append((path, old, old_mode, content, mode))
    backup = None
    if changes:
        backup = Path(tempfile.mkdtemp(prefix=namespace + "-", dir=state_dir))
        backup.chmod(0o700)
        for path, old, old_mode, _, _ in changes:
            if old is not None:
                saved = backup / path.relative_to(home)
                saved.parent.mkdir(parents=True, exist_ok=True)
                if isinstance(old, VerifiedFile):
                    atomic(saved, old, old_mode)
                else:
                    saved.write_bytes(old)
                    saved.chmod(old_mode)
    written = []
    try:
        for path, old, old_mode, content, mode in changes:
            safe_target(home, path.relative_to(home))
            if isinstance(old, VerifiedFile):
                changed = not path.is_file() or file_digest(path) != old.sha256
                rollback = VerifiedFile(backup / path.relative_to(home), old.sha256)
            else:
                changed = (path.read_bytes() if path.exists() else None) != old
                rollback = old
            if changed or (old is not None and path.stat().st_mode & 0o777 != old_mode):
                raise ValueError("File changed during installation: " + str(path))
            atomic(path, content, mode)
            written.append((path, rollback, old_mode))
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
