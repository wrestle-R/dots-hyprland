//@ pragma UseQApplication
import QtQuick
import Quickshell
import Quickshell.Io
import qs.modules.common
import qs.services

ShellRoot {
    id: test
    readonly property var monitor: Brightness.monitors[0]
    Component.onCompleted: Config.blockWrites = true

    Timer {
        interval: 850
        running: true
        onTriggered: {
            const m = test.monitor;
            const mode = Quickshell.env("MODE");
            if (mode === "invalid") {
                if (m.ready) throw Error("Accepted invalid backlight data");
                console.log("BRIGHTNESS_OK");
                Qt.quit();
                return;
            }
            if (!m.ready || m.isDdc !== (mode === "ddc") || Math.abs(m.brightness - 0.67) > 1e-6)
                throw Error("Initial brightness");
            mark.running = true;
        }
    }
    Process {
        id: mark
        command: [Quickshell.env("MARK")]
        onExited: {
            if (test.monitor.isDdc) test.monitor.setBrightness(0.70);
            test.monitor.setBrightness(0.72);
            minimum.start();
        }
    }
    Timer {
        id: minimum
        interval: 650
        onTriggered: {
            test.monitor.animateChanges = false;
            test.monitor.setBrightness(0.01);
            black.start();
        }
    }
    Timer {
        id: black
        interval: 450
        onTriggered: {
            test.monitor.setBrightness(0);
            done.start();
        }
    }
    Timer {
        id: done
        interval: 500
        onTriggered: {
            console.log("BRIGHTNESS_OK");
            Qt.quit();
        }
    }
}
