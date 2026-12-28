.pragma library

// Exact app-name/desktop aliases only. Never use substring matching here.
function normalized(name) {
    return String(name || "").trim().toLowerCase().replace(/\s+/g, " ");
}

function aliasGroup(value) {
    switch (value) {
    case "t3 code": case "t3 code (beta)": case "t3code": case "com.t3tools.t3code":
        return "t3code";
    case "codex": case "multi codex": case "multi-codex-desktop":
        return "codex";
    case "visual studio code": case "vs code": case "code": case "com.microsoft.vscode":
        return "vscode";
    default:
        return "";
    }
}

function groupFor(name) {
    return aliasGroup(normalized(name));
}

function allows(name, enabled, hidden) {
    const value = normalized(name);
    const group = aliasGroup(value);
    if (!group || enabled.indexOf(group) < 0) return false;
    for (const hiddenName of hidden) {
        if (normalized(hiddenName) === value) return false;
    }
    return true;
}
