import qs.modules.common
import qs.modules.common.widgets
import qs.services
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Item {
    id: root

    NotificationListView { // Scrollable window
        id: listview
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.bottom: statusRow.top
        anchors.bottomMargin: 5

        clip: true
        popup: false
    }

    Column {
        anchors.centerIn: listview
        visible: !Notifications.list.length && listview.height >= 24
        spacing: 6
        MaterialSymbol {
            visible: listview.height >= 78
            anchors.horizontalCenter: parent.horizontalCenter
            text: "notifications_none"
            iconSize: listview.height >= 135 ? 54 : 32
            color: Appearance.colors.colSubtext
        }
        StyledText {
            anchors.horizontalCenter: parent.horizontalCenter
            text: Translation.tr("No notifications")
            color: Appearance.colors.colSubtext
        }
    }
    ButtonGroup {
        id: statusRow
        anchors {
            left: parent.left
            right: parent.right
            bottom: parent.bottom
        }

        NotificationStatusButton {
            Layout.fillWidth: false
            buttonIcon: "notifications_paused"
            toggled: Notifications.silent
            onClicked: () => {
                Notifications.silent = !Notifications.silent;
            }
        }
        NotificationStatusButton {
            id: countButton
            enabled: false
            Layout.fillWidth: true
            Layout.minimumWidth: 0
            Accessible.name: countLabel.text
            StyledText {
                id: countLabel
                anchors.fill: parent
                anchors.leftMargin: more.visible ? 36 : 10
                anchors.rightMargin: anchors.leftMargin
                horizontalAlignment: Text.AlignHCenter
                elide: Text.ElideRight
                color: countButton.colText
                text: Notifications.list.length === 1 ? Translation.tr("1 notification")
                    : Translation.tr("%1 notifications").arg(Notifications.list.length)
            }
            MaterialSymbol {
                id: more
                anchors.right: parent.right
                anchors.rightMargin: 10
                anchors.verticalCenter: parent.verticalCenter
                visible: !listview.atYEnd && listview.contentHeight > listview.height
                text: "expand_more"
                iconSize: 18
            }
        }
        NotificationStatusButton {
            Layout.fillWidth: false
            buttonIcon: "delete_sweep"
            onClicked: () => {
                Notifications.clearWithAnimation()
            }
        }
    }
}