pragma ComponentBehavior: Bound

import qs.modules.common.widgets
import qs.services
import QtQuick
import Quickshell

StyledListView { // Scrollable window
    id: root
    property bool popup: false

    spacing: 5
    animateAppearance: false
    add: Transition {
        NumberAnimation { property: "opacity"; from: 0; to: 1; duration: 135 }
        NumberAnimation { property: "x"; from: 28; to: 0; duration: 165; easing.type: Easing.OutCubic }
    }
    removeDisplaced: Transition {
        NumberAnimation { property: "y"; duration: 180; easing.type: Easing.OutCubic }
    }

    model: ScriptModel {
        values: root.popup ? Notifications.popupAppNameList : Notifications.appNameList
    }
    delegate: NotificationGroup {
        id: card
        required property int index
        required property var modelData
        popup: root.popup
        readonly property bool leaving: !popup && Notifications.clearing.includes(modelData)
        transform: Translate {
            id: offset
            x: card.leaving ? root.width : 0
            Behavior on x {
                enabled: card.leaving
                SequentialAnimation {
                    PauseAnimation { duration: Math.min(60, Math.max(0, card.index) * 15) }
                    NumberAnimation { duration: 155; easing.type: Easing.InCubic }
                }
            }
        }
        width: ListView.view.width // https://doc.qt.io/qt-6/qml-qtquick-listview.html
        notificationGroup: popup ? 
            Notifications.popupGroupsByAppName[modelData] :
            Notifications.groupsByAppName[modelData]
    }
}
