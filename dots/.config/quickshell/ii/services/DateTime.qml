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
    property string time: Qt.locale().toString(clock.date ?? new Date(), Config.options?.time.format ?? "hh:mm")
    property string shortDate: Qt.locale().toString(clock.date ?? new Date(), Config.options?.time.shortDateFormat ?? "dd/MM")
    property string date: Qt.locale().toString(clock.date ?? new Date(), Config.options?.time.dateWithYearFormat ?? "dd/MM/yyyy")
    property string longDate: Qt.locale().toString(clock.date ?? new Date(), Config.options?.time.dateFormat ?? "dddd, dd/MM")
    property string collapsedCalendarFormat: Qt.locale().toString(clock.date ?? new Date(), "dddd, MMMM dd")
    property string uptime: "0h, 0m"

    Timer {
        interval: 60000
        triggeredOnStart: true
        running: true
        repeat: true
        onTriggered: {
            fileUptime.reload();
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
            interval = Math.max(1000, (60 - uptimeSeconds % 60) * 1000);
        }
    }

    FileView {
        id: fileUptime

        path: "/proc/uptime"
    }
}
