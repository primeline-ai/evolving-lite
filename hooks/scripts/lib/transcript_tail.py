"""Read recent JSONL transcript entries within a byte limit."""

import json
from pathlib import Path


def transcript_entries(path, limit, *, newest_first=False):
    if not path:
        return
    try:
        transcript = Path(path)
        if not transcript.is_file():
            return
        with transcript.open("rb") as stream:
            size = stream.seek(0, 2)
            stream.seek(max(0, size - limit))
            lines = stream.read(min(size, limit)).split(b"\n")
    except (OSError, TypeError, ValueError):
        return

    for line in reversed(lines) if newest_first else lines:
        try:
            entry = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if isinstance(entry, dict):
            yield entry
