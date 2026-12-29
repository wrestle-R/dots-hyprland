pragma ComponentBehavior: Bound
import qs.modules.common
import qs.modules.common.widgets
import qs.services
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Quickshell.Widgets

/**
 * Material 3 slider. See https://m3.material.io/components/sliders/overview
 * It doesn't exactly match the spec because it does not make sense to have stuff on a computer that fucking huge.
 * Should be at 3/4 scale...
 */

Slider {
    id: root

    property list<real> stopIndicatorValues: [1]
    property list<real> dividerValues: []
    enum Configuration {
        Wavy = 4,
        XS = 12,
        S = 18,
        M = 30,
        L = 42,
        XL = 72
    }

    property var configuration: StyledSlider.Configuration.S

    property real handleDefaultWidth: 3
    property real handlePressedWidth: 1.5
    property color highlightColor: Appearance.colors.colPrimary
    property color trackColor: Appearance.colors.colSecondaryContainer
    property color handleColor: Appearance.colors.colPrimary
    property color dotColor: Appearance.m3colors.m3onSecondaryContainer
    property color dotColorHighlighted: Appearance.m3colors.m3onPrimary
    property real unsharpenRadius: Appearance.rounding.unsharpen
    property real trackWidth: configuration
    property real trackRadius: trackWidth >= StyledSlider.Configuration.XL ? 21
        : trackWidth >= StyledSlider.Configuration.L ? 12
        : trackWidth >= StyledSlider.Configuration.M ? 9
        : trackWidth >= StyledSlider.Configuration.S ? 6
        : height / 2
    property real handleHeight: (configuration === StyledSlider.Configuration.Wavy) ? 24 : Math.max(33, trackWidth + 9)
    property real handleWidth: root.pressed ? handlePressedWidth : handleDefaultWidth
    property real handleMargins: 4
    property real dividerMargins: 2
    property real trackDotSize: 3
    property bool usePercentTooltip: true
    property string tooltipContent: usePercentTooltip ? `${Math.round(((value - from) / (to - from)) * 100)}%` : `${Math.round(value)}`
    property bool wavy: configuration === StyledSlider.Configuration.Wavy // If true, the progress bar will have a wavy fill effect
    property bool animateWave: true
    property real waveAmplitudeMultiplier: wavy ? 0.5 : 0
    property real waveFrequency: 6
    property real waveFps: 60

    leftPadding: handleMargins
    rightPadding: handleMargins
    property real effectiveDraggingWidth: width - leftPadding - rightPadding

    Layout.fillWidth: true
    from: 0
    to: 1

    property int meterDuration: -1
    Behavior on value { // This makes the adjusted value (like volume) shift smoothly
        enabled: !root.pressed
        SmoothedAnimation {
            duration: root.meterDuration
            velocity: Appearance.animation.elementMoveFast.velocity
        }
    }

    Behavior on handleMargins {
        animation: Appearance.animation.elementMoveFast.numberAnimation.createObject(this)
    }

    component TrackDot: Rectangle {
        required property real value
        property real normalizedValue: (value - root.from) / (root.to - root.from)
        anchors.verticalCenter: parent.verticalCenter
        x: root.handleMargins + (normalizedValue * root.effectiveDraggingWidth) - (root.trackDotSize / 2)
        width: root.trackDotSize
        height: root.trackDotSize
        radius: Appearance.rounding.full
        color: normalizedValue > root.visualPosition ? root.dotColor : root.dotColorHighlighted

        Behavior on color {
            animation: Appearance.animation.elementMoveFast.colorAnimation.createObject(this)
        }
    }

    MouseArea {
        anchors.fill: parent
        onPressed: (mouse) => mouse.accepted = false
        cursorShape: root.pressed ? Qt.ClosedHandCursor : Qt.PointingHandCursor 
    }

    background: Item {
        id: background
        anchors.verticalCenter: parent.verticalCenter
        anchors.horizontalCenter: parent.horizontalCenter
        width: root.width
        implicitHeight: trackWidth
        // Undivided tracks follow the handle directly, with no per-frame arrays.
        readonly property var segments: {
            if (!root.dividerValues.length) return null;
            const left = [0], right = [root.visualPosition];
            const clearance = root.handleMargins + root.handleWidth / 2 - root.dividerMargins;
            for (const value of root.dividerValues) {
                const v = (value - root.from) / (root.to - root.from);
                if (Math.abs(v - root.visualPosition) * root.effectiveDraggingWidth <= clearance) continue;
                if (v < root.visualPosition) left.push(v);
                if (v > root.visualPosition) right.push(v);
            }
            left.push(root.visualPosition);
            right.push(1);
            return {left, right};
        }
        readonly property int leftCount: segments ? segments.left.length - 1 : 1
        readonly property int rightCount: segments ? segments.right.length - 1 : 1

        // A segment has exactly one active fill, including during play/pause.
        Repeater {
            model: background.leftCount

            Loader {
                id: fillSegment
                required property int index
                anchors.verticalCenter: background.verticalCenter
                readonly property var points: background.segments?.left
                readonly property real start: points ? points[index] : 0
                readonly property real end: points ? points[index + 1] : root.visualPosition
                readonly property bool last: index === background.leftCount - 1
                x: start * root.effectiveDraggingWidth + (index > 0 ? root.dividerMargins + root.leftPadding : 0)
                width: end * root.effectiveDraggingWidth + root.leftPadding - x
                    - (last ? root.handleMargins + root.handleWidth / 2 : root.dividerMargins)
                height: root.wavy ? root.height : root.trackWidth
                sourceComponent: root.wavy ? wave : solid

                Component {
                    id: solid
                    Rectangle {
                        color: root.highlightColor
                        topLeftRadius: fillSegment.index === 0 ? root.trackRadius : root.unsharpenRadius
                        bottomLeftRadius: fillSegment.index === 0 ? root.trackRadius : root.unsharpenRadius
                        topRightRadius: root.unsharpenRadius
                        bottomRightRadius: root.unsharpenRadius
                    }
                }
                Component {
                    id: wave
                    WavyLine {
                        frequency: root.waveFrequency
                        fullLength: root.width
                        color: root.highlightColor
                        animateWave: root.animateWave && root.opacity > 0
                    }
                }
            }
        }

        // Fill right
        Repeater {
            model: background.rightCount

            Rectangle {
                required property int index
                anchors.verticalCenter: background.verticalCenter
                readonly property var points: background.segments?.right
                readonly property real start: points ? points[index] : root.visualPosition
                readonly property real end: points ? points[index + 1] : 1
                readonly property bool last: index === background.rightCount - 1
                x: start * root.effectiveDraggingWidth + root.leftPadding
                    + (index > 0 ? root.dividerMargins : root.handleMargins + root.handleWidth / 2)
                width: end * root.effectiveDraggingWidth + root.leftPadding - x
                    + (last ? root.rightPadding : -root.dividerMargins)
                height: trackWidth
                color: root.trackColor
                topRightRadius: last ? root.trackRadius : root.unsharpenRadius
                bottomRightRadius: last ? root.trackRadius : root.unsharpenRadius
                topLeftRadius: root.unsharpenRadius
                bottomLeftRadius: root.unsharpenRadius
            }
        }

        // Stop indicators
        Repeater {
            model: root.stopIndicatorValues
            TrackDot {
                required property real modelData
                value: modelData
                anchors.verticalCenter: parent?.verticalCenter
            }
        }
    }

    handle: Rectangle {
        id: handle

        implicitWidth: root.handleWidth
        implicitHeight: root.handleHeight
        x: root.leftPadding + (root.visualPosition * root.effectiveDraggingWidth) - (root.handleWidth / 2)
        anchors.verticalCenter: parent.verticalCenter
        radius: Appearance.rounding.full
        color: root.handleColor

        Behavior on implicitWidth {
            animation: Appearance?.animation.elementMoveFast.numberAnimation.createObject(this)
        }

        StyledToolTip {
            extraVisibleCondition: root.pressed
            text: root.tooltipContent
            font {
                family: Appearance.font.family.numbers
                variableAxes: Appearance.font.variableAxes.numbers
            }
        }
    }
}
