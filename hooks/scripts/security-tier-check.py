#!/usr/bin/env python3
"""
Security Tier Check - PreToolUse hook for Bash commands.
Adapted from Evolving. Simplified for Evolving Lite.

10-tier security system:
  Tier 10-7: BLOCK (catastrophic, reverse shell, code exec, prompt injection)
  Tier 6-5: WARN_CONFIRM (data exfil, credential access)
  Tier 4-3: WARN (destructive, sudo)
  Tier 2-1: LOG (elevated, monitoring)

The allowlist permits commands in tiers 1-6 only when every segment matches
and the command has no command substitution or output redirection.
Tiers 7-10 always block.

Exit Codes: 0 = Allow, 1 = Warn/Confirm, 2 = Block
"""

import json
import posixpath
import re
import shlex
import sys
from collections.abc import Iterator
from datetime import datetime
from itertools import product
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "lib"))
from common import PLUGIN_ROOT, clean_for_disk, write_sentinel, safe_read_json


def load_tiers() -> dict:
    tiers_file = PLUGIN_ROOT / "hooks" / "security-tiers.json"
    data = safe_read_json(tiers_file)
    return data.get("tiers", {})


def load_allowlist() -> list:
    """Load case-insensitive regex patterns for eligible commands."""
    allowlist_file = PLUGIN_ROOT / "_memory" / "security" / "allowlist.json"
    data = safe_read_json(allowlist_file)
    return data.get("patterns", [])


def log_injection_attempt(command: str, tier: int, name: str) -> None:
    """Record a blocked prompt-injection command to the shared injection ledger.

    Same sink the sanitizer writes to, so all injection events live in one place.
    """
    log_dir = PLUGIN_ROOT / "_memory" / "security"
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
        entry = {
            "timestamp": datetime.now().isoformat(),
            "source": "security-tier-check",
            "tier": tier,
            "name": name,
            "action": "block",
            "command": clean_for_disk(command, 200),
        }
        with open(log_dir / "injection-attempts.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")
    except Exception:
        pass  # logging failure must never break the gate


def is_allowlisted(command: str, allowlist: list) -> bool:
    for pattern in allowlist:
        try:
            if re.search(pattern, command, re.IGNORECASE):
                return True
        except re.error:
            continue
    return False


_ESCAPE_SPAN = re.compile(r"\\[\s\S]")
_QUOTED_SPAN = re.compile(
    r"""\\[\s\S]|\$\$|\$'(?:\\[\s\S]|[^'\\])*'|'[^']*'"""
    r'|"(?:\\[\s\S]|[^"\\])*"'
)
_SEGMENT_TOKEN = re.compile(_QUOTED_SPAN.pattern + r"|(?P<separator>\|\||&&|\|&|[;\n|&])")
_ANSI_ESCAPE = re.compile(
    r"\\(x[0-9a-fA-F]{1,2}|u[0-9a-fA-F]{1,4}|U[0-9a-fA-F]{1,8}|[0-7]{1,3}|[\s\S])"
)
_ANSI_LITERALS = {
    "a": "\a", "b": "\b", "e": "\x1b", "E": "\x1b", "f": "\f",
    "n": "\n", "r": "\r", "t": "\t", "v": "\v", "\\": "\\", "'": "'", '"': '"',
}


def _join_line_continuations(command: str) -> str:
    # Consume escape pairs from left to right to preserve even backslash runs.
    return _ESCAPE_SPAN.sub(lambda match: "" if match[0] == "\\\n" else match[0], command)


def _decode_ansi_escape(match: re.Match) -> str:
    escape = match[1]
    if escape.startswith("x") and len(escape) > 1:
        return chr(int(escape[1:], 16))
    if escape[0] in "uU" and len(escape) > 1:
        code_point = int(escape[1:], 16)
        if code_point > 0x10FFFF or 0xD800 <= code_point <= 0xDFFF:
            return match[0]
        return chr(code_point)
    if escape[0] in "01234567":
        return chr(int(escape, 8) & 0xff)
    return _ANSI_LITERALS.get(escape, match[0])


