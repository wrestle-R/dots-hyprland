#!/usr/bin/env bash

QUICKSHELL_CONFIG_NAME="ii"
XDG_CONFIG_HOME="${XDG_CONFIG_HOME:-$HOME/.config}"
XDG_CACHE_HOME="${XDG_CACHE_HOME:-$HOME/.cache}"
XDG_STATE_HOME="${XDG_STATE_HOME:-$HOME/.local/state}"
CONFIG_DIR="$XDG_CONFIG_HOME/quickshell/$QUICKSHELL_CONFIG_NAME"
CACHE_DIR="$XDG_CACHE_HOME/quickshell"
STATE_DIR="$XDG_STATE_HOME/quickshell"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

term_alpha=100 #Set this to < 100 make all your terminals transparent
# sleep 0 # idk i wanted some delay or colors dont get applied properly
if [ ! -d "$STATE_DIR"/user/generated ]; then
  mkdir -p "$STATE_DIR"/user/generated
fi
cd "$CONFIG_DIR" || exit

# Parse only SCSS color declarations. Keep rendered files private until complete.
render_palette() {
  local name="$1" dir="$STATE_DIR/user/generated/terminal" tmp
  mkdir -p "$dir" || return 1
  tmp=$(mktemp "$dir/.$name.XXXXXXXX") || return 1
  if gawk -v alpha="$term_alpha" '
    NR == FNR {
      if ($1 ~ /^\$[[:alnum:]_]+:$/ && $2 ~ /^#[[:xdigit:]]+;$/)
        colors[substr($1, 2, length($1)-2)] = substr($2, 2, length($2)-2)
      next
    }
    {
      while (match($0, /\$[[:alnum:]_]+ #/)) {
        key = substr($0, RSTART+1, RLENGTH-3)
        if (!(key in colors)) exit 1
        $0 = substr($0, 1, RSTART-1) colors[key] substr($0, RSTART+RLENGTH)
      }
      gsub(/\$alpha/, alpha)
      printf "%s%s", $0, RT
    }
  ' "$STATE_DIR/user/generated/material_colors.scss" "$SCRIPT_DIR/terminal/$name" >"$tmp" && [[ -s "$tmp" ]]; then
    mv -f "$tmp" "$dir/$name" && return 0
  fi
  rm -f "$tmp"
  return 1
}

apply_kitty() {
  render_palette kitty-theme.conf || return

  pkill -USR1 -u "$UID" -x kitty || true
}

apply_anyterm() {
  render_palette sequences.txt || return

  for file in /dev/pts/*; do
    if [[ $file =~ ^/dev/pts/[0-9]+$ ]]; then
      {
      cat "$STATE_DIR"/user/generated/terminal/sequences.txt >"$file"
      } & disown || true
    fi
  done
}

apply_term() {
  apply_anyterm &
  apply_kitty &
}

# Check if terminal theming is enabled in config
CONFIG_FILE="$XDG_CONFIG_HOME/illogical-impulse/config.json"
if [ -f "$CONFIG_FILE" ]; then
  enable_terminal=$(jq -r '.appearance.wallpaperTheming.enableTerminal' "$CONFIG_FILE")
  if [ "$enable_terminal" = "true" ]; then
    apply_term &
  fi
else
  echo "Config file not found at $CONFIG_FILE. Applying terminal theming by default."
  apply_term &
fi

# apply_qt & # Qt theming is already handled by kde-material-colors
