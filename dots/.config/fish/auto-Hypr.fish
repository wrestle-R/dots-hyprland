# Auto start Hyprland on tty1
if test -z "$DISPLAY" ;and test "$XDG_VTNR" -eq 1
    mkdir -p ~/.cache
    if test -x /usr/lib/rdp-hyprland-watchdog/launch
        exec /usr/lib/rdp-hyprland-watchdog/launch > ~/.cache/hyprland.log 2>&1
    end
    exec start-hyprland > ~/.cache/hyprland.log 2>&1
end
