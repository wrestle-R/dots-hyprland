pragma Singleton
pragma ComponentBehavior: Bound

// From https://github.com/caelestia-dots/shell with modifications.
// License: GPLv3

import qs.modules.common
import Quickshell
import Quickshell.Io
import Quickshell.Hyprland
import QtQuick

/**
 * For managing brightness of monitors. Supports both brightnessctl and ddcutil.
 */
Singleton {
    id: root
    signal brightnessChanged()

    property var ddcMonitors: []
    readonly property list<BrightnessMonitor> monitors: Quickshell.screens.map(screen => monitorComp.createObject(root, {
        screen
    }))

    function getMonitorForScreen(screen: ShellScreen): var {
        return monitors.find(m => m.screen === screen);
    }

    function increaseBrightness(): void {
        // if gamma is not yet 100, first increase gamma
        if (Hyprsunset.gamma !== 100) {
            Hyprsunset.setGamma(Hyprsunset.gamma + 5);
            return;
        }

        const focusedName = Hyprland.focusedMonitor.name;
        const monitor = monitors.find(m => focusedName === m.screen.name);
        if (monitor)
            monitor.setBrightness(monitor.brightness + 0.05);
    }

    function decreaseBrightness(): void {
        const focusedName = Hyprland.focusedMonitor.name;
        const monitor = monitors.find(m => focusedName === m.screen.name);
        if (monitor && monitor.brightness > 0) 
            monitor.setBrightness(monitor.brightness - 0.05);
        // if brightness is 0, then decrease gamma
        else {
            Hyprsunset.setGamma(Hyprsunset.gamma - 5);
        }
    }

    reloadableId: "brightness"

    onMonitorsChanged: {
        ddcMonitors = [];
        ddcProc.running = true;
    }

    function initializeMonitor(i: int): void {
        if (i >= monitors.length)
            return;
        monitors[i].initialize();
    }

    function ddcDetectFinished(): void {
        initializeMonitor(0);
    }

    Process {
        id: ddcProc

        command: ["ddcutil", "detect", "--brief"]
        stdout: SplitParser {
            splitMarker: "\n\n"
            onRead: data => {
                if (data.startsWith("Display ")) {
                    const lines = data.split("\n").map(l => l.trim());
                    root.ddcMonitors.push({
                        name: lines.find(l => l.startsWith("DRM connector:")).split("-").slice(1).join('-'),
                        busNum: lines.find(l => l.startsWith("I2C bus:")).split("/dev/i2c-")[1]
                    });
                }
            }
        }
        onExited: root.ddcDetectFinished()
    }

    component BrightnessMonitor: QtObject {
        id: monitor

        required property ShellScreen screen
        property bool isDdc
        property string busNum
        property int rawMaxBrightness: 100
        property real brightness
        property real brightnessMultiplier: 1.0
        property real multipliedBrightness: Math.max(0, Math.min(1, brightness * (Config.options.light.antiFlashbang.enable ? brightnessMultiplier : 1)))
        property bool ready: false
        property bool animateChanges: !monitor.isDdc

        onBrightnessChanged: {
            if (!monitor.ready) return;
            root.brightnessChanged();
        }

        Behavior on multipliedBrightness {
            enabled: monitor.ready && monitor.animateChanges
            NumberAnimation {
                duration: 200
                easing.type: Easing.BezierSpline
                easing.bezierCurve: Appearance.animationCurves.expressiveEffects
            }
        }

        // Animate continuously, but wake the helper only at hardware steps.
        readonly property string commandValue: {
            if (isDdc) return String(Math.max(Math.floor(multipliedBrightness * rawMaxBrightness), 1));
            const percent = Math.floor(multipliedBrightness * 100);
            return percent > 0 ? percent + "%" : "1"; // raw minimum, never black
        }
        onCommandValueChanged: if (ready) setTimer.restart()

        function initialize() {
            monitor.ready = false;
            const match = root.ddcMonitors.find(m => m.name === screen.name && !root.monitors.slice(0, root.monitors.indexOf(this)).some(mon => mon.busNum === m.busNum));
            isDdc = !!match;
            busNum = match?.busNum ?? "";
            initProc.command = isDdc ? ["ddcutil", "-b", busNum, "getvcp", "10", "--brief"]
                                     : ["brightnessctl", "--class", "backlight", "-m", "info"];
            initProc.running = true;
        }

        readonly property Process initProc: Process {
            stdout: StdioCollector {}
            onExited: code => {
                const data = monitor.initProc.stdout.text.trim();
                const fields = monitor.isDdc ? data.split(/\s+/) : data.split(",");
                const current = Number(fields[monitor.isDdc ? 3 : 2] || NaN);
                const max = Number(fields[4]);
                if (code === 0 && fields.length === 5 && Number.isInteger(max) && max > 0 &&
                        Number.isInteger(current) && current >= 0 && current <= max) {
                    // A hardware read must not animate from zero or write back.
                    monitor.rawMaxBrightness = max;
                    monitor.brightness = current / max;
                    monitor.ready = true;
                }
                root.initializeMonitor(root.monitors.indexOf(monitor) + 1);
            }
        }

        // We need a delay for DDC monitors because they can be quite slow and might act weird with rapid changes
        property var setTimer: Timer {
            id: setTimer
            interval: monitor.isDdc ? 300 : 0
            onTriggered: monitor.syncBrightness()
        }

        readonly property Process writer: Process {
            property bool pending: false
            onExited: {
                if (pending && !setTimer.running) monitor.syncBrightness();
            }
        }

        function syncBrightness() {
            // A slow write must not drop the final frame of an adjustment.
            writer.pending = writer.running;
            if (writer.pending || !ready) return;
            writer.exec(isDdc ? ["ddcutil", "-b", busNum, "setvcp", "10", commandValue]
                              : ["brightnessctl", "--class", "backlight", "s", commandValue, "--quiet"]);
        }

        function setBrightness(value: real): void {
            value = Math.max(0, Math.min(1, value));
            monitor.brightness = value;
        }

        function setBrightnessMultiplier(value: real): void {
            monitor.brightnessMultiplier = value;
        }
    }

    Component {
        id: monitorComp

        BrightnessMonitor {}
    }

    // Anti-flashbang
    property int workspaceAnimationDelay: 500
    property int contentSwitchDelay: 30
    function brightnessMultiplierForLightness(x: real): real {
        // I hand picked some values and fitted an exponential curve for this
        // 6.600135 + 216.360356 * e^(-0.0811129189x)
        // Division by 100 is to normalize to [0, 1]
        return (6.600135 + 216.360356 * Math.pow(Math.E, -0.0811129189 * x)) / 100.0;
    }
    Variants {
        model: Quickshell.screens
        Scope {
            id: screenScope
            required property var modelData
            property string screenName: modelData.name
            readonly property bool enabled: Config.options.light.antiFlashbang.enable && Appearance.m3colors.darkmode
            property bool pending: false
            property bool discard: false
            onEnabledChanged: {
                if (enabled) return;
                screenshotTimer.stop();
                pending = false;
                discard = true;
            }
            Connections {
                enabled: screenScope.enabled
                target: Hyprland
                function onRawEvent(event) {
                    if (event.name === "activewindowv2" || event.name === "windowtitlev2")
                        screenScope.schedule(root.contentSwitchDelay);
                    else if (event.name === "workspacev2")
                        screenScope.schedule(root.workspaceAnimationDelay);
                }
            }

            function schedule(delay) {
                pending = false;
                discard = true;
                screenshotTimer.interval = delay;
                screenshotTimer.restart();
            }

            // A burst needs only the last sample. Never start a second pipeline
            // while the old one still owns the capture stream.
            function sample() {
                if (!enabled || screenshotTimer.running) return;
                pending = screenshotProc.running;
                if (pending) return;
                discard = false;
                screenshotProc.running = true;
            }
            Timer {
                id: screenshotTimer
                onTriggered: screenScope.sample()
            }

            Process {
                id: screenshotProc
                // Stream lossless RGB directly. No PNG codec or temporary files.
                command: ["timeout", "5s", "bash", "-o", "pipefail", "-c",
                    'grim -o "$1" -t ppm - | magick ppm:- -colorspace Gray -format "%[fx:mean*100]" info:',
                    "brightness", screenScope.screenName]
                stdout: StdioCollector {}
                onExited: code => {
                    if (screenScope.pending) {
                        Qt.callLater(screenScope.sample);
                        return;
                    }
                    if (code !== 0 || screenScope.discard || !screenScope.enabled) return;
                    const value = stdout.text.trim();
                    const lightness = Number(value);
                    if (!value || !(lightness >= 0 && lightness <= 100)) return;
                    const monitor = root.getMonitorForScreen(screenScope.modelData);
                    if (monitor) monitor.setBrightnessMultiplier(root.brightnessMultiplierForLightness(lightness));
                }
            }
        }
    }

    // External trigger points

    IpcHandler {
        target: "brightness"

        function increment() {
            onPressed: root.increaseBrightness()
        }

        function decrement() {
            onPressed: root.decreaseBrightness()
        }
    }

    GlobalShortcut {
        name: "brightnessIncrease"
        description: "Increase brightness"
        onPressed: root.increaseBrightness()
    }

    GlobalShortcut {
        name: "brightnessDecrease"
        description: "Decrease brightness"
        onPressed: root.decreaseBrightness()
    }
}
