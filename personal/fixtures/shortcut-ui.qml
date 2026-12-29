//@ pragma UseQApplication
import QtQuick
import Quickshell
import qs.services
import qs.modules.common
import qs.modules.ii.cheatsheet
import qs.modules.ii.bar as Bar
import qs.modules.ii.verticalBar as Vertical
ShellRoot {
 id: root
 property int updates:0
 Connections { target: HyprlandKeybinds; function onCategoriesChanged(){root.updates++} }
 Component.onCompleted: Config.blockWrites=true
 Item {
    CheatsheetKeybinds { id: view; width:1000;height:500 }
    Bar.Media {}
    Vertical.VerticalMedia {}
 }
 Timer {
    interval: 450; running:true;repeat:true
    property int step:0
    onTriggered: {
        if (view.rows.count!==3 || view.rows.itemAt(1).bindings.length!==1) throw Error("rows")
        const first=view.rows.itemAt(0)
        if(first.transformDescription(first.bindings[0],first.categoryName)!=="Example") throw Error("category")
        if(MprisController.progressViews!==2) throw Error("media subscription count")
        if(step++===0){HyprlandKeybinds.reloadTest();return}
        if(root.updates!==1) throw Error("duplicate update")
        console.log("UI_OK")
        Qt.quit()
    }
 }
 Timer {running:true;interval:3000;onTriggered:Qt.quit()}
}
