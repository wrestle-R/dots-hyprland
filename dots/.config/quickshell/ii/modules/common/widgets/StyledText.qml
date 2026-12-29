import qs.modules.common
import QtQuick

Text {
    id: root
    property bool animateChange: false
    property real animationDistanceX: 0
    property real animationDistanceY: 6

    renderType: Text.NativeRendering
    verticalAlignment: Text.AlignVCenter
    property bool shouldUseNumberFont: /^\d+$/.test(root.text)
    property var defaultFont: shouldUseNumberFont ? Appearance.font.family.numbers : Appearance.font.family.main
    
    font {
        hintingPreference: Font.PreferDefaultHinting
        family: defaultFont
        pixelSize: Appearance?.font.pixelSize.small ?? 15
        variableAxes: shouldUseNumberFont ? ({}) : Appearance.font.variableAxes.main
    }
    color: Appearance?.m3colors.m3onBackground ?? "black"
    linkColor: Appearance?.m3colors.m3primary

    // Install once on first opt-in. Ordinary labels need no timeline or transform.
    Behavior on text {
        id: transition
        enabled: root.animateChange
        function install() {
            if (enabled && !animation) animation = motion.createObject(root)
        }
        Component.onCompleted: install()
        onEnabledChanged: if (motion) install()
    }

    Component {
        id: motion
        SequentialAnimation {
            id: sequence
            property Translate offset: Translate {}
            Component.onCompleted: root.transform.push(offset)
            alwaysRunToEnd: true
            ParallelAnimation {
                NumberAnimation { target: sequence.offset; property: "x"; to: -root.animationDistanceX; duration: 150; easing.type: Easing.InSine }
                NumberAnimation { target: sequence.offset; property: "y"; to: -root.animationDistanceY; duration: 150; easing.type: Easing.InSine }
                NumberAnimation { target: root; property: "opacity"; to: 0; duration: 150; easing.type: Easing.InSine }
            }
            PropertyAction {}
            PropertyAction { target: sequence.offset; property: "x"; value: root.animationDistanceX }
            PropertyAction { target: sequence.offset; property: "y"; value: root.animationDistanceY }
            ParallelAnimation {
                NumberAnimation { target: sequence.offset; properties: "x,y"; to: 0; duration: 150; easing.type: Easing.OutSine }
                NumberAnimation { target: root; property: "opacity"; to: 1; duration: 150; easing.type: Easing.OutSine }
            }
        }
    }
}
