import qs.modules.common
import qs.services
import QtQuick
import Quickshell
import Quickshell.Hyprland
import Quickshell.Io
pragma Singleton
pragma ComponentBehavior: Bound

Singleton {
    id: root
    property bool barOpen: true
    property bool crosshairOpen: false
    property bool sidebarLeftOpen: false
    property bool sidebarRightOpen: false
    property bool mediaControlsOpen: false
    property bool osdBrightnessOpen: false
    property bool osdVolumeOpen: false
    property bool oskOpen: false
    property bool overlayOpen: false
    property bool overviewOpen: false
    property bool regionSelectorOpen: false
    signal regionScreenshotRequested()
    signal selectRecordingRegion(bool sound)

    // Check once per shortcut, before either panel creates capture workers.
    // A second press during selection cancels it. A failed stop leaves the
    // recording border intact until the recorder itself exits.
    function toggleRegionRecording(sound) {
        if (stopRecorder.running || stopRecorder.pending) return;
        stopRecorder.pending = true;
        stopRecorder.sound = sound;
        stopRecorder.wasOpen = regionSelectorOpen;
        stopRecorder.running = true;
    }
    function cancelRecordingCheck() {
        stopRecorder.pending = false;
    }
    Process {
        id: stopRecorder
        property bool pending: false
        property bool sound: false
        property bool wasOpen: false
        command: [Directories.recordScriptPath, "--stop-if-running"]
        onExited: (code, status) => {
            if (!pending) return;
            pending = false;
            if (status !== 0 || (code !== 0 && code !== 1)) return;
            if (wasOpen) root.regionSelectorOpen = false;
            else if (code === 1 && !root.regionSelectorOpen) root.selectRecordingRegion(sound);
        }
    }
    property bool searchOpen: false
    property bool screenLocked: false
    property bool screenLockContainsCharacters: false
    property bool screenUnlockFailed: false
    property bool screenTranslatorOpen: false
    property bool sessionOpen: false
    property bool superDown: false
    property bool superReleaseMightTrigger: true
    property bool wallpaperSelectorOpen: false
    property bool workspaceShowNumbers: false

    onSidebarRightOpenChanged: {
        if (GlobalStates.sidebarRightOpen) {
            Notifications.timeoutAll();
            Notifications.markAllRead();
        }
    }

    GlobalShortcut {
        name: "workspaceNumber"
        description: "Hold to show workspace numbers, release to show icons"

        onPressed: {
            root.superDown = true
        }
        onReleased: {
            root.superDown = false
        }
    }
}