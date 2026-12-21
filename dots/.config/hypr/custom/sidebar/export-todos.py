#!/usr/bin/env python3
"""Export archived local To Do entries without changing them or contacting Task Tick."""
import argparse
import json
import os
from pathlib import Path

def export(source, destination):
    items = json.loads(source.read_text(encoding="utf-8"))
    if not isinstance(items, list) or not all(
        isinstance(item, dict) and isinstance(item.get("content"), str)
        and isinstance(item.get("done"), bool) for item in items
    ):
        raise ValueError("Unexpected archive format")
    rows = [{"title": item["content"], "done": item["done"]} for item in items]
    data = (json.dumps(rows, ensure_ascii=False, indent=2) + "\n").encode()
    fd = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as output:
        output.write(data)

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    state = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")
    try:
        export(state / "quickshell/user/todo.json", args.destination)
    except (OSError, ValueError):
        parser.exit(1, "Check the local archive and choose a new writable destination.\n")
