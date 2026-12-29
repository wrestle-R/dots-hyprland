pragma Singleton
pragma ComponentBehavior: Bound

import QtQuick
import Quickshell
import Quickshell.Io
import qs.modules.common

Singleton {
    id: root

    readonly property string translationKeepSuffix: "/*keep*/"
    readonly property string translationsDir: Quickshell.shellPath("translations")
    readonly property string generatedTranslationsDir: Directories.shellConfig + "/translations"
    readonly property string languageCode: {
        const configured = Config?.options.language.ui ?? "auto";
        return configured === "auto" || !configured || configured.includes("/") ? Qt.locale().name : configured;
    }

    // The desktop only needs its current locale. Enumerate choices when a
    // language picker opens, and share one result between picker instances.
    property var allAvailableLanguages: ["en_US"]
    function discoverLanguages() {
        if (!scan.requested) {
            scan.requested = true;
            scan.running = true;
        }
    }

    Process {
        id: scan
        property bool requested: false
        command: ["find", root.translationsDir, root.generatedTranslationsDir,
                  "-maxdepth", "1", "!", "-type", "d", "-name", "*.json", "-printf", "%f\\0"]
        // The optional user directory may not exist. Keep the bundled results.
        stderr: StdioCollector {}
        stdout: StdioCollector {
            onStreamFinished: {
                const files = text.split("\0").filter(Boolean);
                root.allAvailableLanguages = Array.from(new Set(files.map(f => f.slice(0, -5)))).sort();
            }
        }
    }

    component TranslationReader: FileView {
        id: reader
        property var messages: null
        onLoadFailed: messages = null
        onLoaded: {
            try {
                const parsed = JSON.parse(reader.text());
                messages = parsed && typeof parsed === "object" ? parsed : {};
            } catch (error) {
                console.warn("[Translation] Invalid catalog", reader.path, error);
                messages = {};
            }
        }
    }

    TranslationReader {
        id: primary
        // Read the selected built-in language without waiting for discovery.
        path: root.translationsDir + "/" + root.languageCode + ".json"
        printErrors: false // A user-provided locale may have no bundled file.
    }
    TranslationReader {
        id: extra
        path: root.generatedTranslationsDir + "/" + root.languageCode + ".json"
        printErrors: false
    }

    // Resolve precedence and suffixes once per catalog, not for each label.
    readonly property var lookup: {
        const table = Object.create(null);
        for (const source of [extra.messages, primary.messages]) {
            if (!source) continue;
            for (const key of Object.keys(source)) {
                const value = source[key];
                if (typeof value !== "string" || !value) continue;
                table[key] = value.endsWith(translationKeepSuffix)
                    ? value.slice(0, -translationKeepSuffix.length).trim() : value;
            }
        }
        return table;
    }

    function tr(text) {
        if (!text) return "";
        const key = text.toString();
        return lookup[key] ?? key;
    }
}
