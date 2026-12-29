"""Read-only JSON snapshots from the current compositor. Never replay a dispatch."""
import json
import os
from pathlib import Path
import socket

TYPES = {"activewindow": dict, "layers": dict, "clients": list, "monitors": list}


def endpoint(name):
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    instance = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE")
    if not runtime or not instance:
        raise OSError("Hyprland IPC is unavailable")
    return str(Path(runtime) / "hypr" / instance / name)


def read(command):
    expected = TYPES[command]
    with socket.socket(socket.AF_UNIX) as request:
        request.settimeout(0.5)
        request.connect(endpoint(".socket.sock"))
        request.sendall(("j/" + command).encode("ascii"))
        with request.makefile("rb") as reply:
            data = json.load(reply)
    if not isinstance(data, expected):
        raise ValueError("Invalid Hyprland snapshot")
    return data