def _normalize_span(match: re.Match) -> str:
    span = match[0]
    if span.startswith("$'"):
        return _ANSI_ESCAPE.sub(_decode_ansi_escape, span[2:-1]).partition("\0")[0]
    if span.startswith("'"):
        return span[1:-1]
    if span.startswith('"'):
        return _ESCAPE_SPAN.sub(lambda escape: escape[0][1:], span[1:-1])
    if span.startswith("\\"):
        return span[1:]
    return span


def _blank_spans(command: str, prefixes: tuple[str, ...]) -> str:
    return _QUOTED_SPAN.sub(
        lambda match: " " if match[0].startswith(prefixes) else match[0], command
    )


def _strip_quoted(command: str) -> str:
    return _blank_spans(command, ("'", '"', "$'", "\\"))


def _strip_single_quoted(command: str) -> str:
    return _blank_spans(command, ("'", "$'"))


def split_segments(command: str) -> list[str]:
    segments = []
    start = 0
    for token in _SEGMENT_TOKEN.finditer(command):
        if token.lastgroup == "separator":
            segments.append(command[start:token.start()])
            start = token.end()
    segments.append(command[start:])
    return [segment.strip() for segment in segments if segment.strip()]


def has_command_substitution(command: str) -> bool:
    unquoted = _strip_single_quoted(command)
    return any(marker in unquoted for marker in ("$(", "`", "<(", ">("))


def has_output_redirection(command: str) -> bool:
    return ">" in _strip_quoted(command)


def all_segments_allowlisted(command: str, segments: list[str], allowlist: list) -> bool:
    return (
        bool(allowlist and segments)
        and not has_command_substitution(command)
        and not has_output_redirection(command)
        and all(is_allowlisted(segment, allowlist) for segment in segments)
    )


_WRAPPER_VALUE_OPTIONS = {
    "sudo": {
        "-C", "-D", "-g", "-h", "-p", "-R", "-r", "-t", "-T", "-U", "-u",
        "--chdir", "--chroot", "--close-from", "--command-timeout", "--group",
        "--host", "--other-user", "--prompt", "--role", "--type", "--user",
    },
    "env": {"-C", "-S", "-u", "--chdir", "--split-string", "--unset"},
    "exec": {"-a"},
    "nice": {"-n", "--adjustment"},
    "time": {"-f", "-o", "--format", "--output"},
    "timeout": {"-s", "-k", "--signal", "--kill-after"},
    "doas": {"-u", "-C"},
    "xargs": {
        "-a", "-d", "-E", "-I", "-L", "-n", "-P", "-s", "--arg-file", "--delimiter",
        "--max-args", "--max-procs", "--max-chars",
        # Optional long values for eof, replace and max-lines are attached with '='.
    },
    "stdbuf": {"-i", "-o", "-e", "--input", "--output", "--error"},
    "ionice": {"-c", "-n", "-p", "--class", "--classdata", "--pid"},
    "caffeinate": {"-t", "-w"},
}
_WRAPPER_FLAGS = {
    "sudo": {
        "-A", "-b", "-E", "-H", "-i", "-k", "-n", "-P", "-S", "-s", "--askpass",
        "--background", "--login", "--non-interactive", "--preserve-env", "--preserve-groups",
        "--reset-timestamp", "--set-home", "--shell", "--stdin",
    },
    "doas": {"-L", "-n", "-s"},
    "env": {"-", "-0", "-i", "-v", "--debug", "--ignore-environment", "--null"},
    "exec": {"-c", "-l"},
    "command": {"-p", "-v", "-V"},
    "time": {"-a", "-p", "-v", "--append", "--portability", "--quiet", "--verbose"},
    "timeout": {"-f", "-p", "-v", "--foreground", "--preserve-status", "--verbose"},
    "xargs": {
        "-0", "-o", "-p", "-r", "-t", "-x", "--eof", "--exit", "--interactive", "--max-lines",
        "--no-run-if-empty", "--null", "--open-tty", "--replace", "--verbose",
    },
    "ionice": {"-t", "--ignore"},
    "caffeinate": {"-d", "-i", "-m", "-s", "-u"},
    "setsid": {"-c", "-f", "-w", "--ctty", "--fork", "--wait"},
}
_WRAPPERS = {*_WRAPPER_VALUE_OPTIONS, *_WRAPPER_FLAGS, "builtin", "nohup"}
_SHELL_PREFIXES = {"!", "{", "if", "then", "elif", "else", "do", "while", "until"}
_MAX_WRAPPER_CANDIDATES = 32
_ASSIGNMENT = re.compile(r"[a-zA-Z_][a-zA-Z_0-9]*=")
_BRACE_GROUP = re.compile(r"(?<!\$)\{([^{}]*,[^{}]*)\}")
_FIND_EXEC_ACTIONS = {"-exec", "-execdir", "-ok", "-okdir"}
_FIND_DESTROYING_PROGRAMS = {"rm", "unlink", "rmdir", "shred", "truncate", "srm"}
_FIND_ROOT_PATHS = {"/", "/*", "~", "~/*", "$HOME", "${HOME}", "$HOME/*", "${HOME}/*"}
_FIND_USER_HOME = re.compile(r"~[\w.][\w.-]*\$?(?:/\*)?")
_FIND_EXPRESSION_TOKENS = _FIND_EXEC_ACTIONS | {
    "-Bmin", "-Bnewer", "-Btime", "-a", "-acl", "-amin", "-and", "-anewer", "-atime",
    "-cmin", "-cnewer", "-context", "-ctime", "-daystart", "-delete", "-depth", "-empty",
    "-executable", "-false", "-files0-from", "-flags", "-fls", "-follow", "-fprint", "-fprint0",
    "-fprintf", "-fstype", "-gid", "-group", "-help", "--help", "-ignore_readdir_race", "-ilname",
    "-iname", "-inum", "-ipath", "-iregex", "-iwholename", "-links", "-lname", "-ls", "-maxdepth",
    "-mindepth", "-mmin", "-mnewer", "-mount", "-mtime", "-name", "-newer", "-nogroup",
    "-noignore_readdir_race", "-noleaf", "-not", "-nouser", "-nowarn", "-o", "-or", "-path",
    "-perm", "-print", "-print0", "-printf", "-prune", "-quit", "-readable", "-regex",
    "-regextype", "-samefile", "-size", "-sparse", "-true", "-type", "-uid", "-used", "-user",
    "-version", "--version", "-warn", "-wholename", "-writable", "-xattr", "-xattrname", "-xdev",
    "-xtype",
}
_FIND_NEWER_TEST = re.compile(r"-newer[aBcm][aBcmt]")


