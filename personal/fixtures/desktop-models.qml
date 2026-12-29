import QtQuick
import Quickshell
import qs.services

ShellRoot {
    id: test
    function check(ok, reason) { if (!ok) throw Error(reason) }
    TestBackground { id: bg }
    QtObject { id: extra; property string appId: "App0" }
    Component.onCompleted: {
        SessionWarnings.refresh()
        check(SystemInfo.username === "layout-test", "username")
        check(HyprlandXkb.layoutCodes.length >= 0, "keyboard startup")
        const windows = Array.from({length: 22}, (_, i) => ({appId: "app" + i}))
        TaskbarApps.windows = windows
        const stable = TaskbarApps.apps[3]
        const initial = TaskbarApps.constructed
        for (let i = 0; i < 100; ++i) {
            TaskbarApps.windows = i % 2 ? windows : windows.concat([extra])
            check(TaskbarApps.apps[3] === stable, "unchanged row replaced")
            check(TaskbarApps.apps[2].toplevels.length === (i % 2 ? 1 : 2), "stale window count")
        }
        check(TaskbarApps.constructed - initial === 100, "unexpected allocation count")
        TaskbarApps.windows = [extra, {appId:"IGNORE"}]
        check(TaskbarApps.apps.length === 3 && TaskbarApps.apps[2].toplevels[0] === extra, "window replacement")
        TaskbarApps.togglePin("app0")
        check(TaskbarApps.apps[1].pinned && TaskbarApps.apps[1].appId === "app0", "pinned order")
        TaskbarApps.togglePin("app0")
        check(!TaskbarApps.apps[2].pinned, "unpin")
        TrayService.windows = [{id:"alpha", status:0}, {id:"beta", status:1}, {id:"other", status:0}]
        check(TrayService.pinnedItems.length === 1 && TrayService.unpinnedItems.length === 1, "passive")
        TrayService.togglePin("other")
        check(TrayService.pinnedItems.length === 2, "tray pin")
        TrayService.invertPins = true
        check(TrayService.unpinnedItems.length === 2 && !TrayService.pinnedItems.length, "tray inversion")
    }
    Timer {
        interval: 90; running: true
        onTriggered: { bg.wall = "intermediate"; bg.wall = "second" }
    }
    Timer {
        interval: 700; running: true
        onTriggered: {
            test.check(bg.dimensions.width === 700 && bg.dimensions.height === 1200, "stale wallpaper")
            test.check(SessionWarnings.downloadRunning, "missing partial download")
            test.check(SystemInfo.distroId !== "unknown", "OS info")
            test.check(HyprlandXkb.currentLayoutCode === "us", "base layout")
            HyprlandXkb.currentLayoutName = "English (US, intl., with dead keys)"
            test.check(HyprlandXkb.currentLayoutCode === "us:intl", "variant")
            HyprlandXkb.currentLayoutName = "unlisted"
            test.check(HyprlandXkb.currentLayoutCode === "", "stale layout")
            bg.wall = "bad"
            finish.start()
        }
    }
    Timer {
        id: finish; interval: 250
        onTriggered: {
            test.check(bg.dimensions.width === 700, "zero dimensions")
            console.log("DESKTOP_OK: shared probes, taskbar identities, pins, tray, layouts and downloads")
            Qt.quit()
        }
    }
    Timer { running: true; interval: 2500; onTriggered: Qt.quit() }
}
