pragma Singleton
pragma ComponentBehavior: Bound
import qs
import qs.modules.common
import QtQuick
import Quickshell
import Quickshell.Io

/**
 * A nice wrapper for date and time strings.
 */
Singleton {
    id: root
    property var clock: SystemClock {
        id: clock
        precision: {
            const time = Config.options.time;
            const locked = GlobalStates.screenLocked;
            if (!time.secondPrecision && !locked) return SystemClock.Minutes;

            // The analog face uses seconds directly. Digital clocks only need
            // them when a format contains seconds or milliseconds.
            const widget = Config.options.background.widgets.clock;
            const face = locked ? widget.styleLocked : widget.style;
            const formats = [time.format, time.shortDateFormat, time.dateWithYearFormat, time.dateFormat];
            return face === "cookie" || formats.some(format => /[sz]/.test(format))
                ? SystemClock.Seconds : SystemClock.Minutes;
        }
    }
    // Local calendar dates stay stable between midnights. Round minutes
    // on the epoch timeline so repeated hours at DST fallback stay distinct.
    readonly property date today: {
        const d = clock.date ?? new Date();
        return new Date(d.getFullYear(), d.getMonth(), d.getDate());
    }
    readonly property date currentMinute: new Date(Math.floor((clock.date ?? new Date()).getTime() / 60000) * 60000)
    function formatted(format) {
        const value = /^[dMy .,/-]+$/.test(format) ? today
            : /[szt]/.test(format) ? clock.date ?? new Date() : currentMinute;
        return Qt.locale().toString(value, format);
    }
    property string time: formatted(Config.options?.time.format ?? "hh:mm")
    property string shortDate: formatted(Config.options?.time.shortDateFormat ?? "dd/MM")
    property string date: formatted(Config.options?.time.dateWithYearFormat ?? "dd/MM/yyyy")
    property string longDate: formatted(Config.options?.time.dateFormat ?? "dddd, dd/MM")
    property string collapsedCalendarFormat: formatted("dddd, MMMM dd")
    property string uptime: "0h, 0m"

    property int uptimePopups: 0
    readonly property bool showUptime: !GlobalStates.screenLocked && (GlobalStates.sidebarRightOpen || uptimePopups > 0)
    onShowUptimeChanged: if (showUptime && fileUptime) fileUptime.reload()

    Timer {
        id: uptimeTimer
        interval: 60000
        running: root.showUptime
        repeat: true
        onTriggered: fileUptime.reload()
    }

    FileView {
        id: fileUptime
        path: "/proc/uptime"
        onLoaded: {
            const textUptime = fileUptime.text();
            const uptimeSeconds = Number(textUptime.split(" ")[0] ?? 0);

            // Convert seconds to days, hours, and minutes
            const days = Math.floor(uptimeSeconds / 86400);
            const hours = Math.floor((uptimeSeconds % 86400) / 3600);
            const minutes = Math.floor((uptimeSeconds % 3600) / 60);

            // Build the formatted uptime string
            let formatted = "";
            if (days > 0)
                formatted += `${days}d`;
            if (hours > 0)
                formatted += `${formatted ? ", " : ""}${hours}h`;
            if (minutes > 0 || !formatted)
                formatted += `${formatted ? ", " : ""}${minutes}m`;
            uptime = formatted;
            uptimeTimer.interval = Math.max(1000, (60 - uptimeSeconds % 60) * 1000);
        }
    }
}
