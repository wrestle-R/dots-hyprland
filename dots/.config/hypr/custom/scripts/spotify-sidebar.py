#!/usr/bin/env python3
"""Personal sidebar adapter for the installed Spotify TUI. No account credentials."""

import json
import os
import socket
import stat
import sys
import time


LIMIT = 256 * 1024


class PlayerError(Exception):
    pass


def runtime_dir():
    return os.path.join(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}"), "spotify-tui")


def request(method, params=None, path=None, timeout=3):
    path = path or os.path.join(runtime_dir(), "player.sock")
    try:
        info = os.stat(path)
        if info.st_uid != os.getuid() or not stat.S_ISSOCK(info.st_mode):
            raise PlayerError("Playback socket is unavailable")
        import uuid
        request_id = uuid.uuid4().hex
        deadline = time.monotonic() + timeout
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
            connection.settimeout(timeout)
            connection.connect(str(path))
            connection.sendall((json.dumps({"version": 1, "id": request_id,
                                           "method": method, "params": params}) + "\n").encode())
            data = bytearray()
            while b"\n" not in data:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError()
                connection.settimeout(remaining)
                chunk = connection.recv(min(4096, LIMIT + 1 - len(data)))
                if not chunk:
                    raise PlayerError("Playback connection closed")
                data.extend(chunk)
                if len(data) > LIMIT:
                    raise PlayerError("Playback response is too large")
            response = json.loads(data.split(b"\n", 1)[0])
            if not isinstance(response, dict) or response.get("version") != 1 or response.get("id") != request_id:
                raise PlayerError("Playback protocol changed; update the sidebar adapter")
            if response.get("error"):
                raise PlayerError("Playback command failed. Open the player and press c to reconnect")
            return response.get("result")
    except FileNotFoundError as error:
        raise PlayerError("Player is closed. Open Spotify TUI to start listening") from error
    except (OSError, ValueError, TypeError) as error:
        raise PlayerError("Player is not responding. Open it and press c to reconnect") from error


def clean_text(value):
    return "".join(c for c in str(value or "") if c.isprintable())[:500]


def number(value, maximum):
    return max(0, min(maximum, value)) if type(value) is int else 0


def state(path=None):
    try:
        result = request("state", path=path)
        if not isinstance(result, dict) or not isinstance(result.get("status"), str):
            raise PlayerError("Playback state is unavailable")
        duration = number(result.get("duration_ms"), 86400000)
        return {"ok": True, "connected": result.get("connected") is True,
                "logged_in": result.get("logged_in") is True,
                "status": clean_text(result["status"]),
                "title": clean_text(result.get("title")), "artist": clean_text(result.get("artist")),
                "position_ms": number(result.get("position_ms"), duration), "duration_ms": duration,
                "volume": number(result.get("volume"), 100),
                "needs_reconnect": bool(result.get("error"))}
    except PlayerError as error:
        return {"ok": False, "message": str(error)}


def executable():
    import shutil
    from pathlib import Path
    installed = Path.home() / ".local/bin/spotify-tui"
    found = str(installed) if installed.is_file() else shutil.which("spotify-tui")
    if not found:
        raise PlayerError("Install Spotify TUI first; see the sidebar setup guide")
    return found


def launch_terminal(terminal, binary):
    import subprocess
    # Subscribe before Kitty starts so a fast map cannot be missed. The launch
    # lock is released only after the player is visible to the next lookup.
    with socket.socket(socket.AF_UNIX) as events:
        try:
            from hypr_snapshot import endpoint, read
            events.settimeout(0.2)
            events.connect(endpoint(".socket2.sock"))
            watching = True
        except (ImportError, OSError):
            watching = False

        subprocess.Popen([terminal, "--class", "spotify-tui", "--title", "Spotify TUI", binary],
                         start_new_session=True, stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        deadline = time.monotonic() + 1.5
        pending = b""
        while watching and (remaining := deadline - time.monotonic()) > 0:
            try:
                events.settimeout(remaining)
                chunk = events.recv(65536)
                if not chunk:
                    break
                *lines, pending = (pending + chunk).split(b"\n")
                if any(line.startswith(b"openwindow>>") for line in lines):
                    if any(w.get("class") == "spotify-tui" and w.get("mapped") for w in read("clients")):
                        return
            except (OSError, ValueError):
                break
        time.sleep(max(0, deadline - time.monotonic()))


def open_player():
    """Focus an existing TUI window, otherwise launch the downloaded installation."""
    import fcntl
    import re
    import shutil
    import subprocess
    from pathlib import Path

    binary = executable()
    directory = Path(runtime_dir())
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (directory / "sidebar-open.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if shutil.which("hyprctl"):
            try:
                try:
                    from hypr_snapshot import read
                    clients = read("clients")
                except (ImportError, OSError, ValueError):
                    clients = json.loads(subprocess.check_output(["hyprctl", "-j", "clients"], timeout=3))
                for client in clients:
                    address = client.get("address", "")
                    if client.get("class") == "spotify-tui" and re.fullmatch(r"0x[0-9a-fA-F]+", address):
                        command = f'hl.dsp.focus({{window="address:{address}"}})'
                        focused = subprocess.check_output(["hyprctl", "dispatch", command],
                                                          timeout=3, stderr=subprocess.DEVNULL, text=True)
                        if focused.strip() != "ok":
                            raise PlayerError("Could not focus the existing player. Switch to its workspace")
                        return
            except (OSError, ValueError, subprocess.SubprocessError) as error:
                raise PlayerError("Could not inspect player windows. Try opening it from your terminal") from error
        terminal = shutil.which("kitty")
        if not terminal:
            raise PlayerError("Kitty is required to open the player on this setup")
        launch_terminal(terminal, binary)


def watch():
    last = None
    try:
        while True:
            result = state()
            if result != last:
                print(json.dumps(result), flush=True)
                last = result
            time.sleep(1)
    except (BrokenPipeError, KeyboardInterrupt):
        return 0


def main():
    if sys.argv[1:] == ["watch"]:
        return watch()

    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("state", "watch", "open", "toggle_pause", "next", "previous", "seek"))
    parser.add_argument("value", nargs="?", type=int)
    args = parser.parse_args()
    try:
        if args.action == "watch":
            return watch()
        elif args.action == "state":
            print(json.dumps(state()))
        elif args.action == "open":
            open_player()
            print(json.dumps({"ok": True}))
        else:
            params = None
            if args.action == "seek":
                if args.value is None or not 0 <= args.value <= 86400000:
                    raise PlayerError("Seek position must be between 0 and 86400000 milliseconds")
                params = {"position_ms": args.value}
            request(args.action, params, timeout=9)
            print(json.dumps({"ok": True}))
    except PlayerError as error:
        print(json.dumps({"ok": False, "message": str(error)}))
        return 1
    except (BrokenPipeError, KeyboardInterrupt):
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
