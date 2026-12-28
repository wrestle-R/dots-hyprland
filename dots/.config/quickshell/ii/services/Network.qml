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
            if (updateConnectionType.running || wifiStatusProcess.running || updateNetworkName.running) {
                restart();
                return;
            }
            updateConnectionType.running = true;
            wifiStatusProcess.running = true;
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
        command: ["sh", "-c", "nmcli -t -f TYPE,STATE d status && nmcli -t -f CONNECTIVITY g"]
        environment: ({LC_ALL:"C"})
        running: true
        stdout: StdioCollector {}
        onExited: (exitCode, exitStatus) => {
            if (exitCode !== 0) return;
            const lines = updateConnectionType.stdout.text.trim().split('\n');
            const connectivity = lines.pop() // none, limited, full
            let hasEthernet = false;
            let hasWifi = false;
            let wifiStatus = "disconnected";
            lines.forEach(line => {
                if (line.startsWith("ethernet:connected"))
                    hasEthernet = true;
                else if (line.includes("wifi:")) {
                    if (line.includes("disconnected")) {
                        wifiStatus = "disconnected"
                    }
                    else if (line.includes("connected")) {
                        hasWifi = true;
                        wifiStatus = "connected"

                        if (connectivity === "limited") {
                            hasWifi = false;
                            wifiStatus = "limited"
                        }
                    }
                    else if (line.includes("connecting")) {
                        wifiStatus = "connecting"
                    }
                    else if (line.includes("unavailable")) {
                        wifiStatus = "disabled"
                    }
                }
            });
            root.wifiStatus = wifiStatus;
            root.ethernet = hasEthernet;
            root.wifi = hasWifi;
        }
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
        id: wifiStatusProcess
        command: ["nmcli", "radio", "wifi"]
        Component.onCompleted: running = true
        environment: ({
            LANG: "C",
            LC_ALL: "C"
        })
        stdout: StdioCollector {
            onStreamFinished: {
                root.wifiEnabled = text.trim() === "enabled";
            }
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

    function applyNetworks(text) {
        const PLACEHOLDER = "STRINGWHICHHOPEFULLYWONTBEUSED";
        const rep = new RegExp("\\\\:", "g");
        const rep2 = new RegExp(PLACEHOLDER, "g");

        const allNetworks = text.trim().split("\n").map(n => {
            const net = n.replace(rep, PLACEHOLDER).split(":");
            return {
                active: net[0] === "yes",
                strength: parseInt(net[1]),
                frequency: parseInt(net[2]),
                ssid: net[3]?.replace(rep2, ":") ?? "",
                bssid: net[4]?.replace(rep2, ":") ?? "",
                security: net[5] || ""
            };
        }).filter(n => n.ssid && n.ssid.length > 0);

        // Group networks by SSID and prioritize connected ones
        const networkMap = new Map();
        for (const network of allNetworks) {
            const existing = networkMap.get(network.ssid);
            if (!existing) {
                networkMap.set(network.ssid, network);
            } else {
                // Prioritize active/connected networks
                if (network.active && !existing.active) {
                    networkMap.set(network.ssid, network);
                } else if (!network.active && !existing.active) {
                    // If both are inactive, keep the one with better signal
                    if (network.strength > existing.strength) {
                        networkMap.set(network.ssid, network);
                    }
                }
                // If existing is active and new is not, keep existing
            }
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
        root.networkStrength = allNetworks.find(n => n.active)?.strength ?? 0;
    }

    Component {
        id: apComp

        WifiAccessPoint {}
    }
}
