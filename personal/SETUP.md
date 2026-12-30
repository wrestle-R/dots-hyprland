# Rebuilding this desktop

The target is an existing x86_64 Arch Linux installation with systemd, a regular
sudo user, Python 3.12 or newer and networking. Use the normal home-directory
layout, with `.config`, `.local/share` and `.local/state`. Custom XDG locations
are rejected before installation because some app installers require this layout.
Nothing here partitions disks or changes bootloader, kernel, GPU or firmware choices.

## What gets installed

`packages.json` is a reviewed desktop inventory from December 3, 2026. It includes
the repo and AUR desktop apps, browsers, editors, media, printing and everyday
utilities from the current system. It excludes server stacks, SDKs, old debug
packages and orphaned libraries. It is not a dump of every dependency. Arch
resolves current dependency versions, and AUR packages retain normal review prompts.

The upstream dependency and setup steps still own shell/audio/theme dependencies,
the shell Python environment, input groups and Bluetooth. The personal command
selects Arch's Quickshell package plus the required QML modules, instead of the
older source revision used by the upstream default. `pacman -Syu` runs before
package installation, so the profile does not create partial Arch upgrades.

`apps.lock.json`, `sources.lock.json` and `pingly.lock.json` pin reviewed downloads
by release/commit URL and SHA-256. No release executable, credential or private
source record is checked into this repository. Downloads are verified before use
and cached by content hash. Pingly also verifies its published signed manifest.
Pingly and Spotify TUI use their release installers, preserving their normal
versioned installation and update layouts.

The app phase checks up to four downloads at once. On Arch the AppImages
normally mount through FUSE. If the device or mount helper is missing, the
launcher requests temporary extraction. For a restricted session where the
device is visible but mounting is denied, try
`APPIMAGE_EXTRACT_AND_RUN=1 ~/.local/bin/hyprtrack-desktop.AppImage`.
HyprTrack Desktop and the four collector files here come from v2.3.0.
Existing history and retention preferences stay in the user's data directory.

| App | Recreated pieces |
| --- | --- |
| Task-tick | AppImage, app menu entry, `task-tick`, `tick-and-done`, background IPC service and Spotify helper |
| HyprTrack | AppImage, app menu entry, collector files/service and restricted NetHogs capture setup |
| Spotify TUI | Matching terminal/playback binaries and menu entry through the release installer |
| Internet Swap | AppImage, menu entry and background service |
| Pingly | Signed portable package, menu entry, updater layout and background service |
| Camera | Published AppImage and menu entry |
| Workspace restorer | Pinned CLI/module; no private workspace profiles or automatic restore |
| OCR | Isolated Python 3.12 environment, locked dependencies and verified local recognition models |

The Google Sans Flex font used by the desktop is pinned with its license. Existing
tracked Konsole profiles and shell icons are installed too. Choose a wallpaper
with Ctrl+Super+T after login; no private wallpaper is bundled.

The 0.57.2 watchdog fix is rebuilt only for the affected Arch Hyprland packages
`0.57.2-1` and `0.57.2-2`. Other versions keep the stock launcher. Its package runs its own tests
during `makepkg`. The source recipe is in `watchdog/`.

## Commands and order

```sh
./setup personal-install                      # read-only plan
./setup personal-install install --apply      # complete desktop
./setup personal-install doctor               # report missing pieces
```

The install order is `packages`, `apps`, `config`, `services`, `ocr`, `network`,
then `doctor`. An individual phase can be resumed without repeating package work:

```sh
./setup personal-install apps --apply
./setup personal-install config --apply
./setup personal-install services --apply
./setup personal-install ocr --apply
./setup personal-install network --apply
```

All six custom config integrations are first installed and checked in a temporary
copy of the fork. The order is clipboard, sidebar, settings, image states,
Slumber, then OCR. Their strict source guards remain in force. Only after that
passes does the file installer preflight the user's files and deploy the result.
The final entry point adds portable app bindings after the original custom keys.
Super+A opens the attached sidebar, Super+Space opens T3 Code, Super+B opens Chrome,
Super+R opens OBS, and Super+S retains Spotify TUI. This replaces obsolete commands
for absent Brave, Multi Codex and Cap installations.

User services are enabled for the graphical session. The session helper imports
the display environment and starts the collector, Task-tick, Spotify bridge
and Pingly. The sidebar startup hook starts Internet Swap separately. Installation never
starts a second desktop shell or forces apps into the running session. Printing
and audio services are enabled. SDDM is enabled if another display manager is not
already selected; an existing display manager is retained.

Internet Swap requires NetworkManager. On a standard NetworkManager-based Arch
installation it starts at the next boot/login. If IWD, networkd or ConnMan is
already selected as the standalone network manager, setup preserves it and
reports that deliberate migration is required. It never drops the live connection
to switch network stacks. Resolve that before relying on Internet Swap.

