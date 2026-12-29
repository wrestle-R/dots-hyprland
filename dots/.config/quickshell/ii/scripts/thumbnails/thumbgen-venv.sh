#!/usr/bin/env bash
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

venv="${ILLOGICAL_IMPULSE_VIRTUAL_ENV:-$HOME/.local/state/quickshell/.venv}"
exec env GIO_USE_VFS=local "$venv/bin/python" "$SCRIPT_DIR/thumbgen.py" "$@"
