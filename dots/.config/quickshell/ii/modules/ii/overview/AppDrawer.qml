pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import Quickshell
import qs
import qs.services
import qs.modules.common
import qs.modules.common.widgets

ColumnLayout {
    id: drawer
    spacing: 6
    transformOrigin: Item.Top
    onVisibleChanged: {
        if (visible) reveal.restart();
        else expanded = false;
    }
    onExpandedChanged: {
        if (expanded) catalogRequested = true;
        if (visible) reveal.restart();
    }
    // The retained drawer can reopen many times before its loader expires.
    property bool catalogRequested: false
    readonly property var catalog: {
        if (!catalogRequested) return [];
        // Read each live name once per sort so QML still tracks renames.
        const rows = AppSearch.list.map(app => ({ app, name: app.name }));
        rows.sort((a, b) => a.name.localeCompare(b.name));
        return rows.map(row => row.app);
    }
    ParallelAnimation {
        id: reveal
        NumberAnimation { target: drawer; property: "scale"; from: 0.97; to: 1; duration: 95; easing.type: Easing.OutCubic }
        NumberAnimation { target: grid; property: "opacity"; from: 0.45; to: 1; duration: 85 }
    }
    signal returnToSearch()
    property bool expanded: false
    readonly property int columns: Math.max(3, Math.floor(width / 91))
    readonly property var quickApps: {
        const preferred = [...Config.options.dock.pinnedApps, "zen", "t3code",
            "com.microsoft.VSCode", "io.github.wrestleR.SpotifyTui", "local.hyprland.camera"];
        const installed = AppSearch.byId ?? new Map(AppSearch.list.map(app => [app.id, app]));
        const row = [];
        for (const id of new Set(preferred)) {
            const app = installed.get(id);
            if (app) row.push(app);
            if (row.length === columns) break;
        }
        return row;
    }
    function focusGrid() {
        if (!grid.count) return;
        grid.currentIndex = 0;
        grid.forceActiveFocus();
    }

    RowLayout {
        Layout.fillWidth: true
        Layout.leftMargin: 10
        StyledText {
            Layout.fillWidth: true
            text: drawer.expanded ? Translation.tr("Applications") : Translation.tr("Quick launch")
            color: Appearance.colors.colSubtext
            font.pixelSize: Appearance.font.pixelSize.small
            font.weight: Font.Medium
        }
        RippleButton {
            id: browse
            implicitWidth: label.implicitWidth + 22
            implicitHeight: 30
            buttonRadius: 15
            colBackground: Appearance.colors.colLayer1
            Accessible.name: caption.text
            onClicked: {
                drawer.expanded = !drawer.expanded;
                grid.positionViewAtBeginning();
                drawer.returnToSearch();
            }
            contentItem: RowLayout {
                id: label
                spacing: 4
                StyledText {
                    id: caption
                    Layout.leftMargin: 10
                    text: drawer.expanded ? Translation.tr("Back") : Translation.tr("All apps")
                    font.pixelSize: Appearance.font.pixelSize.small
                }
                MaterialSymbol {
                    Layout.rightMargin: 8
                    iconSize: 17
                    text: drawer.expanded ? "expand_less" : "apps"
                }
            }
        }
    }
    GridView {
        id: grid
        Layout.fillWidth: true
        implicitHeight: drawer.expanded ? Math.min(4, Math.ceil(count / drawer.columns)) * cellHeight : cellHeight
        cellWidth: width / drawer.columns
        cellHeight: 86
        reuseItems: true
        // Keep one row ready beyond the viewport for scrolling.
        cacheBuffer: cellHeight
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        model: drawer.expanded ? drawer.catalog : drawer.quickApps
        Keys.onUpPressed: {
            if (currentIndex < drawer.columns) drawer.returnToSearch();
            else moveCurrentIndexUp();
        }
        Keys.onReturnPressed: currentItem?.clicked()
        Keys.onEnterPressed: currentItem?.clicked()
        delegate: RippleButton {
            id: tile
            property bool pooled: false
            GridView.onReused: pooled = false
            GridView.onPooled: {
                pooled = true
                down = undefined
                if (typeof tile.cancelRipple === "function") tile.cancelRipple()
            }
            required property var modelData
            width: grid.cellWidth
            height: grid.cellHeight
            buttonRadius: 17
            colBackground: grid.activeFocus && GridView.isCurrentItem ? Appearance.colors.colPrimaryContainer : "transparent"
            colBackgroundHover: Appearance.colors.colLayer1Hover
            Accessible.name: modelData.name
            onClicked: {
                GlobalStates.overviewOpen = false;
                LauncherSearch.launchDesktopEntry(modelData);
            }
            contentItem: Column {
                topPadding: 9
                spacing: 6
                Item {
                    anchors.horizontalCenter: parent.horizontalCenter
                    width: 42
                    height: 42
                    Image {
                        id: appIcon
                        anchors.fill: parent
                        asynchronous: drawer.expanded
                        sourceSize: Qt.size(42, 42)
                        fillMode: Image.PreserveAspectFit
                        readonly property string icon: tile.modelData.icon?.trim() ?? ""
                        source: !icon ? "" : icon.startsWith("/") ? "file://" + icon
                            : Quickshell.iconPath(icon, true)
                    }
                    Rectangle {
                        anchors.fill: parent
                        visible: appIcon.status !== Image.Ready
                        radius: 13
                        color: Appearance.colors.colSecondaryContainer
                        StyledText {
                            anchors.centerIn: parent
                            text: visible ? (Array.from(tile.modelData.name.trim())[0]?.toUpperCase() ?? "?") : ""
                            color: Appearance.colors.colOnSecondaryContainer
                            font.pixelSize: 20
                            font.weight: Font.DemiBold
                        }
                    }
                    scale: tile.down ? 0.94 : tile.hovered ? 1.09 : 1
                    Behavior on scale { NumberAnimation { duration: 120; easing.type: Easing.OutCubic } }
                }
                StyledText {
                    id: appLabel
                    width: tile.width - 8
                    anchors.horizontalCenter: parent.horizontalCenter
                    horizontalAlignment: Text.AlignHCenter
                    elide: Text.ElideRight
                    text: tile.modelData.id === "com.microsoft.VSCode" ? "VS Code" : tile.modelData.name
                    textFormat: Text.PlainText
                    font.pixelSize: Appearance.font.pixelSize.smaller
                    // The tooltip owns animated content. Build it only on demand
                    // and release it when a delegate leaves the visible grid.
                    Loader {
                        active: tile.visible && !tile.pooled && tile.hovered && appLabel.truncated
                        sourceComponent: StyledToolTip {
                            parent: appLabel
                            text: tile.modelData.name
                        }
                    }
                }
            }
        }
    }
}
