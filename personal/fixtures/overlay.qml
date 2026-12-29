//@ pragma UseQApplication
import QtQuick
import Quickshell
import qs
import qs.services
import qs.modules.common
import qs.modules.ii.overlay
import qs.modules.ii.overlay.resources

ShellRoot {
    id: test
    property int samples: 0
    function check(ok, why) { if (!ok) throw Error(why) }
    Region { id: mask; regions: OverlayContext.clickableRegions }
    Item {
        width: 900
        height: 650
        Loader {
            id: host
            active: false
            sourceComponent: Resources {
                modelData: ({identifier:"resources", materialSymbol:"memory"})
                onSampleChanged: test.samples++
            }
        }
    }
    Component.onCompleted: Config.blockWrites = true
    Timer {
        running: true
        interval: 450
        onTriggered: {
            const prefs = Persistent.states.overlay
            prefs.open = ["resources"]
            prefs.resources.tabIndex = 0
            host.active = true
            const card = host.item
            test.check(card.label === "—", "empty history")
            ResourceUsage.cpuUsageHistory = [.1, .45]
            test.check(card.label === "45.0%", "CPU label")
            card.tab = 1
            ResourceUsage.memoryUsageHistory = [.3]
            test.samples = 0
            for (let i = 0; i < 40; i++) {
                ResourceUsage.cpuUsageHistory = [i/100]
                ResourceUsage.swapUsageHistory = [i/100]
            }
            test.check(test.samples === 0 && card.label === "30.0%", "inactive samples")
            card.tab = 2
            test.check(card.label === "39.0%", "swap label")
            prefs.resources.pinned = true
            prefs.resources.clickthrough = false
            const region = mask.regions[0]
            test.check(region && region.item === card.contentItem, "input mask")
            for (let i = 0; i < 50; i++) {
                prefs.resources.clickthrough = true
                test.check(mask.regions.length === 0, "stale mask")
                prefs.resources.clickthrough = false
                test.check(mask.regions.length === 1 && mask.regions[0] === region, "region replaced")
            }
            card.close()
            test.check(!OverlayContext.hasPinnedWidgets && !mask.regions.length, "pinned closed")
            prefs.open = ["resources"]
            test.check(OverlayContext.hasPinnedWidgets, "pin not restored")
            host.active = false
            finish.start()
        }
    }
    Timer {
        id: finish
        interval: 150
        onTriggered: {
            test.check(!OverlayContext.hasPinnedWidgets && !mask.regions.length, "teardown")
            console.log("OVERLAY_OK")
            Qt.quit()
        }
    }
    Timer { running: true; interval: 3200; onTriggered: Qt.quit() }
}
