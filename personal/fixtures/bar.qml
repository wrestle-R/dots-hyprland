//@ pragma UseQApplication
import QtQuick
import Quickshell
import qs
import qs.modules.common
import qs.modules.ii.bar as Bar
import qs.services

ShellRoot {
    id: test
    property int arcChanges: 0
    property int iconChanges: 0
    Connections {
        target: bar.workspaces
        function onBiggestWindowChanged() { test.iconChanges++; }
    }
    Connections {
        target: gauge.arc
        function onDegreeChanged() { test.arcChanges++; }
    }
    Item {
        Bar.Workspaces { id: bar }
        Bar.Resource { id: gauge; percentage: 0.42; iconName: "memory"; warningThreshold: 90 }
    }
    function check(ok, why) { if (!ok) throw Error(why); }
    function windows(name, title, workspace = 1, focus = 0) {
        const clients = [{address:"0x1", focusHistoryID:focus, workspace:{id:workspace}, size:[800,600], monitor:0, class:name, title:title}];
        check(HyprlandData.acceptBatch([JSON.stringify(clients), "[]", "{}", JSON.stringify([{id:workspace}]), '{"id":1}'].join("\n\n\n")), "snapshot");
    }
    Component.onCompleted: Config.blockWrites = true
    Timer {
        running: true; interval: 900
        onTriggered: {
            const prefs = Config.options.bar.workspaces;
            const widget = Config.options.background.widgets.clock;
            const time = Config.options.time;
            test.check(DateTime.clock.precision === SystemClock.Minutes, "digital clock");
            time.format = "hh:mm:ss";
            test.check(DateTime.clock.precision === SystemClock.Seconds, "format with seconds");
            time.secondPrecision = false;
            test.check(DateTime.clock.precision === SystemClock.Minutes, "disabled seconds");
            time.format = "hh:mm";
            time.secondPrecision = true;
            widget.style = "cookie";
            test.check(DateTime.clock.precision === SystemClock.Seconds, "analog clock");
            GlobalStates.screenLocked = true;
            test.check(DateTime.clock.precision === SystemClock.Minutes, "digital lock clock");
            widget.styleLocked = "cookie";
            test.check(DateTime.clock.precision === SystemClock.Seconds, "analog lock clock");
            GlobalStates.screenLocked = false;
            widget.style = "digital";
            time.dateFormat = "ddd hh:mm:ss";
            test.check(DateTime.clock.precision === SystemClock.Seconds, "custom date format");
            test.arcChanges = 0;
            for (let i = 1; i <= 100; ++i) gauge.percentage = 0.42 + i / 25000;
            test.check(test.arcChanges === 0, "arc moved within one percent");
            gauge.percentage = 0.899;
            test.check(!gauge.warning && gauge.arc.degree === 324, "warning rounded up");
            gauge.percentage = 0.901;
            test.check(gauge.warning && test.arcChanges === 1, "missed actual threshold");
            test.windows("kitty", "one");
            const width = bar.implicitWidth;
            test.check(bar.icons.count === 0, "hidden icons allocated");
            test.iconChanges = 0;
            for (let i = 0; i < 200; ++i) test.windows("kitty", "hidden" + i);
            console.log("HIDDEN_UPDATES", test.iconChanges);
            test.check(test.iconChanges === 0, "hidden icon data changed");
            prefs.showAppIcons = true;
            test.check(bar.icons.count === 10 && bar.implicitWidth === width, "icon layout");
            const first = bar.icons.itemAt(0);
            test.check(first.biggestWindow.title === "hidden199", "icon state when enabled");
            test.iconChanges = 0;
            for (let i = 1; i <= 200; ++i) test.windows("kitty", "hidden199", 1, i);
            test.check(test.iconChanges === 0, "focus rebuilt bar labels");
            test.check(HyprlandData.biggestWindowForWorkspace(1).focusHistoryID === 200, "stale focus");
            const icon = first.mainAppIconSource;
            console.log("TITLES_START");
            for (let i = 0; i < 200; i++) test.windows("kitty", "title" + i);
            console.log("TITLES_END");
            test.check(first.biggestWindow.title === "title199" && first.mainAppIconSource === icon, "title refresh");
            test.windows("firefox", "three");
            test.check(first.appClass === "firefox", "stale class");
            test.windows("firefox", "four", 2);
            test.check(!first.biggestWindow && bar.icons.itemAt(1).appClass === "firefox", "move");
            test.check(HyprlandData.acceptBatch(['[]', '[]', '{}', '[]', '{"id":1}'].join("\n\n\n")), "close");
            test.check(!bar.icons.itemAt(1).biggestWindow, "stale icon after close");
            prefs.shown = 4;
            test.check(bar.icons.count === 4, "resize");
            prefs.showAppIcons = false;
            test.check(bar.icons.count === 0, "icon teardown");
            console.log("BAR_OK clock modes, resource thresholds, workspace icons and titles");
            Qt.quit();
        }
    }
    Timer { running: true; interval: 6000; onTriggered: Qt.quit() }
}
