import QtQuick
import qs.modules.common
import qs.modules.common.functions

/*
 * Simple one value line graph
 */
Canvas {
    id: root

    enum Alignment { Left, Right }

    required property var values
    property int points: values.length
    property color color: Appearance.colors.colPrimary
    property real fillOpacity: 0.5
    property var alignment: Graph.Alignment.Left

    onPointsChanged: root.requestPaint()
    onAlignmentChanged: root.requestPaint()
    onColorChanged: root.requestPaint()
    onValuesChanged: root.requestPaint()
    onPaint: {
        var ctx = getContext("2d")
        ctx.clearRect(0, 0, width, height)
        if (!root.values || root.values.length < 2 || root.points < 2)
            return

        var n = root.points
        var dx = width / (n - 1)
        ctx.strokeStyle = root.color
        ctx.fillStyle = ColorUtils.transparentize(root.color, 1 - root.fillOpacity)
        ctx.lineWidth = 2
        ctx.beginPath()
        const samples = root.values
        const count = Math.min(n, samples.length)
        const right = root.alignment === Graph.Alignment.Right
        const start = right ? samples.length - count : 0
        const offset = right ? n - count : 0
        const h = height
        ctx.moveTo(offset * dx, h)
        for (let i = 0; i < count; ++i)
            ctx.lineTo((offset + i) * dx, h - samples[start + i] * h)
        ctx.stroke()
        ctx.lineTo(width, height)
        ctx.fill()
    }
}