def _wrapper_option_widths(wrapper: str, option: str) -> tuple[int, ...]:
    value_options = _WRAPPER_VALUE_OPTIONS.get(wrapper, ())
    flags = _WRAPPER_FLAGS.get(wrapper, ())
    if option in value_options:
        return (2,)
    if option in flags or "=" in option or (wrapper == "nice" and option[1:].isdigit()):
        return (1,)
    if not option.startswith("--"):
        short_options = ["-" + letter for letter in option[1:]]
        for offset, short_option in enumerate(short_options, start=1):
            if short_option in value_options:
                # The first value-taking option ends the cluster.
                return (2,) if offset == len(short_options) else (1,)
        if short_options and all(short_option in flags for short_option in short_options):
            return (1,)
    return (1, 2)


def _skip_wrappers(words: list[str]) -> Iterator[list[str]]:
    pending = {(0, "")}
    program_starts = set()
    while pending:
        # Visit positions in order so branches reaching the same state merge.
        index, wrapper = min(pending)
        if len(pending) + len(program_starts) > _MAX_WRAPPER_CANDIDATES:
            for start in range(index, len(words)):
                head = words[start].lstrip("(")
                if start not in program_starts and head != "{":
                    yield [head, *words[start + 1:]]
            return
        pending.remove((index, wrapper))
        if index >= len(words):
            continue
        word = words[index]
        if wrapper and word == "--":
            pending.add((index + (2 if wrapper == "timeout" else 1), ""))
        elif wrapper and word.startswith("-"):
            for width in _wrapper_option_widths(wrapper, word):
                pending.add((index + width, wrapper))
        elif wrapper == "timeout":
            pending.add((index + 1, ""))
        else:
            head = word.lstrip("(")
            if head in _SHELL_PREFIXES or (word and not head) or _ASSIGNMENT.match(head):
                pending.add((index + 1, ""))
                continue
            program = posixpath.basename(head)
            if program in _WRAPPERS:
                pending.add((index + 1, program))
            elif index not in program_starts:
                program_starts.add(index)
                yield [head, *words[index + 1:]]


