import qs.modules.common
import qs.modules.common.widgets
import qs.services
import QtQuick
import QtQuick.Layouts

StyledPopup {
    id: root
    property bool counted: false
    function trackUptime(open) {
        if (DateTime?.uptimePopups === undefined || counted === open) return;
        counted = open;
        DateTime.uptimePopups += open ? 1 : -1;
    }
    Component.onCompleted: trackUptime(active)
    onActiveChanged: trackUptime(active)
    Component.onDestruction: trackUptime(false)
    property string formattedDate: Qt.locale().toString(DateTime.today ?? DateTime.clock.date, "dddd, MMMM dd, yyyy")
    property string formattedTime: DateTime.time
    property string formattedUptime: DateTime.uptime
    ColumnLayout {
        id: columnLayout
        anchors.centerIn: parent
        spacing: 4

        StyledPopupHeaderRow {
            icon: "calendar_month"
            label: root.formattedDate
        }

        StyledPopupValueRow {
            icon: "timelapse"
            label: Translation.tr("System uptime:")
            value: root.formattedUptime
        }
    }
}
