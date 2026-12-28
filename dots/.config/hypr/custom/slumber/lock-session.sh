#!/usr/bin/env bash
# Ask the native lock first. Recover a missing shell without starting duplicates.
set -u
request_lock() {
    timeout 2 qs -c ii ipc call lock activate
}
if ! request_lock; then
    env MALLOC_CONF=thp:never,narenas:4,dirty_decay_ms:2000 qs -n -d -c ii
    for attempt in {1..15}; do
        sleep 0.2
        request_lock && break
    done
fi
for attempt in {1..20}; do
    if hyprctl -j locked | grep -Eq '"locked"[[:space:]]*:[[:space:]]*true'; then
        exit 0
    fi
    sleep 0.1
done
notify-send -u critical "Lock failed" "Quickshell could not confirm the session lock. Keep the device attended."
exit 1