The `network` phase uses sudo to install HyprTrack's restricted per-user NetHogs
capture copy with Linux capabilities. It does not run the desktop or collector as
root. Re-run this phase after updating NetHogs. Newly installed groups and service
environment require a normal logout/login before full runtime checks.

## Personal and hardware setup

No account sessions, browser profiles, saved Wi-Fi credentials, app databases,
workspace profiles, `.env` files or fingerprint templates are copied. Apps start
with their normal empty/disconnected state until you use them. Spotify login and
its Soloist provider setup are handled inside the app, never in this repository.

Slumber's user interface is included. The privileged charge-limit helper, custom
SDDM wallpaper/theme and fingerprint PAM modifications are separate, explicit
hardware setup. Their guarded installers and rollback instructions are in
[`slumber/README.md`](../dots/.config/hypr/custom/slumber/README.md).
The stock password path and SDDM theme remain available without those steps.

## Updates and recovery

After reviewing and pulling changes to this fork, rerun the needed phases.
Managed files record hashes under `~/.local/state/personal-desktop/`. Unchanged
installs make no file changes. Known managed versions can upgrade; unknown or
personally edited files stop the whole file transaction before any writes.
Changed managed files are backed up there, and a caught write failure rolls them
back. Never delete your personal files merely to make a guard pass. Review and
merge the difference, keeping the private backup.

Source config, helper downloads and app versions are managed separately. Apps may
update through their own updater. An updater-modified AppImage is preserved by
the file guard; refresh the reviewed lock to that release before using the app
phase again. Pingly refuses downgrades. Spotify's native installer retains its
previous matching binary pairs. No package downgrade or uninstall is automatic.

To change a pinned release, update its exact URL and SHA-256 from the publisher,
review bundled installer behavior, then run `verify-releases.py`. Source helper
versions must remain compatible with the app release. Unknown future upstream
QML changes require deliberate manifest adaptation, not bypassing a guard.

The original upstream setup does not know the personal file manifest. After an
intentional upstream reinstall, reapply the personal config phase. It accepts
pristine tracked fork files, but refuses unrecognized intervening edits.

### Quickshell desktop entries and Qt updates

The package phase checks the installed Arch version and Qt compatibility.
Versions 0.3.2-1 and 0.3.2-1.1 can miss icon and name changes when an
application writes to an existing desktop file. Setup offers to install
0.3.2-1.2 for those versions even if Qt matches. The [monitor patch](quickshell/desktop-entry-writes.patch)
watches desktop files directly and updates its watches when directories
change. It uses Quickshell’s existing 100 ms debounce timer.

Setup also rebuilds 0.3.2-1.2 when its Qt check fails. It leaves other
compatible versions alone and stops on an unknown Qt mismatch. The build
runs in a temporary directory and makepkg asks before installing. Setup runs
`qs --private-check-compat` again after installation.

The [recipe](quickshell/PKGBUILD) adapts Arch packaging commit
`341378af3c7a59abd642842b61a2831f89220ae9`. It uses a checksum-pinned
archive of the v0.3.2 source commit, without debug packages or link-time
optimization. The build defaults to three parallel jobs. Set
`CMAKE_BUILD_PARALLEL_LEVEL=1` on a low-memory machine.

The local package revision keeps 0.3.2-1 from replacing it while letting
the next official revision upgrade it normally. Restart Quickshell while
unlocked or log in again to use the new binary. A QML reload alone leaves
the existing process running.

## Verification

```sh
python3 -m unittest discover -s personal -p 'test_*.py'
python3 personal/verify-releases.py
# In a graphical session with QuickShell and simulated devices and events
python3 personal/check-network.py
python3 personal/check-workspaces.py
# Test same-inode edits on disk and in memory with fresh application data
TMPDIR=/var/tmp python3 -B personal/check-launcher.py
TMPDIR=/tmp python3 -B personal/check-launcher.py
python3 personal/check-brightness.py
python3 personal/check-bar.py
# With dbus-run-session, gdbus and notify-send, using a private bus
python3 personal/check-notifications.py
./setup personal-install doctor
```

Unit/integration tests cover a fresh temporary home, all six real config layers,
repeat installation, unknown edits, symlink protection, corrupt downloads,
archive traversal and rollback after a failed write. The release check downloads
the real pinned artifacts, installs them under a disposable home with spaces in
its path, verifies helpers and menu wiring, then repeats the installation and
requires no changed app files. It does not launch a GUI or host services.

These checks do not replace a first boot on a new physical machine. GPU/display,
audio, actual login/lock, Wi-Fi hardware, fingerprint support and external AUR or
Arch availability still need checks on that machine. `doctor` reports missing
setup pieces and returns a failure status rather than claiming completion.
