#!/usr/bin/env python3
"""Paste cliphist items into the window captured before opening the picker."""

import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import socket
import subprocess
import sys
import time


ADDRESS = re.compile(r"0x[1-9a-f][0-9a-f]{0,15}\Z")
TERMINAL = re.compile(
    r"(^|[._-])(kitty|alacritty|foot(client)?|wezterm|ghostty|konsole|terminal|"
    r"gnome-terminal|xfce4-terminal|qterminal|tilix|terminator|termite|"
    r"xterm|uxterm|urxvt|rxvt|st|rio|contour|sakura|guake|yakuake|ptyxis|kgx|warp)([._-]|$)",
    re.IGNORECASE,
)


class PasteError(Exception):
    pass


def run(argv, **kwargs):
    try:
        return subprocess.run(argv, timeout=5, check=True, **kwargs)
    except (OSError, subprocess.SubprocessError) as error:
        raise PasteError(f"{argv[0]} failed; automatic paste stopped.") from error


def hypr(command, *args):
    if not args:
        try:
            from hypr_snapshot import read
            return read(command)
        except (ImportError, OSError, ValueError, KeyError):
            pass
    try:
        return json.loads(run(["hyprctl", "-j", command, *args], capture_output=True).stdout)
    except (ValueError, UnicodeError) as error:
        raise PasteError("Could not read the Hyprland session.") from error


def valid_target(target):
    return (
        isinstance(target, dict)
        and isinstance(target.get("address"), str)
        and ADDRESS.fullmatch(target["address"])
        and type(target.get("pid")) is int
        and 0 < target["pid"] <= 2147483647
        and isinstance(target.get("stableId"), str)
        and re.fullmatch(r"[0-9a-f]{1,16}", target["stableId"]) is not None
    )


def same_window(window, target):
    return all(window.get(key) == target.get(key) for key in ("address", "pid", "stableId"))


def find_target(target):
    if not valid_target(target):
        raise PasteError("No original window was captured. The item is copied; paste it manually.")
    for window in hypr("clients"):
        if window.get("mapped") and same_window(window, target):
            return window
    raise PasteError("The original window has closed. The item is copied; paste it manually.")


def paste_mods(window):
    terminal = any(TERMINAL.search(window.get(key, "")) for key in ("class", "initialClass"))
    return "CTRL SHIFT" if terminal else "CTRL"


def deliver(target, window):
    if not valid_target(target) or not same_window(window, target):
        raise PasteError("Invalid paste destination. Paste manually.")
    # Eval returns "ok" even for a false Lua result. Only acknowledge a successful
    # address-bound dispatch, in the same compositor callback as the final checks.
    receipt = secrets.token_hex(16)
    command = f"""
local w = hl.get_active_window()
if not w or not w.active or not w.mapped or not w.visible or w.hidden or not w.accepts_input
   or w.address ~= "{target['address']}" or w.pid ~= {target['pid']}
   or w.stable_id ~= "{target['stableId']}" then return end
for _, layer in ipairs(hl.get_layers()) do
    if layer.mapped and (layer.namespace == "quickshell:overview"
        or layer.namespace == "quickshell:wStartMenu") then return end
end
local result = hl.dispatch(hl.dsp.send_shortcut({{
    window = "address:{target['address']}", mods = "{paste_mods(window)}", key = "v"
}}))
if result.ok == true then hl.dispatch(hl.dsp.event("{receipt}")) end
"""
    path = Path(os.environ["XDG_RUNTIME_DIR"]) / "hypr" / os.environ["HYPRLAND_INSTANCE_SIGNATURE"] / ".socket2.sock"
    try:
        with socket.socket(socket.AF_UNIX) as events:
            events.settimeout(0.5)
            events.connect(str(path))
            run(["hyprctl", "eval", command], capture_output=True)
            # One short-lived reader, bounded even if events arrive continuously.
            expected = b"custom>>" + receipt.encode()
            deadline = time.monotonic() + 0.5
            pending = b""
            for _ in range(64):
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                events.settimeout(remaining)
                chunk = events.recv(4096)
                if not chunk:
                    break
                *lines, pending = (pending + chunk).split(b"\n")
                if expected in lines:
                    return
    except (OSError, PasteError):
        pass
    raise PasteError("Could not confirm automatic paste. Item copied. Check the destination before pasting manually.")


