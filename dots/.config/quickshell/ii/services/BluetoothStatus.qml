pragma Singleton
pragma ComponentBehavior: Bound

import Quickshell
import Quickshell.Bluetooth
import Quickshell.Io
import QtQuick

Singleton {
    id: root

    readonly property bool available: Bluetooth.adapters.values.length > 0
    readonly property bool enabled: Bluetooth.defaultAdapter?.enabled ?? false
    readonly property var activeOnAdapter: Bluetooth.defaultAdapter?.devices.values.filter(device => device.connected) ?? []
    readonly property BluetoothDevice firstActiveDevice: activeOnAdapter[0] ?? null
    readonly property int activeDeviceCount: activeOnAdapter.length
    readonly property bool connected: connectedDevices.length > 0

    function sortFunction(a, b) {
        // Ones with meaningful names before MAC addresses
        const macRegex = /^([0-9A-Fa-f]{2}-){5}[0-9A-Fa-f]{2}$/;
        const aIsMac = macRegex.test(a.name);
        const bIsMac = macRegex.test(b.name);
        if (aIsMac !== bIsMac)
            return aIsMac ? 1 : -1;

        // Alphabetical by name
        return a.name.localeCompare(b.name);
    }
    function groupDevices(devices) {
        const groups = {connected: [], paired: [], other: []}
        for (let i = 0, n = devices.length; i < n; ++i) {
            const device = devices[i]
            const list = device.connected ? groups.connected : device.paired ? groups.paired : groups.other
            list.push(device)
        }
        return groups
    }
    readonly property var groups: groupDevices(Bluetooth.devices.values)
    readonly property list<var> connectedDevices: groups.connected.slice().sort(sortFunction)
    readonly property list<var> pairedButNotConnectedDevices: groups.paired.slice().sort(sortFunction)
    readonly property list<var> unpairedDevices: groups.other.slice().sort(sortFunction)
    property list<var> friendlyDeviceList: [
        ...connectedDevices,
        ...pairedButNotConnectedDevices,
        ...unpairedDevices
    ]
}
