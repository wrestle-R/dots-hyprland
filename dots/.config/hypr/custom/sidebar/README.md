# HyprTrack and to-do sidebar

Super+A opens the existing left drawer, at its original 460px configured width.
The drawer always stays attached to the left edge. Detached windows, Ctrl+D
and Super+Alt+A detachment are removed. Ctrl+O expansion and Ctrl+P pinning
remain available.

The top shows **Today’s usage**, **Daily average**, **Today’s internet**,
a compact live download/upload speed row, and a seven-day line chart.
Hover over the line for a day's date and duration in a rounded, theme-aware
card with an orange duration and IST label. Hints stay inside the drawer; each
metric and the live speed row has its own short explanation. The arrow opens the installed
HyprTrack app. There is no weekly-total metric, scratchpad, or shortcut footer.
The logo is the original `next/app/icon.svg` asset copied byte-for-byte from
HyprTrack, rather than a recreated waveform. The source app remains unchanged.

The list panel now uses **Task-tick** (`TickDashboard.qml`) and its signed-in native store, shared with the phone and web app. Install the latest Linux release from https://task-tick-beige.vercel.app/downloads and sign in once. The compatibility launcher `~/.local/bin/tick-and-done` must reach that installed app. Todos and Movies have separate modes; opening the drawer starts on Todos. Unfinished rows precede recent completed rows. Overflow hides older completed rows without deleting them. Movie entry offers authenticated TMDB suggestions through the desktop app; no service or TMDB key belongs in shell configuration.

If the app is disconnected or signed out, the panel shows a connection message. It never silently switches to a different local todo database. Existing legacy todos at `${XDG_STATE_HOME:-~/.local/state}/quickshell/user/todo.json` are left intact. Space in an empty input toggles the existing Spotify helper; spaces inside a draft type normally. The guarded installer records Task-tick alongside the other local components so rebuilding the dotfiles preserves this integration.

## Data and refresh

`hyprtrack-summary.py` reads only timestamp columns from the installed collector's
database at `~/.local/bin/hyprtrack/collector/hyprtrack.db`. It does not change
HyprTrack source, the collector, or its schema. SQLite is opened read-only with
query-only enabled; committed WAL data remains visible. A missing database is
never created. No window titles, app names, URLs, packet contents, or telemetry are read or sent anywhere. Runtime requirements are existing QuickShell and Python 3
with its standard SQLite module. There is no extra collector or service.

The range is today and the preceding six calendar days in IST, matching
HyprTrack. Intervals are split at midnight and clipped to the range/current time.
Closed sessions use their end time; open sessions stop at their last checkpoint,
so idle/closed collectors do not accumulate invented usage. Legacy minute samples
use HyprTrack's one-minute fallback. The average matches HyprTrack's seven-day
overview: days with recorded usage, including today's partial day. Zero-usage days
still appear in the chart. The metric tooltip explains this definition.

Refresh happens on opening the drawer and every 15 seconds while it is visible.
At most one request runs at once; a five-second timeout bounds failures. Missing
or incompatible data shows an unavailable state rather than fake zero values.
No recent checkpoints are marked quietly as “No recent activity”. Database reads
never launch the full app; only the explicit arrow does that.

## Install or recreate

Canonical rebuild package: `~/Desktop/code/Linux/End-4/sidebar/`. An identical
copy lives in the dotfiles repo's `dots/.config/hypr/custom/sidebar/`. The upstream
QuickShell source files in that repo remain unchanged. The installer applies
supported-version integrations to the live sidebar content, window, AI help
and personal shortcuts, adds
four local QML components plus the original logo, and installs the helper under
`~/.config/hypr/custom/scripts/hyprtrack-summary.py`. Existing optional
AI/Translator/Anime pages remain available when enabled; the dashboard is first.

From the Linux repo, after installing the upstream dots:

```bash
python3 End-4/sidebar/customizations.py check
python3 End-4/sidebar/customizations.py install
touch ~/.config/quickshell/ii/shell.qml
qs -c ii log --tail 40
hyprctl configerrors
```

Or use `~/.config/hypr/custom/sidebar/customizations.py` from a restored custom
folder. The installer verifies all integration points before writing, backs up
configs privately under `~/.local/state/hypr-customization-backups/`, detects
intervening edits, writes atomically, and rolls back partial write failures.
Repeated installs are a no-op. Unknown upstream or personal edits stop installation
before writes; adapt the integration deliberately instead of overwriting them.
Updates to existing custom component versions likewise need explicit migration
support; the installer does not silently replace differing assets.

Before upstream updates, run both the clipboard and sidebar compatibility checks
against the merged source, then reapply both packages after `./setup install`.
See the main Linux README for the full update procedure. To restore, use the
exact snapshot directory printed at installation:

