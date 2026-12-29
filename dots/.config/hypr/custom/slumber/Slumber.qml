pragma Singleton
import QtQuick
import "NotificationPolicy.js" as NotificationPolicy
import Quickshell
import Quickshell.Io
import Quickshell.Hyprland
import qs
import qs.services
import qs.modules.common

Singleton {
    id: root
    property bool ready: false
    property bool active: false
    property bool intro: false
    property bool lockSecure: false
    property bool lidReady: false
    property bool lidClosed: false
    property bool dark: false
    property bool wantsDark: false
    property bool notificationWake: false
    property double lastNotificationWake: 0
    property string error: ""
    property string lidAction: "sleep"
    property list<string> allowedApps: []
    property list<string> hiddenApps: []
    readonly property string helper: Quickshell.shellPath("services/slumber_backend.py")
    readonly property string statePath: (Quickshell.env("XDG_STATE_HOME") || Quickshell.env("HOME") + "/.local/state") + "/quickshell/slumber.json"
    property bool settingsOnly: Quickshell.shellPath("shell.qml").toString().indexOf("settings.qml") >= 0
    // Settings process persists preferences; only the main shell owns hardware.
    property bool hardwareOwner: false
    function allowed(notification) {
        return ready && notification && NotificationPolicy.allows(notification.appName, allowedApps, hiddenApps);
    }
    function setAllowedApp(group, enabled) {
        if (["t3code", "codex", "vscode"].indexOf(group) < 0) return;
        let values = allowedApps.filter(value => value !== group);
        if (enabled) values.push(group);
        root.allowedApps = values;
        settings.allowedApps = values;
        if (enabled) {
            root.hiddenApps = hiddenApps.filter(name => NotificationPolicy.groupFor(name) !== group);
            settings.hiddenApps = root.hiddenApps;
        }
        state.writeAdapter();
    }
    function setLidAction(value) {
        if (value !== "sleep" && value !== "slumber") return;
        settings.lidAction = value;
        state.writeAdapter();
    }
    function hideApp(name, hidden) {
        let values = hiddenApps.filter(v => v !== name);
        if (hidden) values.push(name);
        settings.hiddenApps = values;
        state.writeAdapter();
    }
    function fail(message) {
        error = message;
        intro = false;
        active = false;
        wantsDark = false;
        blankTimer.stop();
        lockTimeout.stop();
        dispatchDisplay();
        Quickshell.execDetached(["notify-send", "Slumber unavailable", message, "-u", "critical"]);
    }
    function enter() {
        if (!hardwareOwner || !ready) return;
        if (Config.options.lock.useHyprlock) {
            fail("Slumber needs the native QuickShell lock. Your normal lock is unchanged.");
            return;
        }
        error = "";
        if (!lidReady) lidClosed = false;
        intro = true;
        active = true;
        GlobalStates.sidebarRightOpen = false;
        GlobalStates.sessionOpen = false;
        GlobalStates.screenLocked = true;
        lockTimeout.restart();
        beginIfSecure();
    }
    function beginIfSecure() {
        if (!active || !lockSecure || !lidReady) return;
        lockTimeout.stop();
        // Let the initiating shortcut/mouse release finish before DPMS off.
        blankTimer.interval = 2000;
        blankTimer.restart();
    }
    function leave() {
        intro = false;
        active = false;
        blankTimer.stop();
        lockTimeout.stop();
        wantsDark = false;
        dispatchDisplay();
    }
    function interact() {
        notificationWake = false;
        if (!active || intro || !lockSecure || lidClosed) return;
        wantsDark = false;
        dispatchDisplay();
        blankTimer.interval = 30000;
        blankTimer.restart();
    }
    function dispatchDisplay() {
        if (!hardwareOwner || display.running) return;
        if (wantsDark && (!active || !lockSecure || !lidReady)) return;
        display.turningOff = wantsDark;
        display.command = ["python3", helper, wantsDark ? "disable" : "enable"];
        display.running = true;
    }
    onLockSecureChanged: beginIfSecure()
    onLidReadyChanged: beginIfSecure()
    FileView {
        id: state
        path: root.statePath
        watchChanges: true
        onFileChanged: reload()
        onSaved: {
            root.allowedApps = settings.allowedApps.filter(value => ["t3code", "codex", "vscode"].indexOf(value) >= 0);
            root.hiddenApps = settings.hiddenApps;
            root.lidAction = settings.lidAction === "slumber" ? "slumber" : "sleep";
            root.ready = true;
        }
        onSaveFailed: error => {
            root.allowedApps = [];
            root.ready = false;
            root.error = "Could not save notification preferences; lockscreen notifications hidden";
        }
        onLoaded: {
            try {
                const stored = JSON.parse(state.text());
                const values = stored.allowedApps === undefined ? ["t3code", "codex", "vscode"] : stored.allowedApps;
                root.allowedApps = Array.isArray(values) ? values.filter(value => ["t3code", "codex", "vscode"].indexOf(value) >= 0) : [];
                root.lidAction = settings.lidAction === "slumber" ? "slumber" : "sleep";
                root.hiddenApps = settings.hiddenApps;
                root.ready = true;
                if (stored.allowedApps === undefined) state.writeAdapter();
            } catch (e) {
                root.allowedApps = [];
                root.ready = false;
                root.lidAction = "sleep";
                root.error = "Cannot read notification preferences; lockscreen notifications hidden";
            }
        }
        onLoadFailed: error => {
            if (error === FileViewError.FileNotFound) {
                root.allowedApps = ["t3code", "codex", "vscode"];
                root.ready = true;
                state.writeAdapter();
            } else {
                root.error = "Cannot read Slumber preferences; lockscreen notifications hidden and normal sleep retained";
                root.allowedApps = [];
                root.ready = false;
                root.lidAction = "sleep";
            }
        }
        adapter: JsonAdapter {
            id: settings
            property string lidAction: "sleep"
            property list<string> allowedApps: ["t3code", "codex", "vscode"]
            property list<string> hiddenApps: []
        }
    }
    Timer { id: lockTimeout; interval: 6000; onTriggered: root.fail("Lock or lid protection was not confirmed. Display stays on; normal sleep retained.") }
    Timer {
        id: blankTimer
        onTriggered: {
            root.notificationWake = false;
            if (root.active && root.lockSecure && root.lidReady) {
                root.wantsDark = true;
                root.dispatchDisplay();
            }
        }
    }
    Process {
        id: display
        property bool turningOff: false
        onExited: (code, status) => {
            if (code !== 0) {
                root.error = "Display command failed; Slumber stopped";
                root.active = false;
                root.wantsDark = false;
                blankTimer.stop();
                if (turningOff) root.dispatchDisplay();
                return;
            }
            root.dark = turningOff;
            if (turningOff) root.intro = false;
            if (root.wantsDark !== turningOff) root.dispatchDisplay();
        }
    }
    Process {
        id: lid
        running: root.hardwareOwner && root.ready && (root.lidAction === "slumber" || root.active)
        command: ["python3", root.helper, "watch-lid"]
        stdout: SplitParser {
            onRead: data => {
                try {
                    const value = JSON.parse(data);
                    if (value.error) { root.fail("Lid protection failed: " + value.error); return; }
                    const wasClosed = root.lidClosed;
                    root.lidClosed = value.closed;
                    root.lidReady = value.ready;
                    if (root.lidClosed && !wasClosed && root.lidAction === "slumber" && !root.active) root.enter();
                    if (root.active && root.lidClosed) { root.wantsDark = true; root.dispatchDisplay(); }
                    if (root.active && wasClosed && !root.lidClosed) root.interact();
                } catch (e) { root.fail("Invalid lid-helper response"); }
            }
        }
        onRunningChanged: { if (!running) root.lidReady = false; }
        onExited: (code, status) => {
            root.lidReady = false;
            if (root.hardwareOwner && (root.active || root.lidAction === "slumber")) {
                root.fail("Lid helper stopped. Normal lid sleep restored.");
                // Avoid automatic respawn loops after denial/errors.
                root.lidAction = "sleep";
            }
        }
    }
    Connections {
        target: GlobalStates
        function onScreenLockedChanged() { if (!GlobalStates.screenLocked && root.active) root.leave(); }
    }
    Connections {
        target: root.hardwareOwner ? Notifications : null
        function onNotify(notification) {
            if (!root.hardwareOwner || !root.active || root.intro || !root.lockSecure || root.lidClosed || Notifications.silent || !root.allowed(notification)) return;
            // Do not cut short a user who is entering their password.
            if ((!root.dark && blankTimer.running && blankTimer.interval === 30000) || root.notificationWake || Date.now() - root.lastNotificationWake < 15000) return;
            root.notificationWake = true;
            root.lastNotificationWake = Date.now();
            root.wantsDark = false;
            root.dispatchDisplay();
            blankTimer.interval = 6000;
            blankTimer.restart();
        }
    }
    // Poll only while the display is meant to be dark. Discard late responses
    // after an unlock, a wake command, or closing the lid.
    Timer {
        id: monitorPoll
        interval: 2000
        repeat: true
        running: root.hardwareOwner && root.active && root.dark && root.wantsDark
            && root.lockSecure && root.lidReady && !root.lidClosed && !display.running
        property bool reading: false
        onRunningChanged: {
            if (running) return
            if (reading) finish()
            if (monitorReader.running) monitorReader.cancelled = true
        }
        onTriggered: {
            if (reading || monitorReader.running) return
            reading = true
            if (!monitorSocket.path) fallback()
            else {
                deadline.start()
                monitorSocket.connected = true
            }
        }
        function finish() {
            reading = false
            deadline.stop()
            monitorSocket.connected = false
        }
        function fallback() {
            if (!reading) return
            finish()
            if (!running) return
            monitorReader.cancelled = false
            monitorReader.running = true
        }
        function accept(text) {
            if (!running) return
            let monitors
            try { monitors = JSON.parse(text) } catch (error) { return }
            if (!Array.isArray(monitors) || !monitors.every(m => typeof m?.dpmsStatus === "boolean")) return
            if (reading) finish()
            if (monitors.some(m => m.dpmsStatus)) {
                root.dark = false
                root.interact()
            }
        }
    }
    Timer { id: deadline; interval: 750; onTriggered: monitorPoll.fallback() }
    Socket {
        id: monitorSocket
        path: {
            const dir = Quickshell.env("XDG_RUNTIME_DIR")
            const session = Quickshell.env("HYPRLAND_INSTANCE_SIGNATURE")
            return dir && session ? dir + "/hypr/" + session + "/.socket.sock" : ""
        }
        onConnectionStateChanged: {
            if (!connected || !monitorPoll.reading) return
            write("j/monitors")
            flush()
        }
        onError: if (monitorPoll.reading) Qt.callLater(monitorPoll.fallback)
        parser: StdioCollector {
            waitForEnd: false
            onDataChanged: if (monitorPoll.reading && /\]\s*$/.test(text)) monitorPoll.accept(text)
        }
    }
    Process {
        id: monitorReader
        property bool cancelled: false
        command: ["hyprctl", "-j", "monitors"]
        stdout: StdioCollector {}
        onExited: code => { if (!cancelled && code === 0) monitorPoll.accept(stdout.text) }
    }
    // A fresh answer for each privacy decision. The client reuses its connection
    // and never receives notification contents or a writable control endpoint.
    SocketServer {
        readonly property string runtime: Quickshell.env("XDG_RUNTIME_DIR") || ""
        readonly property string session: Quickshell.env("HYPRLAND_INSTANCE_SIGNATURE") || ""
        active: root.hardwareOwner && runtime !== "" && session !== ""
        path: runtime + "/hypr/" + session + "/privacy.sock"
        handler: Socket {
            id: peer
            parser: SplitParser {
                onRead: request => {
                    const open = request === "check" && root.ready && !root.active
                        && !root.lockSecure && !GlobalStates.screenLocked;
                    peer.write(open ? "1" : "0");
                    peer.flush();
                }
            }
        }
    }
    IpcHandler {
        target: "slumber"
        function activate(): void { root.enter(); }
        function setLidAction(value: string): void {
            if (value === "sleep" || value === "slumber") root.setLidAction(value);
        }
        function status(): string { return JSON.stringify({active:root.active, secure:root.lockSecure, lidAction:root.lidAction, lidReady:root.lidReady, lidClosed:root.lidClosed, dark:root.dark, intro:root.intro, error:root.error}); }
        function idleSuspend(): void {
            if (!root.active) Quickshell.execDetached(["systemctl", "suspend"]);
        }
    }
    Loader { active: root.hardwareOwner; sourceComponent: Scope { GlobalShortcut { name: "slumber"; description: "Lock and switch displays off while work continues"; onPressed: root.enter() } } }
}
