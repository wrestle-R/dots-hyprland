#!/usr/bin/env python3
"""Keep pinned clipboard originals independently of rolling cliphist history."""

from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import re
import sys


PIN_ID = re.compile(r"[0-9a-f]{64}\Z")
# Cliphist IDs are unsigned integers (<= 20 decimal digits for uint64).
HISTORY_ID = re.compile(r"[0-9]{1,20}\Z")
MIME_TYPE = re.compile(
    r"[A-Za-z0-9][A-Za-z0-9!#$&^_.+-]{0,63}/[A-Za-z0-9][A-Za-z0-9!#$&^_.+-]{0,63}"
    r"(?:;[ \t]*[A-Za-z0-9_.+-]{1,32}=[A-Za-z0-9_.+-]{1,64})*\Z"
)
DEFAULT_MIME = "application/octet-stream"
MAX_MIME_LEN = 255
MAX_INDEX_BYTES = 4 * 1024 * 1024
MAX_MATCH_INPUT_CHARS = 1024 * 1024
MAX_SOURCE_ENTRY_CHARS = 65536
MAX_ENTRY_CHARS = 16384
MAX_MATCH_CANDIDATES = 32
MAX_MATCH_WORKERS = 4
MATCH_ITEM_TIMEOUT = 2.0
MATCH_TOTAL_TIMEOUT = 5.0
CLEANUP_TIMEOUT = 0.5
MAX_DECODE_BYTES = 64 * 1024 * 1024
MAX_TOTAL_DECODE_BYTES = 256 * 1024 * 1024
EXTENSIONS = {"image/png": ".png", "image/jpeg": ".jpg", "image/gif": ".gif",
              "image/webp": ".webp", "image/bmp": ".bmp", "image/tiff": ".tiff",
              "image/svg+xml": ".svg", "image/avif": ".avif"}


def sanitize_mime(value):
    if not isinstance(value, str):
        return DEFAULT_MIME
    cleaned = value.strip()
    if not cleaned or len(cleaned) > MAX_MIME_LEN or not MIME_TYPE.fullmatch(cleaned):
        return DEFAULT_MIME
    return cleaned


def _valid_history_id(identifier):
    return isinstance(identifier, str) and HISTORY_ID.fullmatch(identifier) is not None


def _valid_source_entry(source_entry):
    return isinstance(source_entry, str) and bool(source_entry) and len(source_entry) <= MAX_ENTRY_CHARS


def _item_sources(item):
    sources = item.get("sources")
    if not isinstance(sources, list):
        return []
    return [source for source in sources if _valid_source_entry(source)]