def overview_visible():
    layers = hypr("layers")
    return any(
        surface.get("namespace") in ("quickshell:overview", "quickshell:wStartMenu")
        for monitor in layers.values()
        for surfaces in monitor.get("levels", {}).values()
        for surface in surfaces
    )


def wait_for_target(target):
    # The QML picker has been hidden, but wait for the compositor to unmap its layer.
    deadline = time.monotonic() + 1.5
    while overview_visible():
        if time.monotonic() >= deadline:
            raise PasteError("The clipboard is still open. The item is copied; paste it manually.")
        time.sleep(0.025)
    if not valid_target(target):
        raise PasteError("No original window was captured. The item is copied; paste it manually.")
    # The active snapshot includes identity, mapping and class. Only scan the
    # full client list if focus has yet to return and the target may be gone.
    window = hypr("activewindow")
    if not same_window(window, target):
        find_target(target)
    while not same_window(window, target):
        if time.monotonic() >= deadline:
            raise PasteError("Could not focus the original window. The item is copied; paste it manually.")
        time.sleep(0.025)
        window = hypr("activewindow")
    if not window.get("mapped"):
        raise PasteError("The original window has closed. The item is copied; paste it manually.")
    time.sleep(0.08)
    # A closed/replaced window or a focus change must never redirect the paste.
    if overview_visible():
        raise PasteError("The clipboard is still open. The item is copied; paste it manually.")
    window = hypr("activewindow")
    if not window.get("mapped") or not same_window(window, target):
        raise PasteError("Focus changed before pasting. The item is copied; paste it manually.")
    return window


def copy_pin(identifier):
    # Load the trusted sibling only on a pinned paste. Its snapshot verifies the
    # complete payload under a shared lock, then releases the lock before wl-copy.
    import importlib.util
    import signal

    def expired(*_):
        raise PasteError("Pinned clipboard operation timed out.")

    previous = signal.signal(signal.SIGALRM, expired)
    signal.alarm(5)
    try:
        spec = importlib.util.spec_from_file_location("clipboard_pins", Path(__file__).with_name("clipboard-pins.py"))
        pins = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(pins)
        try:
            with pins.PinStore().snapshot(identifier) as (payload, _):
                run(["wl-copy"], stdin=payload, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except pins.PinError as error:
            raise PasteError(str(error)) from error
    except (OSError, ImportError, AttributeError, KeyError) as error:
        raise PasteError("Could not read the pinned clipboard item.") from error
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, previous)


def paste(entry_id, target):
    if re.fullmatch(r"pin:[0-9a-f]{64}", entry_id):
        copy_pin(entry_id[4:])
    elif re.fullmatch(r"[0-9]+", entry_id):
        # Decode first: a direct pipe could publish truncated data on failure.
        try:
            with os.fdopen(os.memfd_create("clipboard-paste"), "w+b") as payload:
                run(["cliphist", "decode"], input=entry_id.encode(), stdout=payload, stderr=subprocess.DEVNULL)
                payload.seek(0)
                run(["wl-copy"], stdin=payload, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError as error:
            raise PasteError("Could not buffer the clipboard item.") from error
    else:
        raise PasteError("Invalid clipboard item.")
    window = wait_for_target(target)
    deliver(target, window)


def notify(message):
    try:
        subprocess.Popen(["notify-send", "-a", "Clipboard", "Clipboard", message],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("entry_id")
    parser.add_argument("target", help="JSON window identity; never clipboard content")
    parser.add_argument("remaining_ids", nargs="*", help="Additional Superpaste items in delivery order")
    args = parser.parse_args()
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    signature = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE")
    if not runtime or not signature:
        parser.error("A running Hyprland session is required.")
    session = hashlib.sha256(signature.encode()).hexdigest()[:12]
    lock_path = Path(runtime) / f"clipboard-paste-{session}.lock"
    try:
        with lock_path.open("a") as lock:
            lock_path.chmod(0o600)
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return 0
            try:
                target = json.loads(args.target)
            except ValueError as error:
                raise PasteError("Invalid original window identity.") from error
            paste(args.entry_id, target)
            for entry_id in args.remaining_ids:
                time.sleep(0.05)
                paste(entry_id, target)
    except PasteError as error:
        notify(str(error))
        print(str(error), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
