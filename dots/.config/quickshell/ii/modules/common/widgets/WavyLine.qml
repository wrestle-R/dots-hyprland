import qs.modules.common
import QtQuick

Canvas {
    id: root
    property real amplitudeMultiplier: 0.5
    property real frequency: 6
    property color color: Appearance?.colors.colPrimary ?? "#685496"
    property real lineWidth: 4
    property real fullLength: width

    property bool animateWave: false
    readonly property bool drawable: visible && opacity > 0 && !!Window.window?.visible
        && width >= lineWidth && height > 0 && fullLength > 0
    onDrawableChanged: if (drawable) requestPaint()
    onColorChanged: if (drawable) requestPaint()
    onAmplitudeMultiplierChanged: if (drawable) requestPaint()
    onFrequencyChanged: if (drawable) requestPaint()
    onFullLengthChanged: if (drawable) requestPaint()
    onLineWidthChanged: if (drawable) requestPaint()

    FrameAnimation {
        running: root.animateWave && root.drawable
        onTriggered: root.requestPaint()
    }

    onPaint: {
        const ctx = getContext("2d");
        ctx.clearRect(0, 0, width, height);
        if (!drawable) return;

        const start = lineWidth / 2;
        const end = width - start;
        const amplitude = lineWidth * amplitudeMultiplier;
        const radiansPerPixel = frequency * 2 * Math.PI / fullLength;
        const phase = Date.now() / 400;
        const centerY = height / 2;
        ctx.strokeStyle = root.color;
        ctx.lineWidth = root.lineWidth;
        ctx.lineCap = "round";
        ctx.beginPath();
        ctx.moveTo(start, centerY + amplitude * Math.sin(radiansPerPixel * start + phase));
        for (let x = start + 1; x <= end; ++x)
            ctx.lineTo(x, centerY + amplitude * Math.sin(radiansPerPixel * x + phase));
        ctx.stroke();
    }
}
