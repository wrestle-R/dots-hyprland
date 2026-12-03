"""Portable session wiring; hardware/PAM and account enrollment stay separate."""
from pathlib import Path
from common import deploy

COMMANDS = {
    "task-tick": ('"%h/.local/bin/task-tick" --background', "Task-tick sidebar connection"),
    "hyprtrack": ('/usr/bin/python3 "%h/.local/bin/hyprtrack/collector/hyprtrack-monitor.py"', "HyprTrack collector"),
    "tick-spotify": ('/usr/bin/python3 "%h/.local/lib/tick-and-done/spotify.py" watch', "Task-tick Spotify bridge"),
    "internet-swap": ('"%h/.local/bin/internet-swap.AppImage" --daemon', "Internet Swap"),
    "pingora": ('"%h/.local/bin/pingora" --background', "Pingly phone connection"),
}


def install(home):
    entries = {}
    for name, (command, description) in COMMANDS.items():
        unit = (f"[Unit]\nDescription={description}\nPartOf=graphical-session.target\n"
                f"\n[Service]\nType=simple\nExecStart={command}\nRestart=on-failure\nRestartSec=5\n"
                "\n[Install]\nWantedBy=graphical-session.target\n")
        entries[f".config/systemd/user/{name}.service"] = (unit.encode(), 0o644)
    entries[".local/bin/personal-desktop-session"] = (b'''#!/bin/sh
set -eu
systemctl --user import-environment WAYLAND_DISPLAY XDG_CURRENT_DESKTOP HYPRLAND_INSTANCE_SIGNATURE
systemctl --user start task-tick.service hyprtrack.service tick-spotify.service internet-swap.service pingora.service
''', 0o755)
    # Pingly's release installer owns its service. Its documented unit is accepted
    # only when it is byte-for-byte the published installer output.
    original = '''# Pingora managed background service
[Unit]
Description=Pingly phone connection
After=graphical-session.target
PartOf=graphical-session.target

[Service]
Type=simple
ExecStart="%h/.local/bin/pingora" --background
Restart=on-failure
RestartSec=5

[Install]
WantedBy=default.target
'''.encode()
    return deploy(home, entries, "services", {".config/systemd/user/pingora.service": original})


def wire_config(config):
    entry = config / "hypr/hyprland.lua"
    entry.write_text(entry.read_text() + '''
-- Personal desktop bootstrap, applied after the base and custom bindings.
dofile((os.getenv("HOME") .. "/.config/hypr/custom/personal-desktop.lua"))
''')
    (config / "hypr/custom/personal-desktop.lua").write_text('''-- Portable launchers, replacing obsolete machine-local commands.
local home = os.getenv("HOME")
hl.env("PATH", home .. "/.local/bin:" .. (os.getenv("PATH") or ""))
hl.unbind("SUPER + A")
hl.bind("SUPER + A", hl.dsp.global("quickshell:sidebarLeftToggle"))
hl.unbind("SUPER + ALT + A")
hl.unbind("SUPER + Space")
hl.bind("SUPER + Space", hl.dsp.exec_cmd("t3code"), {description = "T3 Code"})
hl.unbind("SUPER + B")
hl.bind("SUPER + B", hl.dsp.exec_cmd("google-chrome"), {description = "Chrome"})
hl.unbind("SUPER + R")
hl.bind("SUPER + R", hl.dsp.exec_cmd("obs"), {description = "OBS Studio"})
hl.on("hyprland.start", function ()
    hl.exec_cmd('"$HOME/.local/bin/personal-desktop-session"')
end)
''')
