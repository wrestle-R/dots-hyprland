import QtQuick
import Qt.labs.folderlistmodel

FolderListModel {
    // FolderListModel may coalesce folderChanged with a pending filter reset.
    // Drive the folder and breadcrumbs from navigation, not worker callbacks.
    required property url initialFolder
    property list<url> folderHistory: [initialFolder]
    property int currentFolderHistoryIndex: 0
    property url currentFolder: initialFolder
    folder: currentFolder

    function openFolder(path: url) {
        if (!path || currentFolder.toString() === path.toString()) return;
        folderHistory = folderHistory.slice(0, currentFolderHistoryIndex + 1).concat([path]);
        currentFolderHistoryIndex = folderHistory.length - 1;
        currentFolder = path;
    }

    function navigateUp() {
        openFolder(parentFolder);
    }

    function navigateBack() {
        if (currentFolderHistoryIndex > 0)
            currentFolder = folderHistory[--currentFolderHistoryIndex];
    }

    function navigateForward() {
        if (currentFolderHistoryIndex + 1 < folderHistory.length)
            currentFolder = folderHistory[++currentFolderHistoryIndex];
    }
}
