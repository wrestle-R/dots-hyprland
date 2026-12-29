pragma Singleton
pragma ComponentBehavior: Bound

import qs.services
import qs.modules.common

import Quickshell
import Quickshell.Io
import QtQuick

/**
 * Simple Pomodoro time manager.
 */
Singleton {
    id: root

    property int focusTime: Config.options.time.pomodoro.focus
    property int breakTime: Config.options.time.pomodoro.breakTime
    property int longBreakTime: Config.options.time.pomodoro.longBreak
    property int cyclesBeforeLongBreak: Config.options.time.pomodoro.cyclesBeforeLongBreak

    property bool pomodoroRunning: Persistent.states.timer.pomodoro.running
    property bool pomodoroBreak: Persistent.states.timer.pomodoro.isBreak
    property bool pomodoroLongBreak: Persistent.states.timer.pomodoro.isBreak && (pomodoroCycle + 1 == cyclesBeforeLongBreak);
    property int pomodoroLapDuration: pomodoroLongBreak ? longBreakTime : pomodoroBreak ? breakTime : focusTime // This is a binding that's to be kept
    property int pomodoroSecondsLeft: pomodoroLapDuration // Reasonable init value, to be changed
    property int pomodoroCycle: Persistent.states.timer.pomodoro.cycle

    property bool stopwatchRunning: Persistent.states.timer.stopwatch.running
    property int stopwatchViews: 0
    property double stopwatchTime: 0
    property double stopwatchStart: Persistent.states.timer.stopwatch.start
    property var stopwatchLaps: Persistent.states.timer.stopwatch.laps

    // General
    Component.onCompleted: {
        Qt.callLater(root.schedulePomodoro)
        if (!stopwatchRunning)
            stopwatchReset();
    }

    function getCurrentTimeInSeconds() {  // Pomodoro uses Seconds
        return Math.floor(Date.now() / 1000);
    }

    function getCurrentTimeIn10ms() {  // Stopwatch uses 10ms
        return Math.floor(Date.now() / 10);
    }

    // Pomodoro
    function refreshPomodoro() {
        // Work <-> break ?
        if (getCurrentTimeInSeconds() >= Persistent.states.timer.pomodoro.start + pomodoroLapDuration) {
            // Reset counts
            Persistent.states.timer.pomodoro.isBreak = !Persistent.states.timer.pomodoro.isBreak;
            Persistent.states.timer.pomodoro.start = getCurrentTimeInSeconds();

            // Send notification
            let notificationMessage;
            if (Persistent.states.timer.pomodoro.isBreak && (pomodoroCycle + 1 == cyclesBeforeLongBreak)) {
                notificationMessage = Translation.tr(`🌿 Long break: %1 minutes`).arg(Math.floor(longBreakTime / 60));
            } else if (Persistent.states.timer.pomodoro.isBreak) {
                notificationMessage = Translation.tr(`☕ Break: %1 minutes`).arg(Math.floor(breakTime / 60));
            } else {
                notificationMessage = Translation.tr(`🔴 Focus: %1 minutes`).arg(Math.floor(focusTime / 60));
            }

            Quickshell.execDetached(["notify-send", "Pomodoro", notificationMessage, "-a", "Shell"]);
            if (Config.options.sounds.pomodoro) {
                Audio.playSystemSound("alarm-clock-elapsed")
            }

            if (!pomodoroBreak) {
                Persistent.states.timer.pomodoro.cycle = (Persistent.states.timer.pomodoro.cycle + 1) % root.cyclesBeforeLongBreak;
            }
        }

        pomodoroSecondsLeft = pomodoroLapDuration - (getCurrentTimeInSeconds() - Persistent.states.timer.pomodoro.start);
    }

    property int pomodoroViews: 0
    function schedulePomodoro() {
        pomodoroTimer.stop()
        if (!pomodoroRunning) return
        const now = Date.now()
        const deadline = (Persistent.states.timer.pomodoro.start + pomodoroLapDuration) * 1000
        const delay = pomodoroViews > 0 ? Math.min(deadline - now, 1000 - now % 1000) : deadline - now
        pomodoroTimer.interval = Math.max(1, Math.min(delay, 2147483647))
        pomodoroTimer.start()
    }
    onPomodoroRunningChanged: Qt.callLater(root.schedulePomodoro)
    onPomodoroLapDurationChanged: Qt.callLater(root.schedulePomodoro)
    onPomodoroViewsChanged: {
        if (pomodoroViews > 0 && pomodoroRunning) refreshPomodoro()
        Qt.callLater(root.schedulePomodoro)
    }
    Connections {
        target: Persistent.states.timer.pomodoro
        function onStartChanged() { Qt.callLater(root.schedulePomodoro) }
    }
    // Recheck the absolute deadline after sleep or a system clock adjustment.
    Connections {
        target: DateTime.clock
        enabled: root.pomodoroRunning && root.pomodoroViews === 0
        function onMinutesChanged() { root.schedulePomodoro() }
    }
    Timer {
        id: pomodoroTimer
        onTriggered: {
            root.refreshPomodoro()
            root.schedulePomodoro()
        }
    }

    function togglePomodoro() {
        if (pomodoroRunning) refreshPomodoro()
        Persistent.states.timer.pomodoro.running = !pomodoroRunning;
        if (Persistent.states.timer.pomodoro.running) {
            // Start/Resume
            Persistent.states.timer.pomodoro.start = getCurrentTimeInSeconds() + pomodoroSecondsLeft - pomodoroLapDuration;
        }
    }

    function resetPomodoro() {
        Persistent.states.timer.pomodoro.running = false;
        Persistent.states.timer.pomodoro.isBreak = false;
        Persistent.states.timer.pomodoro.start = getCurrentTimeInSeconds();
        Persistent.states.timer.pomodoro.cycle = 0;
        refreshPomodoro();
    }

    // Stopwatch
    function refreshStopwatch() {  // Stopwatch stores time in 10ms
        const now = getCurrentTimeIn10ms()
        // An older JsonAdapter persisted only the low 32 bits of this timestamp.
        stopwatchTime = Math.abs(stopwatchStart) <= 2147483648
            ? (now - stopwatchStart) >>> 0 : Math.max(0, now - stopwatchStart)
    }

    Timer {
        id: stopwatchTimer
        interval: 16
        running: root.stopwatchRunning && root.stopwatchViews > 0
        repeat: true
        onTriggered: refreshStopwatch()
    }

    function toggleStopwatch() {
        if (root.stopwatchRunning)
            stopwatchPause();
        else
            stopwatchResume();
    }

    function stopwatchPause() {
        if (stopwatchRunning) refreshStopwatch()
        Persistent.states.timer.stopwatch.running = false;
    }

    function stopwatchResume() {
        if (stopwatchTime === 0) Persistent.states.timer.stopwatch.laps = [];
        Persistent.states.timer.stopwatch.running = true;
        Persistent.states.timer.stopwatch.start = getCurrentTimeIn10ms() - stopwatchTime;
    }

    function stopwatchReset() {
        stopwatchTime = 0;
        Persistent.states.timer.stopwatch.laps = [];
        Persistent.states.timer.stopwatch.running = false;
    }

    function stopwatchRecordLap() {
        if (stopwatchRunning) refreshStopwatch()
        Persistent.states.timer.stopwatch.laps.push(stopwatchTime);
    }
}