def _expand_braces(words: list[str]) -> list[str]:
    expanded = []
    brace_word_count = 0
    for word in words:
        parts = _BRACE_GROUP.split(word)
        if len(parts) == 1:
            expanded.append(word)
            continue
        choices = [part.split(",") if index % 2 else [part]
                   for index, part in enumerate(parts)]
        for expansion in product(*choices):
            if brace_word_count == 64:
                raise ValueError("structural command check exceeded 64 words")
            expanded.append("".join(expansion))
            brace_word_count += 1
    return expanded


def _normalize_target(word: str) -> str:
    if word.startswith("~/"):
        return "~" + _normalize_target(word[1:]).rstrip("/")
    if word.startswith("/"):
        word = "/" + word.lstrip("/")
    return posixpath.normpath(word)


def _is_protected_target(word: str) -> bool:
    if word.startswith(("~", "$HOME", "${HOME}")):
        return True
    target = _normalize_target(word)
    if not target.startswith("/"):
        return False
    return target not in {"/tmp", "/var/tmp"} and not target.startswith(
        ("/tmp/", "/var/tmp/")
    )


def _is_catastrophic_segment(segment: str) -> bool:
    try:
        words = shlex.split(segment, posix=True)
    except ValueError:
        words = segment.split()
    return any(_is_catastrophic_command(_expand_braces(argv)) for argv in _skip_wrappers(words))


def _rm_catastrophic(args: list[str]) -> bool:
    recursive = False
    options = True
    targets = []
    for word in args:
        if options and word == "--":
            options = False
        elif options and word.startswith("-") and word != "-":
            option = word.partition("=")[0]
            if (len(option) >= 3 and "--recursive".startswith(option)) or (
                not word.startswith("--") and ("r" in word or "R" in word)
            ):
                recursive = True
        else:
            targets.append(word)
    return recursive and any(_is_protected_target(word) for word in targets)


def _truncate_destroys(args: list[str]) -> bool:
    words = iter(args)
    has_size = False
    for word in words:
        if word == "--":
            break
        if not word.startswith("-") or word in {"-", "-c", "--no-create", "-o", "--io-blocks"}:
            continue
        if word.startswith("--"):
            option, separator, value = word.partition("=")
            if len(option) < len("--si") or not "--size".startswith(option):
                return True
            size = value if separator else next(words, "")
        else:
            short_size = re.match(r"-[co]*s", word)
            if short_size is None:
                return True
            size = word[short_size.end():] or next(words, "")
        if not size.startswith(("+", ">", "%")):
            return True
        has_size = True
    return not has_size


def _find_catastrophic(args: list[str]) -> bool:
    paths = []
    index = 0
    while index < len(args):
        option = args[index]
        if option == "--":
            index += 1
            break
        if (not option.startswith("-") or option in _FIND_EXPRESSION_TOKENS
                or _FIND_NEWER_TEST.fullmatch(option)):
            break
        if option == "-f" and index + 1 < len(args):
            paths.append(args[index + 1])
            index += 2
        elif option == "-D":
            index += 2
        else:
            index += 1
    while index < len(args) and not args[index].startswith(("-", "(", "!")):
        paths.append(args[index])
        index += 1
    protected_path = any(
        path in _FIND_ROOT_PATHS or _FIND_USER_HOME.fullmatch(path)
        for path in map(_normalize_target, paths)
    )

    while index < len(args):
        word = args[index]
        index += 1
        if word == "-delete" and protected_path:
            return True
        if word in _FIND_EXEC_ACTIONS:
            command_start = index
            while index < len(args) and args[index] not in {";", "+"}:
                index += 1
            if index < len(args):
                for command in _skip_wrappers(args[command_start:index]):
                    program = posixpath.basename(command[0])
                    if (
                        protected_path
                        and program in _FIND_DESTROYING_PROGRAMS
                        and (program != "truncate" or _truncate_destroys(command[1:]))
                    ):
                        return True
                    if _is_catastrophic_command(command):
                        return True
            index += 1
    return False


