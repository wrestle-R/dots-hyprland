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


def reply(title):
    clients = [{"address": str(i), "workspace": {"id": ws}, "monitor": monitor,
                "title": title, "size": [10, 20]}
               for i, (ws, monitor) in enumerate([(3, 4), (-1, 4), (12, 4), (9, 2)])]
    sections = [clients, [{"id": 4}], {}, [{"id": 3}], {"id": 3}]
    return "\n\n\n".join(json.dumps(x, ensure_ascii=False) for x in sections).encode()


def exercise(mode):
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        services = root / "ii/services"
        services.mkdir(parents=True)
        # Quickshell's own Hyprland backend also requests j/status on .socket.sock.
        # Use an independent endpoint for the service under test.
        source = HERE.parent / "dots/.config/quickshell/ii/services/HyprlandData.qml"
        (services / source.name).write_text(source.read_text().replace("/.socket.sock", "/fixture.sock"))
        shutil.copy(HERE / "fixtures/workspaces.qml", services.parent / "shell.qml")
        cli = root / "hyprctl"
        cli.write_text('#!/bin/sh\necho cli >> "$FIXTURE/calls"\ncat "$FIXTURE/response"\n')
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
                    for title in {"split": ("one", "two"), "missing": ()}.get(mode, ("never",)):
                        connection, _ = server.accept()
                        with connection:
                            connection.settimeout(2)
                            received = connection.recv(4096)
                            assert received == ("[[BATCH]]" + QUERY).encode(), received
                            data = reply(title + " ■")
                            if mode == "timeout":
                                time.sleep(1.15)
                            elif mode == "broken":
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
        assert (root / "calls").exists() == (mode != "split")
        print("PASS", mode)


if __name__ == "__main__":
    for case in ("split", "broken", "timeout", "missing"):
        exercise(case)
