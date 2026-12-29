import qs.services
import qs.modules.common
import qs.modules.common.widgets
import QtQuick
import QtQuick.Effects

Canvas { // Visualizer
    id: root
    property var points: []
    property real maxVisualizerValue: 1000
    property int smoothing: 2
    property bool live: true
    property color color: Appearance.m3colors.m3primary

    onLiveChanged: requestPaint()
    onPointsChanged: if (live && visible) requestPaint()
    onVisibleChanged: if (visible) requestPaint()
    onColorChanged: if (live && visible) requestPaint()
    onSmoothingChanged: if (live && visible) requestPaint()
    onMaxVisualizerValueChanged: if (live && visible) requestPaint()

    // Sum the clamped edges once, then add and remove one sample per point.
    function trace(ctx, samples, radius, maxVal, w, h) {
        const n = samples.length;
        const count = 2 * radius + 1;
        let sum = samples[0] * (radius + 1);
        for (let j = 1; j <= radius; ++j)
            sum += samples[Math.min(n - 1, j)];

        ctx.moveTo(0, h);
        for (let i = 0; i < n; ++i) {
            ctx.lineTo(i * w / (n - 1), h - (sum / count / maxVal) * h);
            sum += samples[Math.min(n - 1, i + radius + 1)] - samples[Math.max(0, i - radius)];
        }
    }

    anchors.fill: parent
    onPaint: {
        const ctx = getContext("2d");
        const w = width, h = height;
        ctx.clearRect(0, 0, w, h);
        if (!root.live || root.points.length < 2) return;

        ctx.beginPath();
        trace(ctx, root.points, Math.max(0, root.smoothing), root.maxVisualizerValue || 1, w, h);
        ctx.lineTo(w, h);
        ctx.closePath();

        ctx.fillStyle = Qt.rgba(
            root.color.r,
            root.color.g,
            root.color.b,
            0.15
        );
        ctx.fill();
    }

    layer.enabled: live
    layer.effect: MultiEffect { // Blur a bit to obscure away the points
        source: root
        saturation: 0.2
        blurEnabled: true
        blurMax: 7
        blur: 1
    }
}