def _encode_index(items):
    payload = {"version": 1, "items": items}
    encoded = (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    if len(encoded) <= MAX_INDEX_BYTES:
        return encoded
    encoded = (json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
    if len(encoded) <= MAX_INDEX_BYTES:
        return encoded
    encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(encoded) <= MAX_INDEX_BYTES:
        return encoded
    raise PinError("The pinned clipboard index is full; unpin an item before saving more.")


class _CancelSignal:
    """Async-signal-safe cancellation flag with a non-inheritable wakeup pipe."""

    def __init__(self, parent=None):
        self._cancelled = False
        self._parent = parent
        self._read_fd, self._write_fd = os.pipe()
        os.set_blocking(self._read_fd, False)
        os.set_blocking(self._write_fd, False)
        os.set_inheritable(self._read_fd, False)
        os.set_inheritable(self._write_fd, False)

    @property
    def read_fd(self):
        return self._read_fd

    @property
    def has_poll_parent(self):
        return self._parent is not None

    def is_set(self):
        return self._cancelled or (self._parent is not None and self._parent.is_set())

    def set(self):
        was = self._cancelled
        self._cancelled = True
        if not was:
            fd = self._write_fd
            if fd >= 0:
                try:
                    os.write(fd, b"\x01")
                except OSError:
                    pass

    def close(self):
        for attr in ("_read_fd", "_write_fd"):
            fd = getattr(self, attr)
            setattr(self, attr, -1)
            if fd >= 0:
                try:
                    os.close(fd)
                except OSError:
                    pass


class _ProcessTracker:
    """Track active decoder subprocesses for race-free cancellation."""

    def __init__(self):
        import threading
        self._lock = threading.Lock()
        self._cancelled = False
        self._processes = {}

    def add(self, process, proc_lock):
        with self._lock:
            if self._cancelled:
                return False
            self._processes[process] = proc_lock
            return True

    def remove(self, process):
        with self._lock:
            self._processes.pop(process, None)

    def kill_all(self):
        with self._lock:
            self._cancelled = True
            items = list(self._processes.items())
        for process, proc_lock in items:
            with proc_lock:
                _kill_process_group(process)


def _kill_process_group(process):
    import signal
    if process.returncode is not None:
        return
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    except OSError:
        try:
            process.kill()
        except OSError:
            pass


def _close_process_pipes(process):
    for pipe in (process.stdin, process.stdout, process.stderr):
        if pipe is not None:
            try:
                pipe.close()
            except OSError:
                pass


def _poll_process(process, deadline, proc_lock=None, cancel=None):
    import select
    import time
    delay = 0.002
    cancel_fd = getattr(cancel, "read_fd", None)
    while True:
        if proc_lock is not None:
            with proc_lock:
                code = process.poll()
        else:
            code = process.poll()
        if code is not None:
            return code
        if cancel is not None and cancel.is_set():
            return None
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return None
        sleep_for = min(delay, remaining)
        if cancel is not None:
            sleep_for = min(sleep_for, 0.05)
        if cancel_fd is not None and cancel_fd >= 0:
            try:
                ready, _, _ = select.select([cancel_fd], [], [], sleep_for)
                if ready:
                    return None
            except (OSError, ValueError):
                time.sleep(sleep_for)
        else:
            time.sleep(sleep_for)
        delay = min(delay * 2, 0.02)


class PinError(Exception):
    pass


def atomic_write(path, data):
    import tempfile
    fd, name = tempfile.mkstemp(prefix=".pin-", dir=path.parent)
    replaced = False
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(name, 0o600)
        os.replace(name, path)
        replaced = True
    finally:
        if not replaced:
            try:
                os.unlink(name)
            except OSError:
                pass


def history_digest(
    identifier,
    *,
    timeout=5.0,
    deadline=None,
    max_bytes=MAX_DECODE_BYTES,
    cleanup_timeout=CLEANUP_TIMEOUT,
    cancel=None,
    reserve_bytes=None,
    tracker=None,
):
    """Verify full cliphist output without holding an image in memory."""
    import hashlib
    import selectors
    import subprocess
    import threading
    import time

    if not _valid_history_id(identifier):
        return None
    if cancel is not None and cancel.is_set():
        return None
    now = time.monotonic()
    effective_deadline = now + max(0.0, timeout)
    if deadline is not None:
        effective_deadline = min(effective_deadline, deadline)
    if effective_deadline <= now:
        return None

    payload = identifier.encode("ascii")
    digest = hashlib.sha256()
    proc_lock = threading.Lock()
    process = subprocess.Popen(
        ["cliphist", "decode"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    abort = True
    try:
        if tracker is not None and not tracker.add(process, proc_lock):
            return None
        if cancel is not None and cancel.is_set():
            return None

        stdin_fd = process.stdin.fileno()
        stdout_fd = process.stdout.fileno()
        os.set_blocking(stdin_fd, False)
        os.set_blocking(stdout_fd, False)
        write_offset = 0
        bytes_read = 0
        stdin_open = True
        stdout_open = True

        cancel_fd = getattr(cancel, "read_fd", None)
        use_cancel_fd = cancel_fd is not None and cancel_fd >= 0
        with selectors.DefaultSelector() as selector:
            selector.register(stdin_fd, selectors.EVENT_WRITE)
            selector.register(stdout_fd, selectors.EVENT_READ)
            if use_cancel_fd:
                selector.register(cancel_fd, selectors.EVENT_READ)
            while stdin_open or stdout_open:
                if cancel is not None and cancel.is_set():
                    return None
                remaining = effective_deadline - time.monotonic()
                if remaining <= 0:
                    raise subprocess.TimeoutExpired(process.args, timeout)
                if cancel is not None and (not use_cancel_fd or getattr(cancel, "has_poll_parent", False)):
                    wait_slice = min(remaining, 0.05)
                else:
                    wait_slice = remaining
                events = selector.select(wait_slice)
                if not events:
                    if cancel is not None and cancel.is_set():
                        return None
                    if time.monotonic() >= effective_deadline:
                        raise subprocess.TimeoutExpired(process.args, timeout)
                    continue
                for key, _ in events:
                    if use_cancel_fd and key.fd == cancel_fd:
                        return None
                    if key.fd == stdin_fd and stdin_open:
                        try:
                            written = os.write(stdin_fd, payload[write_offset:])
                            write_offset += written
                        except BlockingIOError:
                            continue
                        except OSError:
                            selector.unregister(stdin_fd)
                            try:
                                process.stdin.close()
                            except OSError:
                                pass
                            stdin_open = False
                            continue
                        if write_offset >= len(payload):
                            selector.unregister(stdin_fd)
                            try:
                                process.stdin.close()
                            except OSError:
                                pass
                            stdin_open = False
                    elif key.fd == stdout_fd and stdout_open:
                        try:
                            chunk = os.read(stdout_fd, 65536)
                        except BlockingIOError:
                            continue
                        except OSError:
                            return None
                        if not chunk:
                            selector.unregister(stdout_fd)
                            stdout_open = False
                        else:
                            if bytes_read + len(chunk) > max_bytes:
                                return None
                            if reserve_bytes is not None and not reserve_bytes(len(chunk)):
                                return None
                            bytes_read += len(chunk)
                            digest.update(chunk)

        code = _poll_process(process, effective_deadline, proc_lock=proc_lock, cancel=cancel)
        if code is None:
            if cancel is not None and cancel.is_set():
                return None
            raise subprocess.TimeoutExpired(process.args, timeout)
        abort = False
        if code != 0:
            return None
        return digest.hexdigest()
    finally:
        if abort:
            with proc_lock:
                _kill_process_group(process)
        _close_process_pipes(process)
        if process.returncode is None:
            _poll_process(process, time.monotonic() + max(0.0, cleanup_timeout), proc_lock=proc_lock)
        if tracker is not None:
            tracker.remove(process)


class PinStore:
    def __init__(self, root=None):
        self.root = Path(root) if root is not None else Path(os.environ.get("CLIPBOARD_PIN_ROOT", str(Path.home() / "clipboard/pinned")))

    @contextmanager
    def locked(self, write=False):
        if write:
            self.root.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
            self.root.chmod(0o700)
        if not self.root.exists():
            yield False
            return
        with (self.root / ".lock").open("a") as lock:
            os.chmod(self.root / ".lock", 0o600)
            fcntl.flock(lock, fcntl.LOCK_EX if write else fcntl.LOCK_SH)
            yield True

    def load(self, *, include_paths=False):
        import stat
        path = self.root / "index.json"
        if not path.exists():
            return []
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
            try:
                if not stat.S_ISREG(os.fstat(fd).st_mode):
                    raise ValueError("index is not a regular file")
                with os.fdopen(fd, "rb") as handle:
                    fd = -1
                    raw = handle.read(MAX_INDEX_BYTES + 1)
            finally:
                if fd >= 0:
                    os.close(fd)
            if len(raw) > MAX_INDEX_BYTES:
                raise PinError("The pinned clipboard index is too large; it has been left untouched.")
            index = json.loads(raw.decode("utf-8"))
            if not isinstance(index, dict):
                raise ValueError()
            version = index["version"]
            items = index["items"]
            if type(version) is not int or version != 1 or not isinstance(items, list):
                raise ValueError()
            resolved_root = self.root.resolve()
            for item in items:
                if not isinstance(item, dict):
                    raise ValueError()
                item_id = item.get("id")
                if not isinstance(item_id, str) or not PIN_ID.fullmatch(item_id):
                    raise ValueError()
                path = self.content_path(item, resolved_root)
                if include_paths:
                    item["path"] = str(path)
            return items
        except (ValueError, KeyError, TypeError, RecursionError) as error:
            raise PinError("The pinned clipboard index is invalid; it has been left untouched.") from error

    def content_path(self, item, resolved_root=None):
        file_name = item["file"]
        if not isinstance(file_name, str) or not file_name or "\0" in file_name or len(file_name) > 255:
            raise PinError("Invalid pinned file path.")
        relative = Path(file_name)
        if relative.is_absolute() or len(relative.parts) != 2 or relative.parts[0] not in ("text", "images", "files"):
            raise PinError("Invalid pinned file path.")
        if not relative.name.startswith(item["id"] + ".") or ".." in relative.parts:
            raise PinError("Invalid pinned file name.")
        path = self.root / relative
        if (resolved_root or self.root.resolve()) not in path.resolve().parents:
            raise PinError("Pinned file points outside the clipboard folder.")
        return path

    def save(self, items):
        atomic_write(self.root / "index.json", _encode_index(items))

    def _index_references_id(self, identifier):
        try:
            return any(item["id"] == identifier for item in self.load())
        except (PinError, OSError):
            # Fail safe: never unlink a payload unless we can confirm it is unreferenced.
            return True

    def list(self):
        with self.locked() as exists:
            if not exists:
                return []
            return self.load(include_paths=True)

    def pin(self, data, source_entry=""):
        return self._stage_pin(lambda stream: stream.write(data), source_entry)

    def pin_history(self, identifier, source_entry):
        if not _valid_history_id(identifier):
            raise PinError("Invalid history item.")
        if not isinstance(source_entry, str) or len(source_entry) > MAX_SOURCE_ENTRY_CHARS:
            raise PinError("History entry metadata is too large.")

        def decode(stream):
            import subprocess
            try:
                subprocess.run(["cliphist", "decode"], input=identifier.encode("ascii"), stdout=stream,
                               stderr=subprocess.DEVNULL, timeout=10, check=True)
            except (OSError, subprocess.SubprocessError) as error:
                raise PinError("Could not pin this history item. It may have been removed.") from error

        return self._stage_pin(decode, source_entry)

    def _stage_pin(self, write, source_entry):
        import tempfile

        # Write once on the destination filesystem. Don't block readers during
        # decoding, and never publish incomplete output from a failed decoder.
        with self.locked(write=True):
            fd, name = tempfile.mkstemp(prefix=".pin-", dir=self.root)
        try:
            with os.fdopen(fd, "w+b") as stream:
                write(stream)
                stream.flush()
                os.fsync(stream.fileno())
                stream.seek(0)
                return self._commit_pin(stream, Path(name), source_entry)
        finally:
            Path(name).unlink(missing_ok=True)

    def _commit_pin(self, stream, staged, source_entry):
        import codecs
        import subprocess
        import hashlib
        from datetime import datetime, timezone

        try:
            mime = sanitize_mime(subprocess.run(["file", "--brief", "--mime-type", "-"], stdin=stream,
                                                capture_output=True, timeout=10, check=True).stdout.decode())
        except (OSError, subprocess.SubprocessError, UnicodeError):
            mime = DEFAULT_MIME
        stream.seek(0)
        hasher = hashlib.sha256()
        length = 0
        decoder = codecs.getincrementaldecoder("utf-8")()
        text = None if mime.startswith("image/") else ""
        while True:
            chunk = stream.read(128 * 1024)
            hasher.update(chunk)
            length += len(chunk)
            if text is not None:
                if b"\0" in chunk:
                    text = None
                else:
                    try:
                        # Validate the entire stream, retaining only the preview.
                        part = decoder.decode(chunk, final=not chunk)
                        text += part[:300 - len(text)]
                    except UnicodeDecodeError:
                        text = None
            if not chunk:
                break
        digest = hasher.hexdigest()
        if text is not None:
            mime = "text/plain;charset=utf-8"
        category = "images" if mime.startswith("image/") else ("text" if text is not None else "files")
        extension = EXTENSIONS.get(mime, ".txt" if text is not None else ".bin")
        preview = " ".join(text[:300].split())[:120] if text is not None else f"{mime} · {length:,} bytes"
        clean_source = source_entry if _valid_source_entry(source_entry) else ""
        with self.locked(write=True):
            items = self.load()
            existing = next((item for item in items if item["id"] == digest), None)
            created_dir = False
            directory = None
            target_existed = False
            target_replaced = False
            target = None
            if existing:
                sources = _item_sources(existing)
                if clean_source and clean_source not in sources:
                    existing["sources"] = (sources + [clean_source])[-32:]
                elif existing.get("sources") != sources:
                    existing["sources"] = sources
                target = self.content_path(existing)
                _encode_index(items)
                target_existed = os.path.lexists(target)
                # Re-pinning can repair a missing content file without losing the pin.
                os.replace(staged, target)
                target_replaced = True
            else:
                directory = self.root / category
                relative = f"{category}/{digest}{extension}"
                target = self.content_path({"id": digest, "file": relative})
                items.insert(0, {"id": digest, "file": relative, "mime": mime,
                                 "preview": preview or "Empty text", "bytes": length,
                                 "created_at": datetime.now(timezone.utc).isoformat(),
                                 "sources": [clean_source] if clean_source else []})
                _encode_index(items)
                if not directory.exists():
                    directory.mkdir(exist_ok=True, mode=0o700)
                    created_dir = True
                target_existed = os.path.lexists(target)
                os.replace(staged, target)
                target_replaced = True
            try:
                self.save(items)
            except BaseException:
                if existing is None and not target_existed and target_replaced and not self._index_references_id(digest):
                    try:
                        target.unlink(missing_ok=True)
                    except OSError:
                        pass
                    if created_dir and directory is not None:
                        try:
                            directory.rmdir()
                        except OSError:
                            pass
                raise
        return digest

    @contextmanager
    def snapshot(self, identifier):
        """Expose only a complete, verified snapshot, even if the original changes."""
        import hashlib

        if not PIN_ID.fullmatch(identifier):
            raise PinError("Invalid pinned item.")
        with os.fdopen(os.memfd_create("clipboard-pin"), "w+b") as payload:
            with self.locked() as exists:
                item = next((item for item in self.load() if item["id"] == identifier), None) if exists else None
                if item is None:
                    raise PinError("This item is no longer pinned.")
                digest = hashlib.sha256()
                try:
                    with self.content_path(item).open("rb") as source:
                        while chunk := source.read(128 * 1024):
                            digest.update(chunk)
                            payload.write(chunk)
                except OSError as error:
                    raise PinError("The pinned file is missing or unreadable.") from error
                if digest.hexdigest() != identifier:
                    raise PinError("The pinned file has changed. Re-pin the original item before pasting.")
            payload.seek(0)
            yield payload, sanitize_mime(item.get("mime"))

    def read(self, identifier):
        with self.snapshot(identifier) as (payload, mime):
            return payload.read(), mime

    def unpin(self, identifier):
        if not PIN_ID.fullmatch(identifier):
            raise PinError("Invalid pinned item.")
        with self.locked(write=True):
            items = self.load()
            removed = next((item for item in items if item["id"] == identifier), None)
            self.save([item for item in items if item["id"] != identifier])
            if removed:
                self.content_path(removed).unlink(missing_ok=True)

    def match_history(self, entries, decode=None, *, cancel=None):
        if cancel is not None and cancel.is_set():
            return {}
        with self.locked() as exists:
            items = self.load() if exists else []
        if not items or (cancel is not None and cancel.is_set()):
            return {}
        identifiers = {item["id"] for item in items}
        previews = {source.split("\t", 1)[1] for item in items
                    for source in _item_sources(item) if "\t" in source}
        if not previews:
            return {}
        candidates = []
        unique_ids = []
        seen_ids = set()
        for entry in entries:
            if not isinstance(entry, str) or len(entry) > MAX_ENTRY_CHARS:
                continue
            identifier, separator, preview = entry.partition("\t")
            if not separator or preview not in previews or not _valid_history_id(identifier):
                continue
            if identifier not in seen_ids:
                if len(unique_ids) >= MAX_MATCH_CANDIDATES:
                    continue
                seen_ids.add(identifier)
                unique_ids.append(identifier)
            candidates.append((entry, identifier))
        if not unique_ids or (cancel is not None and cancel.is_set()):
            return {}

        # Listing pins or missing every preview needs no decoder machinery.
        import hashlib
        import selectors
        import subprocess
        import threading
        import time

        total_deadline = time.monotonic() + MATCH_TOTAL_TIMEOUT
        owns_cancel = not isinstance(cancel, _CancelSignal)
        cancel_signal = cancel if not owns_cancel else _CancelSignal(parent=cancel)
        tracker = _ProcessTracker()
        bytes_lock = threading.Lock()
        total_bytes = [0]

        def reserve_bytes(count):
            with bytes_lock:
                if total_bytes[0] + count > MAX_TOTAL_DECODE_BYTES:
                    cancel_signal.set()
                    return False
                total_bytes[0] += count
                return True

        def resolve(identifier):
            if cancel_signal.is_set() or time.monotonic() >= total_deadline:
                return identifier, None
            try:
                if decode is not None:
                    raw = decode(identifier)
                    if len(raw) > MAX_DECODE_BYTES or not reserve_bytes(len(raw)):
                        return identifier, None
                    return identifier, hashlib.sha256(raw).hexdigest()
                return identifier, history_digest(
                    identifier,
                    timeout=MATCH_ITEM_TIMEOUT,
                    deadline=total_deadline,
                    max_bytes=MAX_DECODE_BYTES,
                    cleanup_timeout=CLEANUP_TIMEOUT,
                    cancel=cancel_signal,
                    reserve_bytes=reserve_bytes,
                    tracker=tracker,
                )
            except (OSError, subprocess.SubprocessError):
                return identifier, None  # The rolling history may have removed this item during refresh.

        digests = {}
        try:
            if len(unique_ids) == 1 or decode is not None:
                for identifier in unique_ids:
                    if cancel_signal.is_set() or time.monotonic() >= total_deadline:
                        cancel_signal.set()
                        break
                    ident, digest = resolve(identifier)
                    digests[ident] = digest
            else:
                from concurrent.futures import ThreadPoolExecutor, wait
                workers = min(MAX_MATCH_WORKERS, len(unique_ids))
                pool = ThreadPoolExecutor(max_workers=workers)
                wake_r, wake_w = os.pipe()
                os.set_blocking(wake_r, False)
                os.set_blocking(wake_w, False)
                os.set_inheritable(wake_r, False)
                os.set_inheritable(wake_w, False)

                def _notify_done(_future):
                    try:
                        os.write(wake_w, b"\x01")
                    except OSError:
                        pass

                pending = set()
                next_index = 0
                try:
                    with selectors.DefaultSelector() as selector:
                        selector.register(wake_r, selectors.EVENT_READ)
                        selector.register(cancel_signal.read_fd, selectors.EVENT_READ)
                        while next_index < len(unique_ids) or pending:
                            while next_index < len(unique_ids) and len(pending) < workers:
                                if cancel_signal.is_set() or time.monotonic() >= total_deadline:
                                    cancel_signal.set()
                                    break
                                future = pool.submit(resolve, unique_ids[next_index])
                                future.add_done_callback(_notify_done)
                                pending.add(future)
                                next_index += 1
                            if cancel_signal.is_set():
                                break
                            if not pending:
                                break
                            done = {future for future in pending if future.done()}
                            if not done:
                                remaining = total_deadline - time.monotonic()
                                if remaining <= 0:
                                    cancel_signal.set()
                                    break
                                wait_slice = min(remaining, 0.05) if cancel_signal.has_poll_parent else remaining
                                events = selector.select(wait_slice)
                                if cancel_signal.is_set():
                                    break
                                if not events:
                                    if time.monotonic() >= total_deadline:
                                        cancel_signal.set()
                                        break
                                    continue
                                for key, _ in events:
                                    if key.fd == cancel_signal.read_fd:
                                        cancel_signal.set()
                                        break
                                    if key.fd == wake_r:
                                        try:
                                            os.read(wake_r, 4096)
                                        except OSError:
                                            pass
                                if cancel_signal.is_set():
                                    break
                                done = {future for future in pending if future.done()}
                            pending.difference_update(done)
                            for future in done:
                                ident, digest = future.result()
                                digests[ident] = digest
                    if pending:
                        cancel_signal.set()
                        tracker.kill_all()
                        wait(pending, timeout=CLEANUP_TIMEOUT)
                finally:
                    cancel_signal.set()
                    tracker.kill_all()
                    pool.shutdown(wait=True, cancel_futures=True)
                    for fd in (wake_r, wake_w):
                        try:
                            os.close(fd)
                        except OSError:
                            pass
        finally:
            if owns_cancel:
                cancel_signal.close()

        matches = {}
        for entry, identifier in candidates:
            digest = digests.get(identifier)
            if digest in identifiers:
                matches[entry] = digest
        return matches


def arguments():
    # These two commands run on picker open and never take an identifier.
    if sys.argv[1:] in (["list"], ["match"]):
        return sys.argv[1], None

    if len(sys.argv) == 3 and sys.argv[1] in ("read", "copy", "copy-for-paste") and PIN_ID.fullmatch(sys.argv[2]):
        return sys.argv[1], sys.argv[2]

    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("list", "pin", "unpin", "read", "copy", "copy-for-paste", "match"))
    parser.add_argument("identifier", nargs="?")
    args = parser.parse_args()
    if args.command not in ("list", "match") and not args.identifier:
        parser.error("This command requires an item ID.")
    return args.command, args.identifier


def _read_bounded_stdin(limit, message):
    data = sys.stdin.read(limit + 1)
    if len(data) > limit:
        raise PinError(message)
    return data


def main():
    command, identifier = arguments()
    store = PinStore()
    try:
        if command == "match":
            import signal
            raw = _read_bounded_stdin(MAX_MATCH_INPUT_CHARS, "Clipboard history input is too large.")
            cancel = _CancelSignal()
            previous_sigterm = signal.getsignal(signal.SIGTERM)

            def _on_sigterm(_signum, _frame):
                cancel.set()

            signal.signal(signal.SIGTERM, _on_sigterm)
            try:
                matches = store.match_history(raw.splitlines(), cancel=cancel)
                if cancel.is_set():
                    return 128 + signal.SIGTERM
                print(json.dumps(matches, ensure_ascii=False))
                return 0
            finally:
                signal.signal(signal.SIGTERM, previous_sigterm)
                cancel.close()
        if command == "pin":
            source_entry = _read_bounded_stdin(MAX_SOURCE_ENTRY_CHARS, "History entry metadata is too large.")
            store.pin_history(identifier, source_entry)
        elif command == "unpin":
            store.unpin(identifier)
        elif command in ("read", "copy", "copy-for-paste"):
            with store.snapshot(identifier) as (payload, mime):
                if command == "read":
                    import shutil
                    shutil.copyfileobj(payload, sys.stdout.buffer, 128 * 1024)
                elif command == "copy-for-paste":
                    # Keep wl-copy's type detection and the paste helper's timeout.
                    # Replacing this process also avoids passing a second full copy.
                    os.dup2(payload.fileno(), 0)
                    os.execvp("wl-copy", ["wl-copy"])
                else:
                    import subprocess
                    try:
                        subprocess.run(["wl-copy", "--type", mime], stdin=payload, check=True,
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
                    except subprocess.SubprocessError as error:
                        raise PinError("Pinned clipboard operation failed.") from error
            return 0
        print(json.dumps(store.list(), ensure_ascii=False))
    except (PinError, OSError) as error:
        message = str(error) if isinstance(error, PinError) else "Pinned clipboard operation failed."
        if command not in ("read", "copy-for-paste", "match"):
            try:
                import subprocess
                subprocess.Popen(["notify-send", "-a", "Clipboard", "Clipboard", message],
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except OSError:
                pass
        print(message, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
