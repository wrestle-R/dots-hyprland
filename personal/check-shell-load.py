"""Compile the complete staged QuickShell and settings trees without activating them."""
import os
from pathlib import Path
import subprocess
import tempfile

import config


def check(root):
    # Preserve each entry point's imports and nested types. Compiling individual
    # files misses errors resolved only in the context of a panel family.
    env = dict(HOME=str(root), PATH=os.environ["PATH"], XDG_RUNTIME_DIR=str(root),
               QT_FORCE_STDERR_LOGGING="1", QML_DISABLE_DISK_CACHE="1",
               DBUS_SESSION_BUS_ADDRESS="unix:path=" + str(root / "unused"))
    if os.environ.get("WAYLAND_DISPLAY"):
        env["WAYLAND_DISPLAY"] = os.path.join(os.environ["XDG_RUNTIME_DIR"], os.environ["WAYLAND_DISPLAY"])
        env["QT_QPA_PLATFORM"] = "wayland"
    else:
        env["QT_QPA_PLATFORM"] = "offscreen"
    shell = config.stage(root / "config") / "quickshell/ii"
    entry = shell / "shell.qml"
    original = entry.read_text()
    for name, source in [("shell", original), ("settings", (shell / "settings.qml").read_text())]:
        lines = source.splitlines(keepends=True)
        first = next(i for i, line in enumerate(lines) if line.strip().startswith("import "))
        last = max(i for i, line in enumerate(lines) if line.startswith("import "))
        imports = "".join(lines[:last + 1])
        assert first <= last and "import Quickshell" in imports
        entry.write_text(imports + """
ShellRoot {
    property Component candidate: Component {
""" + "".join(lines[last + 1:]) + """
    }
    Timer { running: true; interval: 10; onTriggered: { console.log("TREE_READY"); Qt.quit() } }
}
""")
        result = subprocess.run(["qs", "-p", str(shell)], capture_output=True, env=env, text=True, timeout=20)
        log = result.stdout + result.stderr
        if result.returncode or "TREE_READY" not in log or "ERROR:" in log:
            raise RuntimeError(log)
        print("PASS", name, "component tree")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        check(Path(directory))
