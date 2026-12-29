import qs
import qs.services
import qs.modules.common
import qs.modules.common.widgets
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Quickshell
import Quickshell.Io

FocusScope {
    id: root
    property bool active: GlobalStates.sidebarLeftOpen
    property string kind: "todo"
    property var state: ({items: [], outbox: []})
    property bool connected: false
    property string errorText: ""
    property var suggestions: []
    property string searchedText: ""
    property string searchedAccount: ""
    readonly property string executable: Quickshell.env("HOME") + "/.local/bin/tick-and-done"
    readonly property var unfinished: (state.items || []).filter(i => i.kind === root.kind && !i.done && !i.deletedAt && !i.parentId).sort((a,b) => a.position-b.position || a.id.localeCompare(b.id))
    readonly property var finished: (state.items || []).filter(i => i.kind === root.kind && i.done && !i.deletedAt && !i.parentId)
        .map(item => ({item, updated: Date.parse(item.updatedAt)}))
        .sort((a, b) => b.updated - a.updated)
        .map(row => row.item)
    readonly property int completedSlots: Math.max(0, Math.floor(rows.height / 38) - unfinished.length - 1)
    readonly property var items: unfinished.concat(finished.slice(0, completedSlots))
    property string completing: ""
    Timer {
        id: completion
        interval: 140
        property var savedState
        onTriggered: {
            root.state = savedState;
            root.completing = "";
            savedState = null;
            if (root.pendingRead) changed.restart();
        }
    }
    property bool watching: false
    property bool pendingRead: false
    property int session: 0
    property bool focusPending: false
    function focusActiveItem() {
        focusPending = !connected;
        if (active && visible && connected) input.forceActiveFocus();
    }
    function refresh() {
        if (!active || !visible) return;
        if (read.running || write.running || completion.running) { pendingRead = true; return; }
        pendingRead = false;
        read.session = session;
        read.running = true;
    }
    function mutate(value) {
        if (!active || !connected || write.running || completion.running) return;
        value.expectedAccount = root.state._account;
        write.checkedId = value.action === "toggle" ? value.id : "";
        write.draft = value.action === "add" ? input.text : "";
        write.kind = root.kind;
        write.account = root.state._account;
        write.session = session;
        write.command = [executable, "--ipc", JSON.stringify(value)];
        write.running = true;
    }
    function addManual() {
        if (input.text.trim()) mutate({action:"add", kind, title:input.text.trim()});
    }
    onKindChanged: {input.text=""; suggestions=[];errorText="";}
    onActiveChanged: {
        session++;
        if (active) {
            kind = "todo";
            refresh();
            Qt.callLater(focusActiveItem);
        } else {
            completion.stop();
            completing = "";
            completion.savedState = null;
            connected = false;
            searchDelay.stop();
            suggestions = [];
        }
    }
    Component.onCompleted: if (active) refresh()
    FileView {
        id: marker
        path: root.active ? Quickshell.env("XDG_RUNTIME_DIR") + "/tick-and-done.changed" : ""
        watchChanges: root.active
        onFileChanged: changed.restart()
        onLoadFailed: root.watching = false
    }
    Timer { id: changed; interval: 60; onTriggered: root.refresh() }
    // The app holds this stream until exit. A crash closes it without a
    // marker write. When hidden, drop the stream and stop all retries.
    Socket {
        id: lifetime
        path: Quickshell.env("XDG_RUNTIME_DIR") + "/tick-and-done.sock"
        readonly property bool wanted: root.active && root.visible && root.connected && root.watching
        connected: wanted
        function lost() {
            if (wanted && !connected) {
                root.connected = false;
                root.suggestions = [];
            }
        }
        onError: Qt.callLater(lost)
        onConnectionStateChanged: {
            if (connected) {
                lifetime.write('{"action":"watch"}\n');
                lifetime.flush();
            } else Qt.callLater(lost);
        }
    }
    // Old desktop builds without lifetime subscriptions still reconcile.
    Timer { interval: root.connected ? 10000 : 3500; repeat: true; running: root.active && root.visible && (!root.connected || !root.watching); onTriggered: root.refresh() }
    Timer { id: searchDelay; interval: 350; onTriggered: {
        if (!root.active || !root.connected || root.kind !== "movie" || input.text.trim().length < 2 || search.running) return;
        root.searchedText=input.text.trim();
        root.searchedAccount=root.state._account;
        search.command=[root.executable,"--ipc",JSON.stringify({action:"search",query:root.searchedText,expectedAccount:root.searchedAccount})];search.running=true;
    } }
    Process {
        id: read
        property int session: 0
        command: [root.executable, "--ipc", JSON.stringify({action:"state"})]
        stdout: StdioCollector { id: reply }
        onExited: code => {
            if (write.running || completion.running) root.pendingRead = true;
            else if (root.active && session === root.session) {
                try {
                    const data = JSON.parse(reply.text);
                    if (code !== 0 || data.error || !data._account || !Array.isArray(data.items)) throw Error();
                    if (root.state._account !== data._account) {
                        root.suggestions = [];
                        input.text = "";
                        root.errorText = "";
                    }
                    if (!root.connected || data._account !== root.state._account || data._version === undefined || data._version !== root.state._version)
                        root.state = data;
                    root.watching = data._watch === true && data._liveness === true;
                    root.connected = true;
                    if (root.focusPending) Qt.callLater(root.focusActiveItem);
                } catch (e) {
                    root.connected = false;
                    root.suggestions = [];
                }
            }
            if (root.pendingRead) changed.restart();
        }
    }
    Process {
        id: write
        property int session
        property string account
        property string checkedId
        property string draft
        property string kind
        stdout: StdioCollector { id: saved }
        onExited: code => {
            // A committed write can outlive the view. Only acknowledge its own
            // unchanged draft. A reopened view still refreshes its account.
            if (account === root.state._account) {
                try {
                    const data = JSON.parse(saved.text);
                    if (code !== 0 || data.error || data._account !== root.state._account)
                        throw Error(data.error || "Could not save. Try again.");
                    if (root.active && session === root.session && checkedId && data.items?.some(i => i.id === checkedId && i.done)) {
                        completion.savedState = data;
                        root.completing = checkedId;
                        completion.restart();
                    } else if (root.active && session === root.session && data.items) root.state = data;
                    if (draft && kind === root.kind && input.text === draft) {
                        input.clear();
                        root.suggestions = [];
                        if (root.connected && root.active) input.forceActiveFocus();
                    }
                    root.errorText = data.existingId ? "Already on your watchlist." : "";
                } catch (e) {
                    root.errorText = e.message;
                    root.pendingRead = true;
                }
            }
            if (root.pendingRead) changed.restart();
        }
    }
    Process {
        id: search
        stdout: StdioCollector {
            onStreamFinished: {
                if (!root.active || !root.connected || root.kind !== "movie" || input.text.trim() !== root.searchedText ||
                    root.searchedAccount !== root.state._account) return;
                try {
                    const data = JSON.parse(text);
                    root.suggestions = data._account === root.searchedAccount ? (data.results || []).slice(0, 4) : [];
                    root.errorText = data.error || "";
                } catch (e) {
                    root.suggestions = [];
                    root.errorText = "Movie search unavailable. You can add the title manually.";
                }
            }
        }
        onExited: {
            if (input.text.trim() !== root.searchedText || root.state._account !== root.searchedAccount)
                searchDelay.restart();
        }
    }
    Process { id: playback; command:["python3",Quickshell.env("HOME")+"/.local/lib/tick-and-done/spotify.py","toggle"] }

    ColumnLayout {
        anchors.fill: parent; anchors.margins: root.height < 610 ? 6 : 14; spacing: root.height < 610 ? 4 : 12
        HyprTrackSummary { Layout.fillWidth: true; Layout.maximumHeight: implicitHeight; active: root.active && root.visible }
        Rectangle {
            Layout.fillWidth: true; Layout.fillHeight: true; radius: 18
            color: Appearance.colors.colLayer1
            border.width: 1; border.color: Appearance.colors.colLayer0Border
            ColumnLayout {
                anchors.centerIn: parent
                width: parent.width - 44
                visible: !root.connected
                spacing: 10
                StyledText { Layout.alignment: Qt.AlignHCenter; text: "Task-tick"; font.weight: Font.DemiBold }
                StyledText {
                    Layout.fillWidth: true
                    text: "Open Task-tick and sign in to connect your lists."
                    wrapMode: Text.Wrap
                    horizontalAlignment: Text.AlignHCenter
                    color: Appearance.colors.colSubtext
                }
                RippleButton {
                    Layout.alignment: Qt.AlignHCenter
                    implicitWidth: 148; implicitHeight: 36
                    Accessible.name: "Open Task-tick"
                    onClicked: Quickshell.execDetached([root.executable])
                    contentItem: StyledText { text: "Open Task-tick"; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter; color: Appearance.colors.colPrimary }
                }
            }
            ColumnLayout {
                visible: root.connected
                anchors.fill:parent;anchors.margins:root.height < 610 ? 8 : 14;spacing:root.height < 610 ? 4 : 10
                RowLayout {
                    Layout.fillWidth:true
                    StyledText {text:"Task-tick";font.pixelSize:15;font.weight:Font.DemiBold;Layout.fillWidth:true}
                    StyledText {text:Math.max(0, root.unfinished.length - (root.completing ? 1 : 0))+" left";font.pixelSize:12;color:Appearance.colors.colSubtext}
                }
                Rectangle {
                    Layout.fillWidth:true;implicitHeight:38;radius:10;color:Appearance.colors.colLayer0
                    RowLayout {anchors.fill:parent;anchors.margins:3;spacing:3
                        Repeater {model:[{kind:"todo",title:"Todos"},{kind:"movie",title:"Movies"}]
                            delegate: Button {
                                required property var modelData
                                Layout.fillWidth:true;Layout.fillHeight:true
                                onClicked:{root.kind=modelData.kind; input.forceActiveFocus()}
                                Accessible.name:modelData.title
                                contentItem:StyledText{text:modelData.title;horizontalAlignment:Text.AlignHCenter;font.pixelSize:12;font.weight:root.kind===modelData.kind?Font.DemiBold:Font.Normal;color:root.kind===modelData.kind?Appearance.colors.colOnLayer1:Appearance.colors.colSubtext}
                                background:Rectangle{radius:8;color:root.kind===parent.modelData.kind?Appearance.colors.colLayer2:"transparent";border.width:root.kind===parent.modelData.kind?1:0;border.color:Appearance.colors.colLayer0Border}
                            }
                        }
                    }
                }
                Rectangle {
                    Layout.fillWidth:true;implicitHeight:42;radius:10;color:Appearance.colors.colLayer0
                    border.width:input.activeFocus?1:0;border.color:Appearance.colors.colPrimary
                    RowLayout {anchors.fill:parent;anchors.leftMargin:12;anchors.rightMargin:5;spacing:4
                        TextField {
                            id:input;Layout.fillWidth:true;Layout.fillHeight:true;maximumLength:500;font.pixelSize:14;color:Appearance.colors.colOnLayer1
                            placeholderText:root.kind==="todo"?"Add a thought…":"Find a film or TV title…";placeholderTextColor:Appearance.colors.colSubtext
                            background:Item{}
                            padding:0
                            Keys.onSpacePressed: event => {if(text.trim().length===0){event.accepted=true;if(!playback.running)playback.running=true;}else event.accepted=false;}
                            onAccepted:root.addManual()
                            onTextChanged:{root.suggestions=[];root.errorText="";searchDelay.restart();}
                        }
                        Button {implicitWidth:32;implicitHeight:32;enabled:input.text.trim().length>0&&!write.running&&!completion.running;onClicked:root.addManual();Accessible.name:"Add item"
                            contentItem:StyledText{text:"+";font.pixelSize:22;horizontalAlignment:Text.AlignHCenter;color:Appearance.colors.colPrimary}
                            background:Rectangle{radius:8;color:parent.down?Appearance.colors.colLayer2:"transparent"}
                        }
                    }
                }
                StyledText {
                    Layout.fillWidth: true
                    visible: root.errorText !== ""
                    text: root.errorText
                    textFormat: Text.PlainText
                    wrapMode: Text.Wrap
                    color: Appearance.m3colors.m3error
                    font.pixelSize: 12
                }
                ColumnLayout {
                    Layout.fillWidth:true;spacing:0;visible:root.suggestions.length>0
                    Repeater {model:root.suggestions.slice(0, Math.max(1, Math.min(4, Math.floor((root.height-470)/40))))
                        delegate:Button {
                            required property var modelData;Layout.fillWidth:true;implicitHeight:40
                            onClicked:{root.mutate({action:"add",kind:"movie",title:modelData.title||modelData.name,tmdbId:modelData.id,mediaType:modelData.media_type,poster:modelData.poster_path});}
                            contentItem:StyledText{text:(modelData.title||modelData.name)+" · "+(modelData.media_type==="tv"?"TV":"Film");font.pixelSize:12;elide:Text.ElideRight}
                            background:Rectangle{radius:7;color:parent.hovered?Appearance.colors.colLayer2:"transparent"}
                        }
                    }
                }
                ListView {
                    id:rows;Layout.minimumHeight:30;Layout.fillWidth:true;Layout.fillHeight:true;clip:true;model:root.items;spacing:0
                    ScrollBar.vertical:StyledScrollBar{}
                    delegate:Item {
                        id:row;required property var modelData;required property int index
                        readonly property bool firstDone: modelData.done && (index===0||!root.items[index-1].done)
                        readonly property bool checking: root.completing === modelData.id
                        width: ListView.view.width
                        height: checking ? 0 : firstDone ? 66 : 38
                        clip: true
                        Behavior on height {
                            enabled: row.checking
                            SequentialAnimation { PauseAnimation { duration: 80 } NumberAnimation { duration: 95; easing.type: Easing.OutCubic } }
                        }
                        StyledText {visible:row.firstDone;text:root.kind==="todo"?"Completed":"Watched";font.pixelSize:12;color:Appearance.colors.colSubtext;anchors.top:parent.top;anchors.topMargin:10}
                        RowLayout {
                            anchors.left:parent.left;anchors.right:parent.right;anchors.bottom:parent.bottom;height:38;spacing:8
                            Button {
                                implicitWidth:28;implicitHeight:34;enabled:!write.running && !completion.running
                                Accessible.name:(row.modelData.done?"Mark unfinished ":"Complete ")+row.modelData.title
                                onClicked:root.mutate({action:"toggle",kind:root.kind,id:row.modelData.id})
                                background:Item{}
                                contentItem:Item {Rectangle {anchors.centerIn:parent;width:15;height:15;radius:4;border.width:1;border.color:row.modelData.done?Appearance.colors.colSubtext:Appearance.colors.colOutline;color:row.modelData.done?Appearance.colors.colLayer2:"transparent";StyledText{anchors.centerIn:parent;text:row.modelData.done || row.checking ? "✓" : ""
                                    scale: row.checking ? 1.3 : 1
                                    Behavior on scale { NumberAnimation { duration: 70 } }
                                    font.pixelSize:12;color:row.checking ? Appearance.colors.colPrimary : Appearance.colors.colSubtext}}}
                            }
                            StyledText {Layout.fillWidth:true;text:row.modelData.title;textFormat:Text.PlainText;elide:Text.ElideRight;font.pixelSize:13;font.strikeout:row.modelData.done || row.checking;color:row.modelData.done?Appearance.colors.colSubtext:Appearance.colors.colOnLayer1}
                        }
                    }
                    StyledText {anchors.centerIn:parent;visible:root.items.length===0 && !root.errorText;text:root.kind==="todo"?"No tasks yet":"Your watchlist is empty";font.pixelSize:12;color:Appearance.colors.colSubtext}
                }
                StyledText {visible:root.finished.length>root.completedSlots;text:(root.finished.length-Math.min(root.finished.length,root.completedSlots))+" more completed in the app";font.pixelSize:12;color:Appearance.colors.colSubtext}
                StyledText {visible:!root.errorText && (root.height >= 560 || !!root.state.outbox?.length); text:(root.state.outbox||[]).length?`${root.state.outbox.length} waiting to sync`:"Saved on this device";color:Appearance.colors.colSubtext;font.pixelSize:12}
            }
        }
    }
}
