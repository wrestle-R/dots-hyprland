//@ pragma UseQApplication
import QtQuick
import Quickshell
import Quickshell.Io
import qs
import qs.services
import qs.modules.waffle.startMenu
import qs.modules.waffle.startMenu.searchPage
import qs.modules.common
import qs.modules.ii.overview
import qs.modules.ii.sidebarLeft

ShellRoot {
    id: root
    property var metric
    property var dayLabel
    property int chartChanges: 0
    Connections {
        target: summary
        function onChartMinutesChanged() { root.chartChanges++; }
    }
    property int catalogChanges: 0
    property var preparedFixture
    property var preparedIcon
    property var addedEntry
    property var orderBeforeRename
    Connections {
        target: AppSearch
        function onListChanged() { root.catalogChanges++; }
    }
    Process {
        id: changeCatalog
        property string apps: Quickshell.env("XDG_DATA_HOME") + "/applications/"
        property string source: "new.pending"
        // A same-inode write must refresh even without a metadata notification.
        command: {
            const target = apps + "new.desktop";
            if (source === "new.desktop") return ["mv", target, apps + "new.pending"];
            if (source === "new.pending") return ["mv", apps + source, target];
            if (Quickshell.env("TEST_WRITE") === "metadata")
                return ["cp", "--preserve=mode", apps + source, target];
            return ["dd", "if=" + apps + source, "of=" + target, "conv=notrunc", "status=none"];
        }
        onExited: (code, status) => root.check(code === 0 && status === 0, "Failed to apply " + source)
    }
    function find(item, name) {
        if (item.objectName === name) return item;
        for (const child of item.children) {
            const found = find(child, name);
            if (found) return found;
        }
        return null;
    }
    function checkAppIndex() {
        const ids = ["10", "2", "__proto__", "constructor", "Code", "code", "code.desktop"];
        // Exercise both sides of the size cutoff, including a duplicate ID.
        for (const size of [256, 257]) {
            const entries = Array.from({ length: size - 1 }, (_, i) => ({ id: ids[i] ?? "app-" + i }));
            const index = AppSearch.indexApplications([...entries, { id: "Code" }]);
            const ordered = Array.from(index.values());
            check(index.size === entries.length && ordered.length === entries.length, "Duplicate desktop ID");
            check(entries.every((app, i) => ordered[i] === app && index.get(app.id) === app), "ID order or first match");
            for (const missing of ["toString", "CODE", "code-url-handler", 2, null, undefined])
                check(!index.has(missing) && index.get(missing) === undefined, "Unexpected app for " + missing);
            const replacement = { id: "Code" };
            entries[4] = replacement;
            const updated = AppSearch.indexApplications(entries);
            check(updated.get("Code") === replacement, "Stale desktop ID");
        }
    }
    function checkPreparedRows() {
        for (const field of ["name", "icon"]) {
            const prepare = AppSearch.prepareField(field);
            const a = { id: "a", name: "A", icon: "shared" };
            const b = { id: "b", name: "B", icon: "shared" };
            const c = { id: "c", name: "C", icon: "other" };
            const original = prepare([a, b, c]);
            const removed = prepare([a, c]);
            check(removed[0] === original[0] && removed[1] === original[2], "Lost unchanged rows");
            const added = prepare([a, b, c]);
            check(added[1] !== original[1] && added[2] === original[2], "Bad insertion");
            b[field] = "İstanbul ";
            const changed = prepare([c, b, a]);
            check(changed[0] === original[2] && changed[1].name.target === "İstanbul  ", "Stale field on reorder");
            const replacement = { id: "b", name: b.name, icon: b.icon };
            check(prepare([c, replacement, a])[1].entry === replacement, "Reused a replaced entry");
        }
    }
    function checkBackspace() {
        const prefix = "Fixture";
        const query = prefix + " 02 application";
        const broad = AppSearch.fuzzyQuery(prefix);
        check(broad.length >= 80, "Expected a broad result list");
        const order = broad.map(app => app.id).join("|");
        for (let i = prefix.length + 1; i <= query.length; ++i)
            AppSearch.fuzzyQuery(query.slice(0, i));
        for (let i = query.length - 1; i > prefix.length; --i)
            AppSearch.fuzzyQuery(query.slice(0, i));
        const back = AppSearch.fuzzyQuery(prefix);
        check(back === broad, "Backspace recomputed the broad results");
        check(back.map(app => app.id).join("|") === order, "Backspace reordered apps");
        if (!AppSearch.sloppySearch) {
            check(AppSearch.fuzzyQuery(prefix + " ") === broad, "Repeated fuzzy lookup on space");
            check(AppSearch.fuzzyQuery(" ") !== AppSearch.fuzzyQuery(""), "Blank query replaced by empty query");
        }
    }
    function check(ok, message) { if (!ok) throw Error(message); }
    Item {
        width: 900; height: 800
        SearchWidget { id: search }
        HyprTrackSummary { id: summary; width: 380; active: false }
    }
    StartMenuContext { id: menu }
    Loader {
        id: waffle
        active: false
        sourceComponent: SearchResults { width: 900; height: 600; context: menu }
    }
    Component.onCompleted: {
        GlobalStates.overviewOpen = true;
        Config.blockWrites = true;
    }
    Timer {
        id: scenario
        interval: 1050; running: true; repeat: true
        property int step: 0
        onTriggered: {
            const view = search.testList;
            // Desktop file notifications can arrive after the next timer tick.
            // Wait for the source entry, then check the derived views as before.
            if (step >= 4 && step < 8) {
                const entry = DesktopEntries.applications.values.find(app => app.id === "new");
                if ((step === 4 && !entry) ||
                    (step === 5 && entry?.icon !== "fixture-sky") ||
                    (step === 6 && entry?.name !== "Éditeur-İstanbul") ||
                    (step === 7 && entry))
                    return;
            }
            switch (++step) {
            case 1:
                root.check(Config.options.panelFamily === Quickshell.env("TEST_PANEL"), "Panel selection");
                root.check(root.catalogChanges < 80, "Catalog rebuilt for every desktop entry");
                root.check(search.testDrawer.catalog.length === 0, "Sorted before first open");
                search.testDrawer.expanded = true;
                const ordered = search.testDrawer.catalog;
                root.check(ordered.length >= 80 && ordered.every((a,i) => !i || ordered[i-1].name.localeCompare(a.name) <= 0), "Order");
                search.testDrawer.expanded = false;
                search.testDrawer.expanded = true;
                root.check(search.testDrawer.catalog === ordered, "Catalog rebuilt");
                search.testDrawer.expanded = false;
                root.checkAppIndex();
                root.checkPreparedRows();
                root.checkBackspace();
                search.setSearchingText("Fixture"); restart();
                break;
            case 2:
                const rows = LauncherSearch.results;
                root.check(rows.length >= 80 && view.count === rows.length, "Truncated results " + rows.length + " " + view.count + " " + LauncherSearch.query);
                if (Config.options.panelFamily === "ii")
                    root.check(LauncherSearch.appRows.size < 80, "Built every app row");
                else
                    root.check(rows.every(row => typeof LauncherSearch.resultType(row) === "string") && LauncherSearch.appRows.size < 80, "Waffle categories");
                if (Config.options.panelFamily === "waffle") {
                    waffle.active = true;
                    const list = waffle.item.testList;
                    root.check(list.model.filter(r => r.type === Translation.tr("App")).length === 4, "App section limit");
                    gc();
                    menu.setCurrentIndex(999);
                }
                const last = rows.findIndex(row => row.id === "fixture-79");
                root.check(last >= 0, "Missing app");
                view.currentIndex = last;
                view.positionViewAtIndex(last, ListView.Contain);
                break;
            case 3:
                if (waffle.active) {
                    root.check(menu.currentIndex === waffle.item.testList.count - 1, "Waffle navigation exceeded visible rows");
                    const choices = waffle.item.testList;
                    root.check(choices.model.every(r => r && typeof r.execute === "function"), "Waffle lost a result");
                    root.check(choices.currentItem?.entry === choices.model[menu.currentIndex], "Waffle selected the wrong result");
                    waffle.active = false;
                }
                const row = view.currentItem.entry;
                root.check(row.id === "fixture-79" && row.actions[0].name === "New" &&
                           typeof row.actions[0].execute === "function", "Scroll and actions " + row.id);
                search.setSearchingText("Fixture 02");
                summary.usage = {todayMinutes: 3, averageMinutes: 3, days: Array(7).fill({label:"Mon", minutes: 3})};
                root.metric = root.find(summary, "hyprtrackToday");
                root.check(root.metric.text === "3m", "Initial usage");
                root.dayLabel = root.find(summary, "day0");
                root.check(root.dayLabel.text === "Mon", "Initial day");
                root.chartChanges = 0;
                for (let i = 1; i <= 75; i++) {
                    summary.usage = {todayMinutes: 3, averageMinutes: 3, todayInternetBytes: i * 1000,
                                     days: Array(7).fill({label:"Mon", minutes:3})};
                }
                root.check(root.chartChanges === 0 && root.find(summary, "hyprtrackInternet").text === "75.0 KB", "Network refresh");
                summary.usage = {todayMinutes: 65, averageMinutes: 65, days: Array(7).fill({label:"Tue", minutes:65})};
                root.check(root.chartChanges === 1, "Chart did not update");
                break;
            case 4:
                root.check(view.currentItem.entry.id === "fixture-2", "Stale selection " + view.currentItem.entry.id);
                root.check(root.metric === root.find(summary, "hyprtrackToday") && root.metric.text === "1h 05m", "Usage row replaced");
                root.check(root.dayLabel === root.find(summary, "day0") && root.dayLabel.text === "Tue", "Day rollover");
                summary.usage = null;
                root.check(root.metric.text === "—", "Unavailable usage");
                root.preparedFixture = AppSearch.preppedNames.find(row => row.entry.id === "fixture-2");
                root.preparedIcon = AppSearch.preppedIcons.find(row => row.entry.id === "fixture-2");
                search.setSearchingText("Hotadded");
                changeCatalog.running = true;
                break;
            case 5:
                root.check(view.currentItem?.entry?.id === "new" &&
                           search.testDrawer.catalog.some(app => app.id === "new"), "Added application missing");
                root.addedEntry = AppSearch.byId.get("new");
                root.check(root.addedEntry === view.currentItem.entry.desktop, "Added ID missing");
                const kept = AppSearch.preppedNames.find(row => row.entry.id === "fixture-2");
                if (kept.entry === root.preparedFixture.entry)
                    root.check(kept.name === root.preparedFixture.name, "Unchanged name prepared again");
                const icon = AppSearch.preppedIcons.find(row => row.entry.id === "fixture-2");
                if (icon.entry === root.preparedIcon.entry)
                    root.check(icon.name === root.preparedIcon.name, "Unchanged icon prepared again");
                root.check(AppSearch.guessIcon("Hotadded") === "fixture-red", "Missing app icon");
                AppSearch.fixtureIcon = "fixture-sky";
                root.check(AppSearch.guessIcon("Hotadded").endsWith("unknown-app.svg"), "Stale theme icon");
                changeCatalog.source = "new.icon";
                changeCatalog.running = true;
                break;
            case 6:
                root.check(AppSearch.guessIcon("Hotadded") === "fixture-sky", "In-place icon change missed");
                root.check(AppSearch.preppedIcons.find(row => row.entry.id === "new").name.target === "fixture-sky ",
                           "Stale icon search text");
                root.check(AppSearch.byId.get("new") === root.addedEntry, "Icon change replaced entry");
                root.orderBeforeRename = search.testDrawer.catalog;
                changeCatalog.source = "new.renamed";
                changeCatalog.running = true;
                break;
            case 7:
                const renamed = search.testDrawer.catalog;
                root.check(renamed !== root.orderBeforeRename && renamed.includes(root.addedEntry), "Rename missed");
                root.check(renamed.every((app, i) => !i || renamed[i - 1].name.localeCompare(app.name) <= 0),
                           "Drawer order after in-place rename");
                root.check(!LauncherSearch.results.some(app => app.id === "new"), "Old app name still matches");
                root.check(AppSearch.byId.get("new")?.name === "Éditeur-İstanbul", "Stale ID after rename");
                root.check(AppSearch.fuzzyQuery("Éditeur").some(app => app.id === "new"), "Renamed app missing");
                root.check(AppSearch.guessIcon("Hotadded").endsWith("unknown-app.svg"), "Stale renamed icon");
                root.check(AppSearch.guessIcon("Éditeur") === "fixture-sky", "Missing renamed icon");
                search.setSearchingText("Éditeur");
                changeCatalog.source = "new.desktop";
                changeCatalog.running = true;
                break;
            case 8:
                root.check(AppSearch.guessIcon("Éditeur").endsWith("unknown-app.svg"), "Stale removed icon");
                root.check(!AppSearch.byId.has("new"), "Removed ID retained");
                root.check(!LauncherSearch.results.some(app => app.id === "new") &&
                           !search.testDrawer.catalog.some(app => app.id === "new"), "Removed application retained");
                const hits = [];
                const prefix = Config.options.search.prefix.action;
                LauncherSearch.allActions = [{action:"fixture", execute:arg => hits.push("old:" + arg)}];
                search.setSearchingText(prefix + "fixture one");
                const old = LauncherSearch.results.find(r => r.type === Translation.tr("Action"));
                for (let i = 0; i < 150; ++i) {
                    search.setSearchingText(prefix + "fixture " + i);
                    root.check(LauncherSearch.results.includes(old), "Recreated action");
                }
                old.execute();
                LauncherSearch.allActions = [{action:"fixture", execute:arg => hits.push("new:" + arg)}];
                old.execute();
                LauncherSearch.results.find(r => r.type === Translation.tr("Action")).execute();
                root.check(hits.join("|") === "old:149|new:149", "Stale callback " + hits);
                console.log("LAUNCHER_OK");
                Qt.quit();
            }
        }
    }
    Timer { interval: 20000; running: true; onTriggered: {
        console.error("Launcher timed out after step", scenario.step);
        Qt.quit();
    } }
}
