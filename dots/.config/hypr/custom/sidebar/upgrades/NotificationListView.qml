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
        visible: notifications.length > 0
        readonly property bool leaving: !popup && Notifications.clearing.length > 0 && notifications.length > 0
            && notifications.every(n => Notifications.clearing.includes(n.notificationId))
        transform: Translate {
            x: {
                if (!card.leaving) return 0;
                // Stagger the start, but finish together with the count update.
                const delay = Math.min(0.13, Math.max(0, card.index) * 0.04);
                const progress = Math.max(0, (Notifications.clearProgress - delay) / (1 - delay));
                return root.width * progress * progress * progress;
            }
        }
        width: ListView.view.width // https://doc.qt.io/qt-6/qml-qtquick-listview.html
        notificationGroup: popup ?
            Notifications.popupGroupsByAppName[modelData] :
            Notifications.groupsByAppName[modelData]
    }
}
