#!/usr/bin/env python3
"""
Precompact Extract - PreCompact hook for knowledge rescue.
Adapted from Evolving (~150 lines -> ~100 lines).

Before context compaction wipes the conversation, scan the recent
transcript for decisions, solutions, and patterns worth saving.
Creates experience files from extracted knowledge.

Tier 3: Only active from session 10+.
Fail-open: never blocks compaction.

Removed from Evolving version:
- Kairn sync staging (writes directly to experiences)
"""

import re
import sys
from collections.abc import Iterable
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "lib"))
import common
from transcript_tail import transcript_entries

EXTRACTION_PATTERNS = {
    "solution": re.compile(
        r"\b(?:root cause (?:was|is)|the (?:issue|problem|bug) was|fixed by|was caused by)\b",
        re.IGNORECASE,
    ),
    "decision": re.compile(
        r"\b(?:decided to\b|decision:|(?:[wW]e|I) chose\b)"
        r"|^(?=.*\bbecause\b).*\b(?:decided|chose|picked)\b",
        re.IGNORECASE,
    ),
    "pattern": re.compile(r"\b(?:lesson learned|rule of thumb|best practice)\b", re.IGNORECASE),
}
NARRATION = re.compile(
    r"^(?:Let me\b|I['’]ll\b|I will\b|I['’]m going to\b|Next,|Now |Running\b|Checking\b)",
    re.IGNORECASE,
)
MAX_PART_CHARS = 20000
TAG_BLOCK = re.compile(
    r"<([^\W\d][\w.:-]*)(?:\s[^<>]*)?>(?:(?!<\1(?=[\s/>])).){0,4000}?</\1\s*>",
    re.DOTALL,
)
TAG_FRAGMENT = re.compile(r"<(?:[^\W\d_]|/)")
SENTENCE_BREAK = re.compile(r"(?<=[.!?])(?=\s)|[\r\n]")
PATH_SEGMENT = re.compile(r"(?<=\S)/(?=\S)|(?<!\S)/(?=\w)")


def dedupe_key(sentence: str) -> str:
    return sentence.lower()[:50]


def saved_keys() -> set[str]:
    keys = set()
    for path in common.EXPERIENCES_DIR.glob("exp-*.json"):
        experience = common.safe_read_json(path)
        if isinstance(experience, dict) and experience.get("source") == "precompact-extract":
            solution = experience.get("solution")
            if isinstance(solution, str):
                keys.add(dedupe_key(solution))
    return keys


def extract_knowledge(parts: str | Iterable[str]) -> list:
    """Extract knowledge markers from conversation text."""
    if isinstance(parts, str):
        parts = [parts]
    findings = []
    seen = set()
    sentences = (
        sentence
        for part in parts
        for line in reversed(TAG_BLOCK.sub(" ", common.clean_for_disk(part, MAX_PART_CHARS)).splitlines())
        if not TAG_FRAGMENT.search(line)
        for sentence in reversed(SENTENCE_BREAK.split(line))
    )
    for raw_sentence in sentences:
        sentence = raw_sentence.strip()
        if not 30 <= len(sentence) <= 240 or NARRATION.match(sentence):
            continue
        lowered = sentence.lower()
        if PATH_SEGMENT.search(sentence) or any(
            marker in lowered for marker in ("`", "exit code", "http")
        ):
            continue
        if sum(char.isalpha() for char in sentence) * 5 < len(sentence) * 3:
            continue

        key = dedupe_key(sentence)
        if key in seen:
            continue
        for knowledge_type, pattern in EXTRACTION_PATTERNS.items():
            if pattern.search(sentence):
                findings.append({"type": knowledge_type, "content": sentence})
                seen.add(key)
                break
        if len(findings) == 5:
            break
    return findings


def transcript_parts(path):
    for entry in transcript_entries(path, 2 * 1024 * 1024, newest_first=True):
        if entry.get("type") == "system" and entry.get("subtype") == "compact_boundary":
            break
        if entry.get("isMeta") is True or entry.get("isCompactSummary") is True:
            continue
        message = entry.get("message")
        if entry.get("type") not in ("user", "assistant") or not isinstance(message, dict):
            continue
        content = message.get("content")
        if isinstance(content, str):
            yield content
        elif isinstance(content, list):
            for block in reversed(content):
                if isinstance(block, dict) and block.get("type") == "text":
                    text = block.get("text")
                    if isinstance(text, str):
                        yield text


def main():
    try:
        # The README consistency check detects direct calls to is_tier_active.
        is_tier_active = common.is_tier_active
        if not is_tier_active(3):
            common.write_sentinel("precompact-extract", "skip-tier")
            sys.exit(0)

        hook_input = common.read_hook_input()

        transcript_path = hook_input.get("transcript_path")
        if transcript_path:
            parts = transcript_parts(transcript_path)
        else:
            transcript = hook_input.get("transcript", hook_input.get("content", ""))
            if not isinstance(transcript, str) or len(transcript) < 100:
                common.write_sentinel("precompact-extract", "skip-short")
                sys.exit(0)

            parts = [transcript]

        # Select the newest candidates before checking storage to keep retries stable.
        candidates = extract_knowledge(parts)
        existing = saved_keys() if candidates else set()
        findings = [
            finding for finding in candidates
            if dedupe_key(finding["content"]) not in existing
        ]

        if not findings:
            common.write_sentinel("precompact-extract", "no-findings")
            sys.exit(0)

        # Save each finding as an experience
        saved = 0
        for finding in findings:
            result = common.create_experience(
                summary=f"Pre-compaction extract [{finding['type']}]: {finding['content'][:80]}",
                exp_type=finding["type"],
                tags=["precompact", "auto-extracted", finding["type"]],
                solution=finding["content"],
                confidence=0.6,  # Lower confidence for auto-extracted
                source="precompact-extract"
            )
            if result:
                saved += 1

        common.write_sentinel("precompact-extract", f"saved-{saved}")

    except Exception:
        # Fail-open: NEVER block compaction
        common.write_sentinel("precompact-extract", "error")

    sys.exit(0)


if __name__ == "__main__":
    main()
