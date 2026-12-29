pragma ComponentBehavior: Bound
import qs
import qs.modules.common
import qs.modules.common.functions
import QtQuick
import Quickshell
import Quickshell.Io
import Quickshell.Hyprland

Scope {
    id: root

    OcrPreload {
        id: preload
        launcher: FileUtils.trimFileProtocol(`${Directories.config}/hypr/custom/scripts/screen-ocr`)
    }

    Connections {
        target: GlobalStates
        function onRegionSelectorOpenChanged() {
            if (!GlobalStates.regionSelectorOpen) {
                preload.cancel();
                root.session = "";
                root.recordingScreen = null;
            }
        }
        function onRegionScreenshotRequested() { root.screenshot(); }
        function onSelectRecordingRegion(sound) {
            root.action = sound ? RegionSelection.SnipAction.RecordWithSound : RegionSelection.SnipAction.Record;
            root.selectionMode = RegionSelection.SelectionMode.RectCorners;
            GlobalStates.regionSelectorOpen = true;
        }
    }

    function dismiss() {
        GlobalStates.regionSelectorOpen = false
    }

    property string session: ""
    property var recordingScreen: null
    function startRecording(screen, command) {
        if (session) return;
        session = Date.now().toString();
        recordingScreen = screen;
        Quickshell.execDetached([command[0], "--region-session", Quickshell.shellPath(""), session, ...command.slice(1)]);
    }

    property var action: RegionSelection.SnipAction.Copy
    property var selectionMode: RegionSelection.SelectionMode.RectCorners
    
    Variants {
        model: Quickshell.screens
        delegate: Loader {
            id: regionSelectorLoader
            required property var modelData
            active: GlobalStates.regionSelectorOpen && (!root.recordingScreen || root.recordingScreen === modelData)

            sourceComponent: RegionSelection {
                screen: regionSelectorLoader.modelData
                onDismiss: root.dismiss()
                onRecordRegion: command => root.startRecording(regionSelectorLoader.modelData, command)
                submitOcr: argv => preload.submit(argv)
                action: root.action
                selectionMode: root.selectionMode
            }
        }
    }

    function screenshot() {
        GlobalStates.cancelRecordingCheck()
        if (GlobalStates.regionSelectorOpen) root.dismiss()
        root.action = RegionSelection.SnipAction.Copy
        root.selectionMode = RegionSelection.SelectionMode.RectCorners
        GlobalStates.regionSelectorOpen = true
    }

    function search() {
        GlobalStates.cancelRecordingCheck()
        if (GlobalStates.regionSelectorOpen) root.dismiss()
        root.action = RegionSelection.SnipAction.Search
        if (Config.options.search.imageSearch.useCircleSelection) {
            root.selectionMode = RegionSelection.SelectionMode.Circle
        } else {
            root.selectionMode = RegionSelection.SelectionMode.RectCorners
        }
        GlobalStates.regionSelectorOpen = true
    }

    function ocr() {
        GlobalStates.cancelRecordingCheck()
        if (GlobalStates.regionSelectorOpen) root.dismiss()
        preload.prepare()
        root.action = RegionSelection.SnipAction.CharRecognition
        root.selectionMode = RegionSelection.SelectionMode.RectCorners
        GlobalStates.regionSelectorOpen = true
    }

    function record() { GlobalStates.toggleRegionRecording(false); }
    function recordWithSound() { GlobalStates.toggleRegionRecording(true); }

    IpcHandler {
        target: "region"

        function finished(token: string): void {
            if (token && root.session === token) root.dismiss();
        }

        function screenshot() {
            root.screenshot()
        }
        function search() {
            root.search()
        }
        function ocr() {
            root.ocr()
        }
        function record() {
            root.record()
        }
        function recordWithSound() {
            root.recordWithSound()
        }
    }

    GlobalShortcut {
        name: "regionScreenshot"
        description: "Takes a screenshot of the selected region"
        onPressed: root.screenshot()
    }
    GlobalShortcut {
        name: "regionSearch"
        description: "Searches the selected region"
        onPressed: root.search()
    }
    GlobalShortcut {
        name: "regionOcr"
        description: "Recognizes text in the selected region"
        onPressed: root.ocr()
    }
    GlobalShortcut {
        name: "regionRecord"
        description: "Records the selected region"
        onPressed: root.record()
    }
    GlobalShortcut {
        name: "regionRecordWithSound"
        description: "Records the selected region with sound"
        onPressed: root.recordWithSound()
    }
}
