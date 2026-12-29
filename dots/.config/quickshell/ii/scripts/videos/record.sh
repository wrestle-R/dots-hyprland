#!/usr/bin/env bash

notice() {
    notify-send "$1" "$2" -a Recorder </dev/null >/dev/null 2>&1 &
}
fail() {
    notice "Recording failed" "$1"
    exit 2
}

# A detached region recording can outlive the picker. Report its own token
# on every exit, including a failed launch, without polling the process list.
if [[ ${1:-} == --region-session ]]; then
    [[ $# -ge 3 && -n $2 && -n $3 ]] || exit 2
    shell_path=$2
    session=$3
    shift 3
    trap 'qs -p "$shell_path" ipc call region finished "$session" >/dev/null 2>&1' EXIT
fi

# pkill status 1 can also mean a matching process could not be signalled.
# Only a confirmed absence may start a new selection.
if pgrep -u "$UID" -x wf-recorder >/dev/null; then
    pkill -INT -u "$UID" -x wf-recorder || fail "Could not stop the recorder."
    notice "Stopping recording" "Finishing the video file."
    exit 0
else
    [[ $? == 1 ]] || fail "Could not check the recorder status."
fi
[[ ${1:-} == --stop-if-running ]] && exit 1

region=
sound=false
fullscreen=false
while (( $# )); do
    case "$1" in
        --region)
            [[ ${2:-} =~ ^-?[0-9]+,-?[0-9]+[[:space:]][1-9][0-9]*x[1-9][0-9]*$ ]] ||
                fail "Expected a region such as 20,30 800x600."
            region=$2
            shift ;;
        --fullscreen) fullscreen=true ;;
        --sound) sound=true ;;
        *) fail "Unknown recording option." ;;
    esac
    shift
done
[[ $fullscreen == false || -z $region ]] || fail "Choose a region or a full screen."

config="${XDG_CONFIG_HOME:-$HOME/.config}/illogical-impulse/config.json"
directory=
if [[ -f $config ]]; then
    directory=$(jq -r '.screenRecord.savePath // empty' "$config") || fail "Could not read recording settings."
fi
directory=${directory:-"$HOME/Videos"}
[[ -d $directory ]] || mkdir -p -- "$directory" || fail "Could not create the recording folder."
cd -- "$directory" || fail "Could not open the recording folder."

args=(--pixel-format yuv420p -t)
if $fullscreen; then
    monitor=$(hyprctl monitors -j | jq -er 'first(.[] | select(.focused == true) | .name)') ||
        fail "Could not find the focused monitor."
    [[ -n $monitor ]] || fail "No focused monitor."
    args+=(-o "$monitor")
else
    if [[ -z $region ]]; then
        if ! region=$(slurp) || [[ -z $region ]]; then
            notice "Recording cancelled" "Selection was cancelled."
            exit 1
        fi
    fi
    args+=(--geometry "$region")
fi

if $sound; then
    # Select one output monitor, never the microphone or a list of devices.
    sink=$(pactl get-default-sink) || fail "Could not find the default audio output."
    [[ -n $sink && $sink != *$'\n'* ]] || fail "No default audio output."
    args+=("--audio=$sink.monitor")
fi

printf -v filename 'recording_%(%Y-%m-%d_%H.%M.%S)T.mp4' -1
if [[ -e $filename ]]; then filename="${filename%.mp4}_$$.mp4"; fi
notice "Starting recording" "$filename"
# Wait for finalization so external stops and encoder failures close the
# correct region border, and a failed encode never gets a success notice.
wf-recorder "${args[@]}" -f "./$filename"
result=$?
if (( result == 0 )) && [[ -s $filename ]]; then
    notice "Recording saved" "$filename"
elif (( result != 0 )); then
    notice "Recording failed" "Recorder exited with status $result."
else
    fail "The recorder produced no video file."
fi
exit "$result"
