#!/usr/bin/env bash
set -uo pipefail

locked() {
    timeout 1 hyprctl -j locked | jq -e '.locked == true' >/dev/null
}
request_lock() {
    timeout 2 qs -c ii ipc call lock activate
}
secure() {
    timeout 1 qs -c ii ipc call slumber status | jq -e '.secure == true' >/dev/null
}
external_lock() {
    jq -e '.lock.useHyprlock == true' "${XDG_CONFIG_HOME:-$HOME/.config}/illogical-impulse/config.json" \
        >/dev/null 2>&1 && pgrep -u "$UID" -x hyprlock >/dev/null
}

# Wait on the exact shell PID without polling. Only one waiter per instance.
# Never restart after unlock or logout, or chain retries on a crashing shell.
if [[ ${1:-} == --watch ]]; then
    [[ ${2:-} =~ ^[1-9][0-9]*$ ]] || exit 2
    watch_file="$XDG_RUNTIME_DIR/ii-lock-watch-$2"
    exec 9>"$watch_file" || exit 1
    flock -n 9 || exit 0
    pidwait -p "$2" || { [[ ! -d /proc/$2 ]] || exit 1; }
    rm -f -- "$watch_file"
    sleep 0.5
    locked || exit 0
    external_lock && exit 0
fi

if ! request_lock; then
    # A daemon still belongs to its caller's cgroup. Start in Hyprland's
    # session so ending a terminal or maintenance job cannot take down ii.
    hyprctl dispatch 'hl.dsp.exec_cmd("env MALLOC_CONF=thp:never,narenas:4,dirty_decay_ms:2000 qs -n -c ii")'
    deadline=$((SECONDS + 4))
    for attempt in {1..15}; do
        sleep 0.2
        request_lock && break
        (( SECONDS >= deadline )) && break
    done
fi
deadline=$((SECONDS + 3))
for attempt in {1..20}; do
    if locked; then
        if secure; then
            if [[ ${1:-} != --watch ]]; then
                pid=$(timeout 1 qs -c ii list --json | jq -r '.[0].pid')
                if [[ $pid =~ ^[1-9][0-9]*$ ]]; then
                    hyprctl dispatch "hl.dsp.exec_cmd('bash ~/.config/hypr/custom/lock-session.sh --watch $pid')"
                fi
            fi
            exit 0
        fi
        external_lock && exit 0
    fi
    (( SECONDS >= deadline )) && break
    sleep 0.1
done
timeout 3 notify-send -u critical "Lock failed" "Could not confirm a working lock screen. Keep the device attended."
exit 1