```bash
python3 End-4/sidebar/customizations.py restore --backup /absolute/path/to/snapshot
hyprctl reload config-only
touch ~/.config/quickshell/ii/shell.qml
```

Restore snapshots the state it replaces too. It restores configs, not personal
usage/task data, installed packages, or Git state.

## Verification

```bash
python3 -m unittest discover -s End-4/sidebar -p 'test_*.py'
python3 End-4/sidebar/customizations.py check
```

Tests cover midnight/range clipping, timezone equivalence, stale checkpoints,
future limits, legacy data, empty/missing databases, committed WAL reads,
read-only preservation, install idempotency, unknown edits, rollback and restore.
An isolated running QML drawer also checks task creation, sorting, completion,
deletion, persistence, data/error states, visibility-based refresh and original
drawer width. Test usage/tasks stay separate from personal data.


## Internet summary and passive live speed

The top strip has three metrics: today’s screen time, the seven-day daily
average, and today’s internet usage (download + upload, all apps/services, IST).
The internet figure reads existing `network_samples` and daily summaries in the
same read-only SQLite snapshot. Older databases without network tables show a
dash. It refreshes with the screen-time summary every 15 seconds.

The compact Live row shows download and upload speed in B/s, KB/s or MB/s.
One helper process reads `/sys/class/net` physical-interface byte counters once
per second only while the drawer is visible. It sends no requests, runs no speed
test, writes no samples, and needs no capture permission. Loopback and virtual
interfaces are excluded to avoid counting duplicate layers; LAN traffic is
included. Speeds reflect recent actual traffic, not the connection’s maximum
capacity. The first sample/reopening establishes a fresh baseline; reconnects,
interface replacement and counter resets cannot inflate a rate.

The installer accepts the explicitly recorded SHA256 hashes of the previous
summary component/helper for this upgrade, backs up configuration and applies
changes atomically. Unknown personal edits still stop installation. The new
package includes `asset-versions.json` for this checked migration.

## Sidebar tooltip styling

`SidebarToolTip.qml` is shared only by this dashboard: the chart, individual
metrics, live speeds and action buttons. It uses the shell palette/font, a subtle
border, 12px corners/padding and a short fade. Chart hints follow the selected
day and clamp horizontally within the plot; other hints wrap at 280px. Hints
do not take keyboard focus, and disappear when the drawer closes. The former
summary-wide explanation and default Qt chart tooltip are removed. The installer
installs the shared component before its consumers and recognizes the previous
summary/dashboard hashes for a backed-up upgrade. Unknown edits still stop it.


## Spotify footer and task navigation

The sidebar now has a compact Spotify TUI player below its pages: previous,
confirmed play/pause, next, a seek slider and **Open player**. Super+S opens or
focuses the installed terminal player, with no shortcut text in the card.
Task entry stays below the scrolling list; loading usage cannot stretch it out
of view. The desktop Spotify package is no longer needed after local playback
has been set up and tested.

See [Spotify setup and recreation](SPOTIFY.md) for the download, browser sign-in,
Soloist pairing, exact installed files, upstream update procedure, rollback,
screenshots with generic data and verification details. This is a personal
Hyprland integration, with no changes to the Spotify-Tui source repository.

## Internet Swap

The compact Wi-Fi row below live traffic controls the separate Internet Swap daemon. See [INTERNET-SWAP.md](INTERNET-SWAP.md) for the local bridge, login startup and rebuild steps. HyprTrack’s passive traffic reader stays independent.

## Recover archived To Do entries

The old list stays outside Task Tick and every signed-in account. Run this command
from the sidebar package directory to make a private local JSON copy.

```sh
python3 export-todos.py "$HOME/archived-todos.json"
```

Open the resulting file in a local editor. Each entry keeps its title and its
`done` flag. The exporter refuses to overwrite a file. It leaves the archive
untouched and never imports or syncs entries. Keep the export outside shared folders.

## Upgrade an existing desktop

Back up the configuration before upgrading. Apply the matching clipboard package
first, then OCR for the base bindings, then Slumber and this sidebar. Run each package's `customizations.py check`
again before reloading. The sidebar refuses to retire the old service while an
old launcher still calls it. To roll back the whole upgrade, save later personal
edits separately before restoring the initial clipboard snapshot. That snapshot
covers the desktop configuration directories, including changes made by later packages.

Task Tick signals external edits while the panel is open. A passive local
socket closes if the app exits. The open panel retries every 3.5 seconds while
disconnected and refreshes on startup. Older desktop versions without both
marker and socket support reconcile every ten seconds while connected.
Closing the panel stops retries and releases the socket.

If KDE already runs the tray watcher, Quickshell uses it to display tray icons.
The old `autoKillTrays` setting has no effect. The sidebar installer removes
the previous tray helper only if its contents still match the shipped version.
