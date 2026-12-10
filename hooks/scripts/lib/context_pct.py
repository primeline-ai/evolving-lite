"""Resolve a hook session and estimate its context usage."""

import json
import os
import re
import sys
from pathlib import Path

from transcript_tail import transcript_entries


def context_pct(transcript_path):
    try:
        window = int(os.environ.get("EVOLVING_CONTEXT_WINDOW", ""))
    except ValueError:
        window = 0
    for entry in transcript_entries(transcript_path, 512 * 1024, newest_first=True):
        message = entry.get("message")
        if entry.get("type") != "assistant" or not isinstance(message, dict):
            continue
        if window <= 0:
            model = message.get("model")
            window = 200000 if isinstance(model, str) and "haiku" in model.lower() else 1000000
        usage = message.get("usage")
        if not isinstance(usage, dict):
            continue
        tokens = 0
        for key in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"):
            value = usage.get(key)
            if type(value) is int and value > 0:
                tokens += value
        return min(100, tokens * 100 // window)
    return 0


def main(fallback_session, state_dir, legacy_dir):
    try:
        payload = json.load(sys.stdin)
    except (ValueError, OSError, RecursionError):
        payload = {}
    if not isinstance(payload, dict):
        payload = {}

    session = next(
        value for value in (
            payload.get("session_id"), os.environ.get("CLAUDE_CODE_SESSION_ID"),
            os.environ.get("CLAUDE_SESSION_ID"), fallback_session,
        )
        if isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_.-]+", value)
    )
    for directory in dict.fromkeys((state_dir, legacy_dir)):
        path = Path(directory) / f"claude-context-pct-{session}.txt"
        if path.is_file():
            try:
                value = path.read_text(encoding="utf-8").strip().removesuffix("%")
                pct = min(100, max(0, int(value.partition(".")[0])))
            except (OSError, ValueError):
                continue
            break
    else:
        pct = context_pct(payload.get("transcript_path"))
    print(session, pct)


if __name__ == "__main__":
    main(*sys.argv[1:])
