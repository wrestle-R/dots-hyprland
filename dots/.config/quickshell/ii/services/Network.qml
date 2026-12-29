pragma Singleton
pragma ComponentBehavior: Bound

// Took many bits from https://github.com/caelestia-dots/shell (GPLv3)

import Quickshell
import Quickshell.Io
import QtQuick
import qs.services.network

/**
 * Network service with nmcli.
 */
Singleton {
    id: root

    property bool wifi: true
    property bool ethernet: false

    property bool wifiEnabled: false
    property bool wifiScanning: false
    property bool wifiConnecting: connectProc.running
    property WifiAccessPoint wifiConnectTarget
    readonly property list<WifiAccessPoint> wifiNetworks: []
    readonly property WifiAccessPoint active: wifiNetworks.find(n => n.active) ?? null
    readonly property list<var> friendlyWifiNetworks: [...wifiNetworks].sort((a, b) => {
        if (a.active && !b.active)
            return -1;
        if (!a.active && b.active)
            return 1;
        return b.strength - a.strength;
    })
    property string wifiStatus: "disconnected"

    property string networkName: ""
    property int networkStrength
    property string materialSymbol: root.ethernet
        ? "lan"
        : (root.wifiEnabled && root.wifiStatus === "connected")
            ? (
                (root.active?.strength ?? 0) > 83 ? "signal_wifi_4_bar" :
                (root.active?.strength ?? 0) > 67 ? "network_wifi" :
                (root.active?.strength ?? 0) > 50 ? "network_wifi_3_bar" :
                (root.active?.strength ?? 0) > 33 ? "network_wifi_2_bar" :
                (root.active?.strength ?? 0) > 17 ? "network_wifi_1_bar" :
                "signal_wifi_0_bar"
            )
            : (root.wifiStatus === "connecting")
                ? "signal_wifi_statusbar_not_connected"
                : (root.wifiStatus === "disconnected")
                    ? "wifi_find"
                    : (root.wifiStatus === "disabled")
                        ? "signal_wifi_off"
                        : "signal_wifi_bad"

    // Control
    function enableWifi(enabled = true): void {
        const cmd = enabled ? "on" : "off";
        enableWifiProc.exec(["nmcli", "radio", "wifi", cmd]);
    }

    function toggleWifi(): void {
        enableWifi(!wifiEnabled);
    }

    function rescanWifi(): void {
        wifiScanning = true;
        root.requestNetworks(true);
    }

    function connectToWifiNetwork(accessPoint: WifiAccessPoint): void {
        if (!accessPoint || connectProc.running || changePasswordProc.running) return;
        accessPoint.askingPassword = false;
        root.wifiConnectTarget = accessPoint;
        // We use this instead of `nmcli connection up SSID` because this also creates a connection profile
        connectProc.exec(["nmcli", "dev", "wifi", "connect", accessPoint.ssid])

    }

    function disconnectWifiNetwork(): void {
        if (active) disconnectProc.exec(["nmcli", "connection", "down", active.ssid]);
    }

    function openPublicWifiPortal() {
        Quickshell.execDetached(["xdg-open", "https://nmcheck.gnome.org/"]) // From some StackExchange thread, seems to work
    }

    function changePassword(network: WifiAccessPoint, password: string, username = ""): void {
        // TODO: enterprise wifi with username
        if (!network || connectProc.running || changePasswordProc.running) return;
        changePasswordProc.targetNetwork = network;
        network.askingPassword = false;
        changePasswordProc.exec({
            "environment": {
                "PASSWORD": password,
                "SSID": network.ssid
            },
            "command": ["bash", "-c", 'nmcli connection modify "$SSID" wifi-sec.psk "$PASSWORD"']
        })
    }

    Process {
        id: enableWifiProc
    }

    Process {
        id: connectProc
        environment: ({
            LANG: "C",
            LC_ALL: "C"
        })
        stdout: SplitParser {
            onRead: line => {
                // print(line)
                root.requestNetworks()
            }
        }
        stderr: SplitParser {
            onRead: line => {
                // print("err:", line)
                if (root.wifiConnectTarget && line.includes("Secrets were required")) {
                    root.wifiConnectTarget.askingPassword = true
                }
            }
        }
        onExited: (exitCode, exitStatus) => {
            if (root.wifiConnectTarget) root.wifiConnectTarget.askingPassword = (exitCode !== 0)
            root.wifiConnectTarget = null
        }
    }

    Process {
        id: disconnectProc
        stdout: SplitParser {
            onRead: root.requestNetworks()
        }
    }

    Process {
        id: changePasswordProc
        // A scan may remove the row while nmcli is updating the profile.
        property WifiAccessPoint targetNetwork
        onExited: code => {
            const target = targetNetwork;
            targetNetwork = null;
            if (!target) return;
            if (code === 0) root.connectToWifiNetwork(target);
            else target.askingPassword = true;
        }
    }

    // A network transition emits several monitor lines in quick succession.
    // Read one consistent status after each burst and never reset a live reader.
    function update() {
        if (!refreshStatus.running) refreshStatus.start();
    }

    Timer {
        id: refreshStatus
        interval: 100
        onTriggered: {
            if (updateConnectionType.running || updateNetworkName.running) {
                restart();
                return;
            }
            updateConnectionType.running = true;
            updateNetworkName.running = true;
            root.requestNetworks();
        }
    }

    function requestNetworks(force = false) {
        if (getNetworks.running) {
            getNetworks.pending = true;
            getNetworks.forcePending = getNetworks.forcePending || force;
            return;
        }
        getNetworks.mode = force ? "yes" : "no";
        getNetworks.running = true;
    }

    Process {
        id: subscriber
        running: true
        command: ["nmcli", "monitor"]
        stdout: SplitParser {
            onRead: root.update()
        }
    }

    Process {
        id: updateConnectionType
        command: ["sh", "-c", "nmcli -t -f TYPE,STATE d status && exec nmcli -t -f CONNECTIVITY,WIFI g"]
        environment: ({LC_ALL:"C"})
        running: true
        stdout: StdioCollector {}
        onExited: (exitCode, exitStatus) => {
            if (exitCode !== 0) return;
            const lines = updateConnectionType.stdout.text.trim().split('\n');
            const [connectivity, radio] = lines.pop().split(":")
            if (radio === "enabled" || radio === "disabled") root.wifiEnabled = radio === "enabled"
            root.applyDeviceStatus(lines, connectivity);
        }
    }

    function applyDeviceStatus(lines, connectivity) {
        let ethernet = false;
        let connected = false;
        let connecting = false;
        let disconnected = false;
        let unavailable = false;
        for (const line of lines) {
            if (line.startsWith("ethernet:connected")) ethernet = true;
            else if (line.startsWith("wifi:connected")) connected = true;
            else if (line.startsWith("wifi:connecting")) connecting = true;
            else if (line.startsWith("wifi:disconnected")) disconnected = true;
            else if (line.startsWith("wifi:unavailable")) unavailable = true;
        }
        // A spare adapter must not hide a working connection.
        root.ethernet = ethernet;
        root.wifi = connected && connectivity !== "limited";
        root.wifiStatus = connected ? (root.wifi ? "connected" : "limited")
            : connecting ? "connecting" : unavailable && !disconnected ? "disabled" : "disconnected";
    }

    Process {
        id: updateNetworkName
        command: ["nmcli", "-t", "-f", "NAME", "c", "show", "--active"]
        running: true
        stdout: StdioCollector {}
        onExited: code => {
            if (code === 0) root.networkName = updateNetworkName.stdout.text.split("\n")[0];
        }
    }

    Process {
        id: getNetworks
        property string mode: "auto"
        property bool pending: false
        property bool forcePending: false
        command: ["nmcli", "-g", "ACTIVE,SIGNAL,FREQ,SSID,BSSID,SECURITY",
                  "device", "wifi", "list", "--rescan", mode]
        running: true
        onExited: code => {
            if (code === 0) root.applyNetworks(getNetworks.stdout.text);
            if (!forcePending) root.wifiScanning = false;
            if (pending) {
                const force = forcePending;
                pending = false;
                forcePending = false;
                Qt.callLater(() => root.requestNetworks(force));
            }
        }
        environment: ({
            LANG: "C",
            LC_ALL: "C"
        })
        stdout: StdioCollector {}
    }

    property string lastScan: ""
    function applyNetworks(text) {
        if (text === lastScan) return;
        const networkMap = new Map();
        let activeStrength;
        // nmcli strings cannot contain a NUL. Protect escaped delimiters
        // before splitting, including a literal backslash before a separator.
        const colon = /\\:/g, restore = /\0/g, slash = /\\\\/g;
        const rows = text.split("\n");
        for (let i = 0; i < rows.length; ++i) {
            const row = rows[i];
            const escaped = row.includes("\\\\");
            const fields = (escaped ? row.replace(slash, "\0b").replace(colon, "\0c")
                                    : row.replace(colon, "\0")).split(":");
            if (!fields[3] || fields.length !== 6) continue;
            const ssid = escaped ? fields[3].replace(/\0b/g, "\\").replace(/\0c/g, ":")
                                 : fields[3].replace(restore, ":");
            const active = fields[0] === "yes";
            const strength = parseInt(fields[1]);
            const existing = networkMap.get(ssid);
            if (active && activeStrength === undefined) activeStrength = strength;
            if (existing && (existing.active || (!active && existing.strength >= strength))) continue;
            networkMap.set(ssid, {
                active, strength, ssid,
                frequency: parseInt(fields[2]),
                bssid: fields[4].replace(escaped ? /\0c/g : restore, ":"),
                security: escaped ? fields[5].replace(/\0b/g, "\\").replace(/\0c/g, ":")
                                  : fields[5].replace(restore, ":")
            });
        }

        // SSIDs are unique after grouping. Keep the existing object for a
        // matching radio so open dialogs retain their selection and input.
        const existingRows = root.wifiNetworks;
        for (let i = existingRows.length - 1; i >= 0; --i) {
            const row = existingRows[i];
            const next = networkMap.get(row.ssid);
            if (!next || row.frequency !== next.frequency || row.bssid !== next.bssid) {
                existingRows.splice(i, 1);
                row.destroy();
                continue;
            }
            if (row.active !== next.active || row.strength !== next.strength || row.security !== next.security)
                row.lastIpcObject = next;
            networkMap.delete(row.ssid);
        }
        for (const network of networkMap.values())
            existingRows.push(apComp.createObject(root, {lastIpcObject:network}));
        root.networkStrength = activeStrength ?? 0;
        root.lastScan = text;
    }

    Component {
        id: apComp

        WifiAccessPoint {}
    }
}
