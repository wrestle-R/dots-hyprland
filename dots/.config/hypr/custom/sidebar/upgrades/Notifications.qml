pragma Singleton
pragma ComponentBehavior: Bound

import qs.modules.common
import qs
import QtQuick
import Quickshell
import Quickshell.Io
import Quickshell.Services.Notifications

/**
 * Provides extra features not in Quickshell.Services.Notifications:
 *  - Persistent storage
 *  - Popup notifications, with timeout
 *  - Notification groups by app
 */
Singleton {
	id: root
    component Notif: QtObject {
        id: wrapper
        required property int notificationId // Could just be `id` but it conflicts with the default prop in QtObject
        property Notification notification
        property var actions: []
        property bool popup: false
        property bool isTransient: false
        property string appIcon: ""
        property string appName: ""
        property string body: ""
        property string image: ""
        property string summary: ""
        property double time
        property string urgency: "normal"
        property Timer timer

        function cancelTimer() {
            if (!timer) return;
            timer.stop();
            timer.destroy();
            timer = null;
        }
        function release() {
            cancelTimer();
            destroy();
        }
    }

    // Restored history is inert. Only live rows follow D-Bus changes, and only
    // while the server still owns their notification.
    Component {
        id: liveNotifComponent
        Notif {
            id: live
            actions: {
                // The server can invalidate actions while replacing a notification.
                const source = live.notification?.actions;
                const rows = [];
                if (!source) return rows;
                for (const action of source) {
                    if (action) rows.push({identifier: action.identifier, text: action.text});
                }
                return rows;
            }
            isTransient: live.notification?.transient ?? false
            appIcon: live.notification?.appIcon ?? ""
            appName: live.notification?.appName ?? ""
            body: live.notification?.body ?? ""
            image: live.notification?.image ?? ""
            summary: live.notification?.summary ?? ""
            urgency: live.notification?.urgency.toString() ?? "normal"
            onNotificationChanged: {
                if (live.notification === null) root.discardNotification(live.notificationId)
            }
        }
    }

    function notifToJSON(notif) {
        return {
            "notificationId": notif.notificationId,
            "actions": notif.actions,
            "appIcon": notif.appIcon,
            "appName": notif.appName,
            "body": notif.body,
            "image": notif.image,
            "summary": notif.summary,
            "time": notif.time,
            "urgency": notif.urgency,
        }
    }
    function notifToString(notif) {
        return JSON.stringify(notifToJSON(notif), null, 2);
    }

    component NotifTimer: Timer {
        required property int notificationId
        interval: 7000
        running: true
        onTriggered: () => {
            const index = root.list.findIndex((notif) => notif.notificationId === notificationId);
            if (index === -1) {
                destroy();
                return;
            }
            const notifObject = root.list[index];
            notifObject.timer = null;
            if (notifObject.isTransient) root.discardNotification(notificationId);
            else root.timeoutNotification(notificationId);
            destroy()
        }
    }

    property bool silent: false
    property int unread: 0
    property var filePath: Directories.notificationsPath
    property list<Notif> list: []
    // A batch expiry must not rescan history and regroup the remaining
    // popups on every individual flag change.
    property bool expiringPopups: false
    readonly property var noPopups: []
    readonly property var popupList: {
        if (expiringPopups) return noPopups;
        const visible = list.filter(notif => notif.popup);
        return visible.length ? visible : noPopups;
    }
    property bool popupInhibited: (GlobalStates?.sidebarRightOpen ?? false) || silent
    Component {
        id: notifComponent
        Notif {}
    }
    Component {
        id: notifTimerComponent
        NotifTimer {}
    }

    function stringifyList(list) {
        const saved = [];
        for (const item of list) {
            if (!item.isTransient) saved.push(notifToJSON(item));
        }
        return JSON.stringify(saved);
    }

    function appNameListForGroups(groups) {
        return Object.keys(groups).sort((a, b) => {
            // Sort by time, descending
            return groups[b].time - groups[a].time;
        });
    }

    function groupsForList(list, history = null) {
        const groups = Object.create(null);
        list.forEach((notif) => {
            if (!groups[notif.appName]) {
                groups[notif.appName] = {
                    appName: notif.appName,
                    appIcon: notif.appIcon,
                    notifications: [],
                    time: 0
                };
            }
            groups[notif.appName].notifications.push(notif);
            // Always set to the latest time in the group
            const group = groups[notif.appName];
            group.time = history?.[notif.appName]?.time ?? Math.max(group.time, notif.time);
        });
        return groups;
    }

    property var groupsByAppName: groupsForList(root.list)
    property var popupGroupsByAppName: groupsForList(root.popupList, root.groupsByAppName)
    property list<string> appNameList: appNameListForGroups(root.groupsByAppName)
    property list<string> popupAppNameList: appNameListForGroups(root.popupGroupsByAppName)

    // Quickshell's notification IDs starts at 1 on each run, while saved notifications
    // can already contain higher IDs. This is for avoiding id collisions
    property int idOffset
    signal initDone();
    signal notify(notification: var);
    signal discard(id: int);
    signal discardAll();
    signal timeout(id: var);

	NotificationServer {
        id: notifServer
        // actionIconsSupported: true
        actionsSupported: true
        bodyHyperlinksSupported: true
        bodyImagesSupported: true
        bodyMarkupSupported: true
        bodySupported: true
        imageSupported: true
        keepOnReload: false
        persistenceSupported: true

        onNotification: (notification) => {
            notification.tracked = true
            const newNotifObject = liveNotifComponent.createObject(root, {
                "notificationId": notification.id + root.idOffset,
                "notification": notification,
                "time": Date.now(),
            });

            // Popup
            if (!root.popupInhibited || newNotifObject.isTransient) {
                newNotifObject.popup = !root.popupInhibited;
                if (notification.expireTimeout != 0) {
                    newNotifObject.timer = notifTimerComponent.createObject(root, {
                        "notificationId": newNotifObject.notificationId,
                        "interval": notification.expireTimeout < 0 ? (Config?.options.notifications.timeout ?? 7000) : notification.expireTimeout,
                    });
                }
                if (newNotifObject.popup) root.unread++;
            }
            root.list = [...root.list, newNotifObject];
            root.notify(newNotifObject);
            // console.log(notifToString(newNotifObject));
            // Transient popups never enter the saved history.
            if (!newNotifObject.isTransient) notifFileView.setText(stringifyList(root.list));
        }
    }

    function markAllRead() {
        root.unread = 0;
    }

    function discardNotification(id) {
        discardNotifications([id]);
    }

    property var clearing: []
    property real clearProgress: 0
    function clearWithAnimation() {
        if (root.clearing.length || !root.list.length) return;
        root.clearProgress = 0;
        root.clearing = root.list.map(item => item.notificationId);
        clearAnimation.start();
    }

    // One timeline drives the cards and commits the snapshot on its last frame.
    NumberAnimation {
        id: clearAnimation
        target: root
        property: "clearProgress"
        from: 0
        to: 1
        duration: 155
        onFinished: {
            const selected = new Set(root.clearing);
            root.discardNotifications(root.clearing, root.list.every(item => selected.has(item.notificationId)));
            root.clearing = [];
        }
    }

    function discardAllNotifications() {
        discardNotifications(root.list.map(item => item.notificationId), true);
    }

    function discardNotifications(ids, all = false) {
        const wanted = new Set(ids);
        const removed = [];
        const survivors = [];
        for (let i = 0, n = root.list.length; i < n; ++i) {
            const item = root.list[i];
            (wanted.has(item.notificationId) ? removed : survivors).push(item);
        }
        if (!removed.length) return;
        // Dismissing native entries can synchronously invalidate their wrappers.
        // Publish the survivors first, then acknowledge each removed ID once.
        root.list = survivors;
        if (removed.some(item => !item.isTransient))
            notifFileView.setText(stringifyList(root.list));
        for (const item of removed) {
            if (item.notification?.tracked) item.notification.dismiss();
            if (!all) root.discard(item.notificationId);
            item.release();
        }
        if (all) root.discardAll();
    }

    function cancelTimeout(id) {
        const index = root.list.findIndex((notif) => notif.notificationId === id);
        if (root.list[index] != null && !root.list[index].isTransient)
            root.list[index].cancelTimer();
    }

    function timeoutNotification(id) {
        const index = root.list.findIndex((notif) => notif.notificationId === id);
        if (root.list[index] != null)
            root.list[index].popup = false;
        root.timeout(id);
    }

    function timeoutAll() {
        const active = root.popupList;
        if (!active.length || root.expiringPopups) return;
        for (const notif of active) root.timeout(notif.notificationId);
        root.expiringPopups = true;
        try {
            for (const notif of active) {
                // Transient notifications still need their removal timer.
                if (!notif.isTransient) notif.cancelTimer();
                notif.popup = false;
            }
        } finally {
            root.expiringPopups = false;
        }
    }

    function attemptInvokeAction(id, notifIdentifier) {
        console.log("[Notifications] Attempting to invoke action with identifier: " + notifIdentifier + " for notification ID: " + id);
        const notifServerIndex = notifServer.trackedNotifications.values.findIndex((notif) => notif.id + root.idOffset === id);
        console.log("Notification server index: " + notifServerIndex);
        if (notifServerIndex !== -1) {
            const notifServerNotif = notifServer.trackedNotifications.values[notifServerIndex];
            const action = notifServerNotif.actions.find((action) => action.identifier === notifIdentifier);
            // console.log("Action found: " + JSON.stringify(action));
            if (action) action.invoke()
        }
        else {
            console.log("Notification not found in server: " + id)
        }
        root.discardNotification(id);
    }

    function refresh() {
        notifFileView.reload()
    }

    // Setting FileView.path starts the initial read.
    FileView {
        id: notifFileView
        path: Qt.resolvedUrl(filePath)
        onLoaded: {
            const fileContents = notifFileView.text()
            const previous = root.list.slice();
            let maxId = 0
            root.list = JSON.parse(fileContents).map((notif) => {
                maxId = Math.max(maxId, notif.notificationId)
                return notifComponent.createObject(root, {
                    "notificationId": notif.notificationId,
                    "appIcon": notif.appIcon,
                    "appName": notif.appName,
                    "body": notif.body,
                    "image": notif.image,
                    "summary": notif.summary,
                    "time": notif.time,
                    "urgency": notif.urgency,
                });
            });
            previous.forEach(item => item.release());
            console.log("[Notifications] File loaded")
            root.idOffset = maxId
            root.initDone()
        }
        onLoadFailed: (error) => {
            if(error == FileViewError.FileNotFound) {
                console.log("[Notifications] File not found, creating new file.")
                root.list = []
                notifFileView.setText(stringifyList(root.list));
            } else {
                console.log("[Notifications] Error loading file: " + error)
            }
        }
    }
}
