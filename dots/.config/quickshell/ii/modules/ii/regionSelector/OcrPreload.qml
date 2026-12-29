pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import Quickshell.Io

// One pipe for one selection. Do not keep an OCR service or screenshots around.
Scope {
    id: root
    required property string launcher
    property bool armed: false

    function prepare() {
        if (worker.running) return;
        armed = true;
        worker.stdinEnabled = true;
        worker.running = true;
        expiry.restart();
    }

    function cancel() {
        armed = false;
        expiry.stop();
        worker.stdinEnabled = false;
    }

    function submit(argv) {
        // Fall through to the existing detached launcher on a slow selection,
        // shell reload, changed command, or a switch to another snip mode.
        if (!armed || !worker.running || !worker.startedOk || argv.length !== 9 ||
                argv[0] !== launcher || argv[1] !== "--image" ||
                argv[3] !== "--crop" || argv[8] !== "--delete-input") return false;
        worker.write(JSON.stringify([argv[2], ...argv.slice(4, 8).map(Number)]) + "\n");
        cancel();
        return true;
    }

    Timer { id: expiry; interval: 8000; onTriggered: root.cancel() }
    Process {
        id: worker
        property bool startedOk: false
        command: [root.launcher, "--wait-for-image", "--delete-input"]
        onStarted: startedOk = true
        onExited: {
            startedOk = false;
            root.cancel();
        }
    }
}
