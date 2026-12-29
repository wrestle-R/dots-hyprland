import qs.modules.common
import qs.modules.common.models
import qs.modules.common.functions
import QtQuick
import Qt.labs.folderlistmodel
import Quickshell
import Quickshell.Io
pragma Singleton
pragma ComponentBehavior: Bound

/**
 * Provides a list of wallpapers and an "apply" action that calls the existing
 * switchwall.sh script. Pretty much a limited file browsing service.
 */
Singleton {
    id: root

    property string thumbgenScriptPath: `${FileUtils.trimFileProtocol(Directories.scriptPath)}/thumbnails/thumbgen-venv.sh`
    property string generateThumbnailsMagickScriptPath: `${FileUtils.trimFileProtocol(Directories.scriptPath)}/thumbnails/generate-thumbnails-magick.sh`
    readonly property url directory: folderModel?.currentFolder ?? defaultFolder
    readonly property string effectiveDirectory: FileUtils.trimFileProtocol(directory)
    property url defaultFolder: Qt.resolvedUrl(`${Directories.pictures}/Wallpapers`)
    property var folderModel: null
    property string searchQuery: ""
    readonly property list<string> extensions: Images.validImageExtensions
    readonly property bool thumbnailGenerationRunning: thumbgenProc.running
    property real thumbnailGenerationProgress: 0

    signal changed()
    signal thumbnailGenerated(directory: string)
    signal thumbnailGeneratedFile(filePath: string)

    function load () {} // For forcing initialization
    
    function openFallbackPicker(darkMode = Appearance.m3colors.darkmode) {
        Quickshell.execDetached([Directories.wallpaperSwitchScriptPath, "--mode", darkMode ? "dark" : "light"]);
    }

    function apply(path, darkMode = Appearance.m3colors.darkmode) {
        if (!path || path.length === 0) return;
        Quickshell.execDetached([Directories.wallpaperSwitchScriptPath, "--mode", darkMode ? "dark" : "light", "--image", path]);
        root.changed()
    }

    // The IPC handler is available at startup. Defer the directory scan and
    // watcher until the picker or the random shortcut actually needs files.
    function browse() {
        if (!folderModel) folderModel = browser.createObject(root);
        return folderModel;
    }

    function selectIndex(index, darkMode = Appearance.m3colors.darkmode) {
        const model = folderModel;
        if (!model || index < 0 || index >= model.count) return false;
        const path = model.get(index, "filePath");
        // During a folder change Qt can briefly expose rows from the old
        // directory. Never apply one under the new breadcrumb.
        if (!path || (FileUtils.parentDirectory(path) || "/") !== effectiveDirectory) return false;
        if (model.isFolder(index)) setDirectory(path);
        else apply(path, darkMode);
        return true;
    }

    property var pendingRandom: null
    function randomFromCurrentFolder(darkMode = Appearance.m3colors.darkmode) {
        pendingRandom = darkMode;
        browse();
        pickWhenReady();
    }

    function pickWhenReady() {
        const model = folderModel;
        if (pendingRandom === null || model?.status !== FolderListModel.Ready) return;
        const dark = pendingRandom;
        pendingRandom = null;
        if (!model.count) return;
        let index = Math.floor(Math.random() * model.count);
        // A random wallpaper should never navigate into a subdirectory.
        if (model.isFolder(index)) {
            const files = [];
            for (let i = 0; i < model.count; ++i)
                if (!model.isFolder(i)) files.push(i);
            if (!files.length) return;
            index = files[Math.floor(Math.random() * files.length)];
        }
        selectIndex(index, dark);
    }

    Process {
        id: validateDirProc
        property string requested: ""
        property string checking: ""
        function setDirectoryIfValid(path) {
            if (!path) return
            requested = FileUtils.trimFileProtocol(path).replace(/\/+$/, "") || "/"
            if (!running) startCheck()
        }
        function startCheck() {
            if (running) return
            checking = requested
            exec(["sh", "-c", 'if [ -d "$1" ]; then exit 0; elif [ -f "$1" ]; then exit 1; else exit 2; fi', "validate", checking])
        }
        onExited: (code, status) => {
            if (checking !== requested) {
                Qt.callLater(startCheck)
                return
            }
            if (code === 0) root.browse().openFolder(Qt.resolvedUrl(checking))
            else if (code === 1) root.browse().openFolder(Qt.resolvedUrl(FileUtils.parentDirectory(checking) || "/"))
        }
    }
    function setDirectory(path) {
        validateDirProc.setDirectoryIfValid(path)
    }
    function navigateUp() {
        folderModel.navigateUp()
    }
    function navigateBack() {
        folderModel.navigateBack()
    }
    function navigateForward() {
        folderModel.navigateForward()
    }

    Component {
        id: browser
        FolderListModelWithHistory {
            initialFolder: root.defaultFolder
            caseSensitive: false
            nameFilters: {
                const pattern = root.searchQuery.split(" ").filter(Boolean).join("*");
                return root.extensions.map(ext => `*${pattern}*.${ext}`);
            }
            showDirs: true
            showDotAndDotDot: false
            showOnlyReadable: true
            sortField: FolderListModel.Time
            sortReversed: false
            onStatusChanged: if (root.pendingRandom !== null) Qt.callLater(root.pickWhenReady)
        }
    }

    // Thumbnail generation
    // Use the single-pass helper even on systems without GNOME Desktop.
    property bool useFallback: true
    function generateThumbnail(size: string) {
        if (!["normal", "large", "x-large", "xx-large"].includes(size)) throw new Error("Invalid thumbnail size");
        thumbgenProc.directory = root.directory
        thumbgenProc.running = false
        const path = FileUtils.trimFileProtocol(root.directory);
        thumbgenProc.command = useFallback
            ? [generateThumbnailsMagickScriptPath, "--size", size, "-d", path]
            : ["bash", "-c", '"$1" --size "$3" --machine_progress -d "$4" || { echo USING_FALLBACK; exec "$2" --size "$3" -d "$4"; }',
               "thumbnail", thumbgenScriptPath, generateThumbnailsMagickScriptPath, size, path]
        // console.log("[Wallpapers] Updating thumbnails with command ", thumbgenProc.command.join(" "))
        root.thumbnailGenerationProgress = 0
        thumbgenProc.running = true
    }
    Process {
        id: thumbgenProc
        property string directory
        stdout: SplitParser {
            onRead: data => {
                if (data === "USING_FALLBACK") root.useFallback = true;
                let match = data.match(/PROGRESS (\d+)\/(\d+)/)
                if (match && Number(match[2]) > 0) {
                    const completed = parseInt(match[1])
                    const total = parseInt(match[2])
                    root.thumbnailGenerationProgress = completed / total
                }
                match = data.match(/^(?:PROGRESS \d+\/\d+ )?FILE (.+)/)
                if (match) {
                    const filePath = match[1]
                    root.thumbnailGeneratedFile(filePath)
                }
            }
        }
        onExited: (exitCode, exitStatus) => {
            // print("[Wallpapers] Thumbnail generation completed with exit code", exitCode)
            root.thumbnailGenerated(thumbgenProc.directory)
        }
    }

    IpcHandler {
        target: "wallpapers"

        function apply(path: string): void {
            root.apply(path);
        }
    }
}
