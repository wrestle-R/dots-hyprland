# Auto start Hyprland on tty1
if [ -z "$DISPLAY" ] && [ "$XDG_VTNR" -eq 1 ]; then
  mkdir -p ~/.cache
  if [ -x /usr/lib/rdp-hyprland-watchdog/launch ]; then
    exec /usr/lib/rdp-hyprland-watchdog/launch > ~/.cache/hyprland.log 2>&1
  fi
  exec start-hyprland > ~/.cache/hyprland.log 2>&1
fi
