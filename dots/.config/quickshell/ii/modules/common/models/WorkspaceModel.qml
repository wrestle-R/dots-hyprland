import QtQuick
import Quickshell.Wayland
import Quickshell.Hyprland
import qs.services
import qs.modules.common as C

NestableObject {
    id: root

    required property HyprlandMonitor monitor
    readonly property var liveMonitorData: HyprlandData.monitors.find(m => m.id === monitor?.id)
    readonly property Toplevel activeWindow: ToplevelManager.activeToplevel
    readonly property int activeWorkspace: monitor?.activeWorkspace?.id ?? 1
    readonly property bool currentWorkspaceNotFake: activeWindow?.activated ?? false // Active empty workspace = fake. At least, that's how I like to call it.
    readonly property int fakeWorkspace: currentWorkspaceNotFake ? -9999 : activeWorkspace
    readonly property int shownCount: C.Config.options.bar.workspaces.shown
    readonly property int group: Math.floor((activeWorkspace - 1) / shownCount)
    readonly property var specialWorkspace: liveMonitorData?.specialWorkspace
    readonly property string specialWorkspaceName: specialWorkspace?.name.replace("special:", "") ?? "special"
    readonly property bool specialWorkspaceActive: specialWorkspaceName !== ""

    // A title or focus change need not rebuild workspace occupancy.
    readonly property list<bool> occupied: {
        // The IPC list omits temporary lock workspaces and IDs above 100.
        const ids = (root.group + 1) * root.shownCount > 100
            ? Hyprland.workspaces.values.map(ws => ws.id) : HyprlandData.workspaceIds;
        const available = new Set(ids);
        return Array.from({length: root.shownCount}, (_, i) => available.has(root.getWorkspaceIdAt(i)));
    }
    // Numbers use workspace membership alone. Subscribe to clients only for icons.
    readonly property var biggestWindow: C.Config.options.bar.workspaces.showAppIcons
        ? Array.from({length: root.shownCount}, (_, i) => HyprlandData.barWindowForWorkspace(root.getWorkspaceIdAt(i)))
        : []

    function getWorkspaceId(group, index) {
        return group * root.shownCount + index + 1;
    }
    function getWorkspaceIdAt(index) {
        return root.getWorkspaceId(root.group, index);
    }
}
