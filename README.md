# My Hyprland desktop

This is my fork of end-4's dots, with the apps and desktop changes I use on Arch.
The personal setup installs Task-tick, HyprTrack, Spotify TUI, Internet Swap,
Pingly, Camera and workspace-restorer alongside the shell and everyday apps.
It also applies my sidebar, clipboard, settings, image, Slumber and OCR integrations.

Start from an installed **x86_64 Arch Linux system with systemd**, a normal sudo
user and working networking. Run this as that user, outside a root shell.

```sh
sudo pacman -Syu --needed git python base-devel
git clone --recurse-submodules https://github.com/wrestle-R/dots-hyprland.git
cd dots-hyprland
./setup personal-install
./setup personal-install install --apply
```

The first command shows the plan without changing your machine. Installation
asks for sudo and normal package-manager confirmations. When it finishes, log
out normally and select **Hyprland**, rather than the UWSM session. No logout
or display-manager restart is forced.

Account sign-ins, private files and personal app databases are not included.
Disk installation, bootloader/GPU selection and fingerprint enrollment stay
separate. Existing personal config edits stop the config installer for review.

[Setup, updates, recovery and verification](personal/SETUP.md) ·
[Package list](personal/packages.json) · [Pinned app releases](personal/apps.lock.json)

The original `./setup install` remains available for upstream-style installation.
Use `personal-install` to reproduce this fork's complete desktop profile.
