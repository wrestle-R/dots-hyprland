pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Quickshell
import Quickshell.Hyprland
import Qt5Compat.GraphicalEffects
import qs
import qs.services
import qs.modules.common
import qs.modules.common.widgets
import qs.modules.ii.overlay

StyledOverlayWidget {
    id: root
    minimumWidth: 300
    minimumHeight: 200
    readonly property var resources: [
        {icon: "planner_review", name: Translation.tr("CPU")},
        {icon: "memory", name: Translation.tr("RAM")},
        {icon: "swap_horiz", name: Translation.tr("Swap")}
    ]

    contentItem: OverlayBackground {
        id: contentItem
        radius: root.contentRadius
        property real padding: 4
        ColumnLayout {
            id: contentColumn
            anchors {
                fill: parent
                margins: parent.padding
            }
            spacing: 8

            SecondaryTabBar {
                id: tabBar

                currentIndex: Persistent.states.overlay.resources.tabIndex
                Component.onCompleted: if (currentIndex === 0) ResourceUsage.requestCpuFrequency()
                onCurrentIndexChanged: {
                    if (currentIndex >= 0) Persistent.states.overlay.resources.tabIndex = currentIndex
                    if (currentIndex === 0) ResourceUsage.requestCpuFrequency()
                }

                Repeater {
                    model: root.resources.length
                    delegate: SecondaryTabButton {
                        required property int index
                        property var modelData: root.resources[index]
                        buttonIcon: modelData.icon
                        buttonText: modelData.name
                    }
                }
            }

            ResourceSummary {
                Layout.margins: 8
                history: {
                    switch (tabBar.currentIndex) {
                    case 0: return ResourceUsage.cpuUsageHistory
                    case 1: return ResourceUsage.memoryUsageHistory
                    case 2: return ResourceUsage.swapUsageHistory
                    default: return []
                    }
                }
                maxAvailableString: {
                    switch (tabBar.currentIndex) {
                    case 0: return ResourceUsage.maxAvailableCpuString
                    case 1: return ResourceUsage.maxAvailableMemoryString
                    case 2: return ResourceUsage.maxAvailableSwapString
                    default: return "--"
                    }
                }
            }
        }
    }

    component ResourceSummary: RowLayout {
        id: resourceSummary
        required property var history
        required property string maxAvailableString
        Layout.fillWidth: true
        Layout.fillHeight: true
        spacing: 12

        ColumnLayout {
            spacing: 2
            StyledText {
                text: resourceSummary.history.length
                    ? (resourceSummary.history[resourceSummary.history.length - 1] * 100).toFixed(1) + "%"
                    : "—"
                font {
                    family: Appearance.font.family.numbers
                    variableAxes: Appearance.font.variableAxes.numbers
                    pixelSize: Appearance.font.pixelSize.huge
                }
            }
            StyledText {
                text: Translation.tr("of %1").arg(resourceSummary.maxAvailableString)
                font {
                    // family: Appearance.font.family.numbers
                    // variableAxes: Appearance.font.variableAxes.numbers
                    pixelSize: Appearance.font.pixelSize.smallie
                }
                color: Appearance.colors.colSubtext
            }
            Item {
                Layout.fillHeight: true
            }
        }
        Rectangle {
            id: graphBg
            Layout.fillWidth: true
            Layout.fillHeight: true
            radius: Appearance.rounding.small
            color: Appearance.colors.colSecondaryContainer
            layer.enabled: true
            layer.effect: OpacityMask {
                maskSource: Rectangle {
                    width: graphBg.width
                    height: graphBg.height
                    radius: graphBg.radius
                }
            }
            Graph {
                anchors.fill: parent
                values: resourceSummary.history
                points: ResourceUsage.historyLength
                alignment: Graph.Alignment.Right
            }
        }
    }
}
