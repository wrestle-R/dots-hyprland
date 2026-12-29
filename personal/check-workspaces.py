"""Exercise the real QuickShell service against disposable Hyprland IPC fixtures."""
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
import time


HERE = Path(__file__).resolve().parent
QUERY = "j/clients ; j/monitors ; j/layers ; j/workspaces ; j/activeworkspace"


def reply(title, titles_only=False):
    clients = [{"address": str(i), "workspace": {"id": ws}, "monitor": monitor,
                "title": title, "size": [10, 20]}
               for i, (ws, monitor) in enumerate([(3, 4), (-1, 4), (12, 4), (9, 2)])]
    workspace = {"id": 3, "lastwindowtitle": title}
    sections = [clients, [workspace], workspace]
    if not titles_only:
        sections[1:1] = [[{"id": 4, "stamp": title}], {"stamp": title}]
    return "\n\n\n".join(json.dumps(x, ensure_ascii=False) for x in sections).encode()


def exercise(mode):
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        services = root / "ii/services"
        services.mkdir(parents=True)
        (services.parent / "GlobalStates.qml").write_text(
            "pragma Singleton\nimport QtQuick\nQtObject { property bool screenLocked: false }\n")
        # Quickshell's own Hyprland backend also requests j/status on .socket.sock.
        # Use an independent endpoint for the service under test.
        source = HERE.parent / "dots/.config/quickshell/ii/services/HyprlandData.qml"
        (services / source.name).write_text(source.read_text().replace("/.socket.sock", "/fixture.sock"))
        shutil.copy(HERE / "fixtures/workspaces.qml", services.parent / "shell.qml")
        cli = root / "hyprctl"
        cli.write_text('#!/bin/sh\necho "$@" >> "$FIXTURE/calls"\ncat "$FIXTURE/response"\n')
        cli.chmod(0o755)
        (root / "response").write_bytes(reply("fallback"))
        address = root / "hypr/test/fixture.sock"
        address.parent.mkdir(parents=True)
        env = dict(os.environ, XDG_CACHE_HOME=directory, XDG_RUNTIME_DIR=directory, HYPRLAND_INSTANCE_SIGNATURE="test",
                   FIXTURE=directory, MODE=mode, PATH=directory + os.pathsep + os.environ["PATH"])
        if env.get("WAYLAND_DISPLAY") and not os.path.isabs(env["WAYLAND_DISPLAY"]):
            env["WAYLAND_DISPLAY"] = str(Path(os.environ["XDG_RUNTIME_DIR"]) / env["WAYLAND_DISPLAY"])
        with socket.socket(socket.AF_UNIX) as server:
            server.bind(str(address))
            server.listen()
            if mode == "missing":
                address.unlink()
            server.settimeout(4)
            with subprocess.Popen(["qs", "-p", str(services.parent)], env=env,
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True) as process:
                try:
                    sequences = {"lock": ("one", "two"), "frame": ("one", "two"),
                                 "overlap": ("one", "empty", "two"), "empty": ("one", "empty", "two"), "split": ("one", "two"), "missing": (),
                                 "titles": ("one", "two", "three"), "title-error": ("one", "two")}
                    for title in sequences.get(mode, ("never",)):
                        connection, _ = server.accept()
                        with connection:
                            connection.settimeout(2)
                            received = connection.recv(4096)
                            short = mode.startswith("title") and title == "two"
                            query = "j/clients ; j/workspaces ; j/activeworkspace" if short else QUERY
                            assert received == ("[[BATCH]]" + query).encode(), received
                            data = reply(title + " ■", short)
                            if title == "empty":
                                connection.sendall(data.rsplit(b"\n\n\n", 1)[0] + b"\n\n\n{}")
                            elif mode == "timeout":
                                time.sleep(1.15)
                            elif mode == "broken" or (short and mode == "title-error"):
                                connection.sendall(data[:-4])
                            else:
                                boundary = data.index("■".encode()) + 1
                                connection.sendall(data[:boundary])
                                time.sleep(.05)
                                connection.sendall(data[boundary:])
                    logs, _ = process.communicate(timeout=6)
                finally:
                    if process.poll() is None:
                        process.kill()
        assert "WORKSPACES_OK" in logs and "Error:" not in logs, logs[-1200:]
        calls = root / "calls"
        if mode in ("split", "titles", "empty", "overlap", "lock", "frame"):
            assert not calls.exists()
        else:
            assert calls.read_text().splitlines() == ["--batch " + QUERY]
        print("PASS", mode)


if __name__ == "__main__":
    for case in ("lock", "frame", "overlap", "empty", "split", "broken", "timeout", "missing", "titles", "title-error"):
        exercise(case)
