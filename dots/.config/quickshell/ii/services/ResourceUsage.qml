pragma Singleton
pragma ComponentBehavior: Bound

import qs
import qs.modules.common
import QtQuick
import Quickshell
import Quickshell.Io

/**
 * Simple polled resource usage service with RAM, Swap, and CPU usage.
 */
Singleton {
    id: root
	property real memoryTotal: 1
	property real memoryFree: 0
	property real memoryUsed: memoryTotal - memoryFree
    property real memoryUsedPercentage: memoryUsed / memoryTotal
    property real swapTotal: 1
	property real swapFree: 0
	property real swapUsed: swapTotal - swapFree
    property real swapUsedPercentage: swapTotal > 0 ? (swapUsed / swapTotal) : 0
    property real cpuUsage: 0
    property var previousCpuStats

    property string maxAvailableMemoryString: kbToGbString(ResourceUsage.memoryTotal)
    property string maxAvailableSwapString: kbToGbString(ResourceUsage.swapTotal)
    property string maxAvailableCpuString: "--"

    readonly property int historyLength: Config?.options.resources.historyLength ?? 60
    // Each update replaces a bounded snapshot. Keep it as a JS array all
    // the way to the graph to avoid converting every sample at each binding.
    property var cpuUsageHistory: []
    property var memoryUsageHistory: []
    property var swapUsageHistory: []

    function kbToGbString(kb) {
        return (kb / (1024 * 1024)).toFixed(1) + " GB";
    }

    function appendSample(history, sample) {
        if (historyLength <= 0) return [];
        const next = history.slice(Math.max(0, history.length - historyLength + 1));
        next.push(sample);
        return next;
    }
    Timer {
        interval: Math.max(100, Config.options?.resources?.updateInterval ?? 3000)
        running: !GlobalStates.screenLocked
        repeat: true
        onTriggered: root.sample()
    }
    Connections {
        target: GlobalStates
        function onScreenLockedChanged() {
            root.previousCpuStats = null
            if (!GlobalStates.screenLocked) root.sample()
        }
    }
    function sample() {
        fileMeminfo.reload()
        fileStat.reload()
    }

    FileView {
        id: fileMeminfo
        path: "/proc/meminfo"
        onLoaded: {
            if (GlobalStates.screenLocked) return
            const data = text()
            const total = Number(data.match(/MemTotal:\s*(\d+)/)?.[1])
            const available = Number(data.match(/MemAvailable:\s*(\d+)/)?.[1])
            if (!(total > 0) || !Number.isFinite(available)) return
            root.memoryTotal = total
            root.memoryFree = available
            root.swapTotal = Number(data.match(/SwapTotal:\s*(\d+)/)?.[1] ?? 0)
            root.swapFree = Number(data.match(/SwapFree:\s*(\d+)/)?.[1] ?? 0)
            root.memoryUsageHistory = root.appendSample(root.memoryUsageHistory, root.memoryUsedPercentage)
            root.swapUsageHistory = root.appendSample(root.swapUsageHistory, root.swapUsedPercentage)
        }
    }

    FileView {
        id: fileStat
        path: "/proc/stat"
        onLoaded: {
            if (GlobalStates.screenLocked) return
            const line = text().match(/^cpu\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)/)
            if (!line) return
            const stats = line.slice(1).map(Number)
            const total = stats.reduce((a, b) => a + b, 0)
            const idle = stats[3]
            const previous = root.previousCpuStats
            root.previousCpuStats = { total, idle }
            if (!previous || total <= previous.total || idle < previous.idle) return
            root.cpuUsage = Math.max(0, 1 - (idle - previous.idle) / (total - previous.total))
            root.cpuUsageHistory = root.appendSample(root.cpuUsageHistory, root.cpuUsage)
        }
    }

    // The bar needs usage history, but only the overlay shows maximum GHz.
    property bool requestedCpuFrequency: false
    function requestCpuFrequency() {
        if (requestedCpuFrequency) return;
        requestedCpuFrequency = true;
        findCpuMaxFreqProc.running = true;
    }

    Process {
        id: findCpuMaxFreqProc
        environment: ({
            LANG: "C",
            LC_ALL: "C"
        })
        command: ["lscpu"]
        stdout: StdioCollector {
            id: outputCollector
            onStreamFinished: {
                const mhz = outputCollector.text.match(/^CPU max MHz:\s*([\d.]+)/m);
                if (mhz) root.maxAvailableCpuString = (Number(mhz[1]) / 1000).toFixed(0) + " GHz"
            }
        }
    }
}
