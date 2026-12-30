#!/usr/bin/env python3
"""Reproduce the personal desktop on an existing x86_64 Arch Linux system."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import platform
import pwd
import shutil
import subprocess
import sys
import tempfile

import apps
from common import digest, file_digest, safe_target
import config
import services

ROOT = Path(__file__).resolve().parents[1]
PHASES = ("packages", "apps", "config", "services", "ocr", "network", "doctor")
WATCHDOG_LAUNCHER = ROOT / "personal/watchdog/launch"
NETWORK_HELPER = ".local/bin/hyprtrack/collector/setup-network.sh"


def run(command, **kwargs):
    print("+", " ".join(map(str, command)), flush=True)
    return subprocess.run([str(x) for x in command], check=True, **kwargs)


def watchdog_required():
    return subprocess.run(["sh", WATCHDOG_LAUNCHER, "--needs-patch"]).returncode == 0


def ensure_quickshell():
    check = ["/usr/bin/qs", "--private-check-compat"]
    compatible = subprocess.run(check).returncode == 0
    package = subprocess.check_output(["pacman", "-Q", "quickshell"], text=True).strip()
    # These builds miss content-only .desktop writes even with a matching Qt.
    if package not in ("quickshell 0.3.2-1", "quickshell 0.3.2-1.1"):
        if compatible:
            return
        if package != "quickshell 0.3.2-1.2":
            raise RuntimeError(f"{package} did not pass the Qt check. A matching Arch rebuild is required.")
    print("Building Quickshell 0.3.2-1.2 with desktop entry watches for the installed Qt.")
    with tempfile.TemporaryDirectory(prefix="desktop-quickshell-") as directory:
        for name in ("PKGBUILD", "desktop-entry-writes.patch"):
            shutil.copy2(ROOT / "personal/quickshell" / name, directory)
        env = {**os.environ, "CMAKE_BUILD_PARALLEL_LEVEL": os.environ.get("CMAKE_BUILD_PARALLEL_LEVEL", "3")}
        run(["makepkg", "-si"], cwd=directory, env=env)
    run(check)


def packages():
    profile = json.loads((ROOT / "personal/packages.json").read_text())
    # Always do a full Arch upgrade, never pacman -Sy followed by a partial upgrade.
    run(["sudo", "pacman", "-Syu", "--needed", *profile["repo"]])
    ensure_quickshell()
    if not shutil.which("yay"):
        with tempfile.TemporaryDirectory(prefix="desktop-yay-") as temp:
            checkout = Path(temp) / "yay"
            run(["git", "clone", "https://aur.archlinux.org/yay-bin.git", checkout])
            run(["makepkg", "-si", "--needed"], cwd=checkout)
    run(["yay", "-S", "--needed", *profile["aur"]])
    run([ROOT / "setup", "install-deps", "--skip-sysupdate", "--repo-quickshell"])
    run([ROOT / "setup", "install-setups", "--repo-quickshell"])
    if watchdog_required():
        run(["makepkg", "-si", "--needed"], cwd=ROOT / "personal/watchdog")
    else:
        print("Version-specific 0.57.2 watchdog patch skipped; using the installed Arch launcher.")
    # Per-user Flatpaks need no root, and do not replace another user's apps.
    run(["flatpak", "remote-add", "--user", "--if-not-exists", "flathub",
         "https://flathub.org/repo/flathub.flatpakrepo"])
    run(["flatpak", "install", "--user", "--or-update", "flathub", *profile["flatpak"]])


def enable_services(home):
    services.install(home)
    run(["systemctl", "--user", "daemon-reload"])
    run(["systemctl", "--user", "enable", *[n + ".service" for n in services.COMMANDS]])
    run(["systemctl", "--user", "enable", "pipewire.socket", "pipewire-pulse.socket", "wireplumber.service"])
    run(["sudo", "systemctl", "enable", "cups.socket"])
    nm = subprocess.run(["systemctl", "is-enabled", "NetworkManager.service"], capture_output=True)
    if nm.returncode:
        competing = [name for name in ("iwd.service", "systemd-networkd.service", "connman.service")
                     if subprocess.run(["systemctl", "is-enabled", name], capture_output=True).returncode == 0]
        if competing:
            print("Existing network stack retained:", ", ".join(competing))
            print("Internet Swap requires NetworkManager. Migrate the network deliberately, then rerun doctor.")
        else:
            run(["sudo", "systemctl", "enable", "NetworkManager.service"])
    # Do not stop another display manager or restart the user's current session.
    dm = Path("/etc/systemd/system/display-manager.service")
    if dm.exists() and dm.resolve().name != "sddm.service":
        print("Existing display manager retained. Choose the Hyprland session there.")
    else:
        run(["sudo", "systemctl", "enable", "sddm.service"])
    print("Session services start on the next Hyprland login. No apps or session were restarted.")


def install_network(home):
    sources = json.loads((ROOT / "personal/sources.lock.json").read_text())
    helper = next(source for source in sources if source["target"] == NETWORK_HELPER)
    script = safe_target(home, NETWORK_HELPER).read_bytes()
    if digest(script) != helper["sha256"]:
        raise ValueError("HyprTrack network helper differs from the pinned source")
    run(["sudo", "bash", "-s", "--", pwd.getpwuid(os.getuid()).pw_name], input=script)


def doctor(home):
    failures = []
    def check(name, passed):
        print(("OK   " if passed else "FAIL ") + name)
        if not passed:
            failures.append(name)
    for binary in ("Hyprland", "qs", "hypridle", "hyprctl", "ydotool", "wl-copy", "cliphist", "uv", "sddm", "kitty", "google-chrome-stable"):
        check(binary, bool(shutil.which(binary)))
    if quickshell := shutil.which("qs"):
        # This Quickshell check compares the compiled and runtime Qt without starting the shell.
        result = subprocess.run([quickshell, "--private-check-compat"], capture_output=True, text=True)
        check("Quickshell Qt build/runtime compatibility", result.returncode == 0)
        if result.returncode:
            print((result.stdout + result.stderr).strip())
    profile = json.loads((ROOT / "personal/packages.json").read_text())
    if shutil.which("pacman"):
        result = subprocess.run(["pacman", "-Q", *profile["repo"], *profile["aur"]], capture_output=True, text=True)
        check("desktop repo/AUR packages", result.returncode == 0)
        if result.returncode:
            print(result.stderr.strip())
    else:
        check("Arch package manager", False)
    if watchdog_required():
        launcher = Path("/usr/lib/rdp-hyprland-watchdog/launch")
        check("patched Hyprland watchdog",
              os.access(launcher, os.X_OK)
              and os.access(launcher.with_name("start-hyprland"), os.X_OK)
              and launcher.read_bytes() == WATCHDOG_LAUNCHER.read_bytes())
    if shutil.which("flatpak"):
        for app in profile["flatpak"]:
            check(app, subprocess.run(["flatpak", "info", "--user", app], capture_output=True).returncode == 0)
    for app in json.loads((ROOT / "personal/apps.lock.json").read_text()):
        check(app["title"] + " launcher", os.access(home / ".local/bin" / app["binary"], os.X_OK))
        check(app["title"] + " menu entry", (home / ".local/share/applications" / app["desktop"]).is_file())
    for name in services.COMMANDS:
        check(name + " service", (home / ".config/systemd/user" / (name + ".service")).is_file())
        check(name + " enabled", subprocess.run(["systemctl", "--user", "is-enabled", name + ".service"],
                                                capture_output=True).returncode == 0)
    check("NetworkManager enabled", subprocess.run(["systemctl", "is-enabled", "NetworkManager.service"],
                                                   capture_output=True).returncode == 0)
    check("session launcher", os.access(home / ".local/bin/personal-desktop-session", os.X_OK))
    check("Hyprland snapshot helper", (home / ".config/hypr/custom/scripts/hypr_snapshot.py").is_file())
    check("Task-tick sidebar alias", os.access(home / ".local/bin/tick-and-done", os.X_OK))
    check("Task-tick Spotify helper", (home / ".local/lib/tick-and-done/spotify.py").is_file())
    check("HyprTrack collector", os.access(home / ".local/bin/hyprtrack/collector/hyprtrack-monitor.py", os.X_OK))
    check("HyprTrack internet capture", os.access("/usr/local/libexec/hyprtrack/nethogs", os.X_OK))
    check("OCR Python", os.access(home / ".local/share/rdp-screen-ocr/venv/bin/python", os.X_OK))
    models = json.loads((ROOT / "dots/.config/hypr/custom/ocr/models.json").read_text())
    for item in models.values():
        target = home / ".local/share/rdp-screen-ocr/models" / item["file"]
        check("OCR " + item["file"], target.is_file() and file_digest(target) == item["sha256"])
    for layer, result in config.check_layers(ROOT / "dots/.config", home / ".config"):
        installed = config.layer_installed(result)
        check(layer + " integration", installed)
        if not installed:
            print((result.stdout + result.stderr).strip())
    print("Accounts, personal data and hardware enrollment are intentionally not restored.")
    return not failures


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=("plan", "install", *PHASES), nargs="?", default="plan")
    parser.add_argument("--apply", action="store_true", help="Perform installation; without this flag only print the plan")
    parser.add_argument("--home", type=Path, default=Path.home(), help="Inspection target for doctor; installation uses the actual HOME")
    args = parser.parse_args()
    home = args.home.expanduser().resolve()
    if args.phase == "doctor":
        return 0 if doctor(home) else 1
    if args.phase == "plan" or not args.apply:
        profile = json.loads((ROOT / "personal/packages.json").read_text())
        print("Target:", profile["target"])
        print("Phases:", ", ".join(PHASES))
        for key in ("repo", "aur", "flatpak"):
            print(key + ":", " ".join(profile[key]))
        for app in json.loads((ROOT / "personal/apps.lock.json").read_text()):
            print("Pinned release:", app["id"], app["version"], app["asset"])
        print("Also: full Arch upgrade, upstream shell setup, all six custom layers, user services, OCR and restricted NetHogs capture.")
        print("Excluded:", "; ".join(profile["excluded"]))
        print("Run ./setup personal-install install --apply to install. Nothing changed.")
        return 0
    if sys.version_info < (3, 12):
        raise RuntimeError("Python 3.12+ is required")
    if os.geteuid() == 0:
        raise RuntimeError("Run as the normal desktop user, not root or sudo")
    if home != Path.home().resolve():
        raise RuntimeError("--home is read-only for doctor; installation must use the logged-in user's HOME")
    os_release = platform.freedesktop_os_release()
    if os_release.get("ID") != "arch" or platform.machine() != "x86_64":
        raise RuntimeError("This profile supports x86_64 Arch Linux with systemd")
    if not Path("/run/systemd/system").is_dir():
        raise RuntimeError("A booted systemd Arch installation is required")
    # The app installers use ~/.local and ~/.config. Refuse contradictory XDG paths.
    for name, expected in (("XDG_CONFIG_HOME", home / ".config"), ("XDG_DATA_HOME", home / ".local/share"),
                           ("XDG_STATE_HOME", home / ".local/state")):
        if os.environ.get(name) and Path(os.environ[name]).resolve() != expected:
            raise RuntimeError(f"This profile expects {name}={expected}")
    state = home / ".local/state/personal-desktop"
    lock_path = safe_target(home, ".local/state/personal-desktop/install.lock")
    state.mkdir(parents=True, exist_ok=True, mode=0o700)
    with lock_path.open("a") as lock, tempfile.TemporaryDirectory(prefix="desktop-preflight-") as temp:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        phases = PHASES if args.phase == "install" else (args.phase,)
        if "config" in phases:
            run(["git", "submodule", "update", "--init", "--recursive"], cwd=ROOT)
            staged = config.stage(Path(temp) / "config")
            print("All custom layers passed fresh-config preflight.")
        for phase in phases:
            print("\nInstalling phase:", phase, flush=True)
            if phase == "packages":
                packages()
            elif phase == "apps":
                apps.install(home, home / ".cache/personal-desktop/downloads")
                run(["fc-cache", str(home / ".local/share/fonts")])
                run(["update-desktop-database", home / ".local/share/applications"])
            elif phase == "config":
                config.deploy_staged(home, staged)
            elif phase == "services":
                enable_services(home)
            elif phase == "ocr":
                run([sys.executable, ROOT / "dots/.config/hypr/custom/ocr/setup.py"])
            elif phase == "network":
                install_network(home)
            elif phase == "doctor" and not doctor(home):
                return 1
    print("Done. Log out normally and select Hyprland. Add fingerprints/charge limits separately on supported hardware.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as error:
        print("Stopped:", error, file=sys.stderr)
        sys.exit(1)
