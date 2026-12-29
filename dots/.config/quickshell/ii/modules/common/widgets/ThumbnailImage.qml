import QtQuick
import Quickshell
import Quickshell.Io
import qs.modules.common
import qs.modules.common.widgets
import qs.modules.common.functions

/**
 * Thumbnail image. The helper refreshes stale files and publishes them atomically.
 * See Freedesktop's spec: https://specifications.freedesktop.org/thumbnail-spec/thumbnail-spec-latest.html
 */
StyledImage {
    id: root

    property bool generateThumbnail: true
    required property string sourcePath
    property string thumbnailSizeName: Images.thumbnailSizeNameForDimensions(sourceSize.width, sourceSize.height)
    property string thumbnailPath: {
        if (sourcePath.length == 0) return;
        const resolvedUrlWithoutFileProtocol = sourcePath.startsWith("/") ? sourcePath : FileUtils.trimFileProtocol(`${Qt.resolvedUrl(sourcePath)}`);
        const encodedUrlWithoutFileProtocol = resolvedUrlWithoutFileProtocol.split("/").map(part => encodeURIComponent(part)).join("/");
        const md5Hash = Qt.md5(`file://${encodedUrlWithoutFileProtocol}`);
        return `${Directories.genericCache}/thumbnails/${thumbnailSizeName}/${md5Hash}.png`;
    }
    source: thumbnailPath

    asynchronous: true
    smooth: true
    mipmap: false

    opacity: status === Image.Ready ? 1 : 0
    Behavior on opacity {
        animation: Appearance.animation.elementMoveFast.numberAnimation.createObject(this)
    }

    onThumbnailPathChanged: generateDelay.restart()
    Timer {
        id: generateDelay
        interval: 100
        onTriggered: {
            if (!root.generateThumbnail || !root.sourcePath || !root.thumbnailPath) return;
            if (thumbnailGeneration.running) {
                restart();
                return;
            }
            thumbnailGeneration.updated = false
            thumbnailGeneration.output = FileUtils.trimFileProtocol(root.thumbnailPath);
            thumbnailGeneration.exec([FileUtils.trimFileProtocol(Directories.scriptPath) + "/thumbnails/generate-thumbnails-magick.sh",
                "--size", root.thumbnailSizeName, "--file", FileUtils.trimFileProtocol(root.sourcePath)])
        }
    }
    Process {
        id: thumbnailGeneration
        property string output
        property bool updated: false
        stdout: SplitParser {
            onRead: line => { if (line.startsWith("FILE ")) thumbnailGeneration.updated = true }
        }
        onExited: (exitCode, exitStatus) => {
            if (exitCode === 0 && (updated || root.status === Image.Error) && output === FileUtils.trimFileProtocol(root.thumbnailPath)) { // Force reload if thumbnail had to be generated
                root.source = "";
                root.source = Qt.binding(() => root.thumbnailPath); // Force reload
            }
        }
    }
}
