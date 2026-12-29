function scaleWindow(hyprlandClient, maxWindowWidth, maxWindowHeight) {
    const [width, height] = hyprlandClient?.size ?? [];
    if (!(width > 0 && height > 0)) return Qt.size(maxWindowWidth, maxWindowHeight);
    const [xScale, yScale] = [maxWindowWidth / width, maxWindowHeight / height];
    const scale = Math.min(xScale, yScale);
    return Qt.size(width * scale, height * scale)
}

// ScriptModel keys each row by identity. Keep live previews and drag state
// across title/focus updates, retaining only the current view's rows.
function createRowBuilder() {
    let previous = [];
    return (windows, clientFor, maxRowWidth, maxWindowWidth, maxWindowHeight) => {
        const rows = [];
        let rowWidth = 0;
        let row;
        for (const top of windows) {
            const width = scaleWindow(clientFor(top), maxWindowWidth, maxWindowHeight).width;
            if (!row || rowWidth + width > maxRowWidth) {
                row = [];
                rows.push(row);
                rowWidth = 0;
            }
            row.push(top);
            rowWidth += width;
        }
        let unchanged = rows.length === previous.length;
        for (let i = 0; i < rows.length; ++i) {
            const old = previous[i];
            if (old && old.length === rows[i].length && rows[i].every((top, j) => top === old[j]))
                rows[i] = old;
            else unchanged = false;
        }
        if (!unchanged) previous = rows;
        return previous;
    };
}