def _is_catastrophic_command(words: list[str]) -> bool:
    if not words:
        return False
    program = posixpath.basename(words[0])
    args = words[1:]
    if program == "rm":
        return _rm_catastrophic(args)
    if program == "find":
        return _find_catastrophic(args)
    if program == "shred":
        return any(_normalize_target(word).startswith("/dev/") for word in args)
    if program == "dd":
        return any(word.startswith("of=") and _normalize_target(word[3:]).startswith("/dev/")
                   for word in args)
    return program.startswith("mkfs")


def check_command(command: str, tiers: dict, allowlist: list) -> dict:
    joined = _join_line_continuations(command)
    segments = split_segments(joined)
    raw_segments = split_segments(command) if command != joined else []
    candidates = [command, joined, _QUOTED_SPAN.sub(_normalize_span, joined)]
    candidates.extend(_QUOTED_SPAN.sub(_normalize_span, segment) for segment in segments)

    # Preserve normalized word boundaries and literal escapes for shlex.
    structural_segments = [
        _QUOTED_SPAN.sub(lambda match: shlex.quote(_normalize_span(match)), segment)
        for segment in segments
    ]
    if any(_is_catastrophic_segment(segment)
           for segment in [*raw_segments, *segments, *structural_segments]):
        tier = tiers["10"]
        return {
            "action": "BLOCK",
            "tier": 10,
            "name": tier["name"],
            "exit_code": tier.get("exit_code", 2),
        }

    for tier_num in sorted(tiers.keys(), key=int, reverse=True):
        tier = tiers[tier_num]
        for pattern in tier.get("patterns", []):
            try:
                regex = re.compile(pattern, re.IGNORECASE)
            except re.error:
                continue
            if any(regex.search(candidate) for candidate in candidates):
                action = tier.get("action", "LOG")
                if (
                    1 <= int(tier_num) <= 6
                    and action in {"WARN_CONFIRM", "WARN", "LOG"}
                    and all_segments_allowlisted(joined, segments, allowlist)
                ):
                    return {"action": "ALLOW", "tier": 0}
                return {
                    "action": action,
                    "tier": int(tier_num),
                    "name": tier.get("name", "UNKNOWN"),
                    "exit_code": tier.get("exit_code", 0),
                }

    return {"action": "ALLOW", "tier": 0}


def main():
    try:
        hook_input = json.loads(sys.stdin.read()) if not sys.stdin.isatty() else {}
    except (json.JSONDecodeError, OSError):
        hook_input = {}

    command = hook_input.get("tool_input", {}).get("command", "")
    if not command:
        write_sentinel("security-tier-check", "skip")
        sys.exit(0)

    result = check_command(command, load_tiers(), load_allowlist())
    action = result.get("action", "ALLOW")
    tier = result.get("tier", 0)
    name = result.get("name", "")

    if action == "BLOCK":
        if name == "PROMPT_INJECTION":
            log_injection_attempt(command, tier, name)
        print(json.dumps({"error": f"BLOCKED [Tier {tier} {name}]: Command not allowed. {command[:80]}"}))
        write_sentinel("security-tier-check", "block")
        sys.exit(2)
    elif action == "WARN_CONFIRM":
        # Note: exit(2) blocks the command. Claude Code hooks have no "soft confirm" mechanism.
        # Tiers 5-6 (credential access, data exfil) are treated as blocks with explanation.
        print(json.dumps({"error": f"BLOCKED [Tier {tier} {name}]: {command[:80]}"}))
        write_sentinel("security-tier-check", "block-warn")
        sys.exit(2)
    elif action == "WARN":
        print(json.dumps({"systemMessage": f"CAUTION [Tier {tier} {name}]: {command[:80]}", "continue": True}))
        write_sentinel("security-tier-check", "ok")
        sys.exit(0)
    elif action == "LOG":
        # Tiers 1-2: log for audit trail (package installs, permission changes).
        # Logging must never block the command - hence the defensive guard.
        try:
            from common import log_evolution_event
            excerpt = clean_for_disk(command, 100)
            log_evolution_event("security_log", f"Tier {tier} {name}: {excerpt}", source="security-tier-check")
        except Exception:
            pass
        write_sentinel("security-tier-check", "ok")
        sys.exit(0)
    else:
        write_sentinel("security-tier-check", "ok")
        sys.exit(0)


def _degrade_loudly() -> None:
    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "ask",
            "permissionDecisionReason": "security-tier-check could not classify this command",
        }
    }))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        _degrade_loudly()
        sys.exit(0)
