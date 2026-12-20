pragma Singleton
pragma ComponentBehavior: Bound

import QtQuick
import Quickshell
import Quickshell.Hyprland

import qs.modules.common
import qs.modules.common.functions

/**
 * Configs Hyprland
 */
Singleton {
    id: root
    
    signal reloaded()

    readonly property string configuratorScriptPath: Quickshell.shellPath("scripts/hyprland/hyprconfigurator.py")
    readonly property string shellOverridesPath: FileUtils.trimFileProtocol(`${Directories.config}/hypr/hyprland/shellOverrides/main.lua`)

    function set(key: string, value: var) {
        setMany({[key]: value});
    }

    function setMany(entries: var) {
        const args = [root.configuratorScriptPath, "--file", root.shellOverridesPath];
        for (let key in entries) args.push("--set", key, String(entries[key]));
        Quickshell.execDetached(args);
    }

    function reset(key: string) {
        resetMany([key]);
    }

    function resetMany(keys: list<string>) {
        const args = [root.configuratorScriptPath, "--file", root.shellOverridesPath];
        for (const key of keys) args.push("--reset", key);
        Quickshell.execDetached(args);
    }

    Connections {
        target: Hyprland

        function onRawEvent(event) {
            if (event.name == "configreloaded") {
                root.reloaded()
            }
        }
    }
}
