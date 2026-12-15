"""Regression tests for Bash tier classification and allowlist handling."""

import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[1]
HOOK = Path(os.environ.get(
    "SECURITY_TIER_TEST_HOOK", ROOT / "hooks" / "scripts" / "security-tier-check.py"
))
SPEC = importlib.util.spec_from_file_location("security_tier_check_regression", HOOK)
CHECKER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CHECKER)
TIERS = json.loads((ROOT / "hooks" / "security-tiers.json").read_text(encoding="utf-8"))["tiers"]
BS = chr(92)


@pytest.mark.parametrize(
    ("command", "allowlist", "action"),
    [
        pytest.param("npm test && rm -rf /", ["npm test"], "BLOCK", id="compound"),
        pytest.param(
            "cat notes.txt <(cat ~/.aws/credentials)",
            ["cat notes"], "WARN_CONFIRM", id="process-substitution",
        ),
        pytest.param(
            'echo "$(cat ~/.aws/credentials)"',
            ["echo"], "WARN_CONFIRM", id="double-quoted-substitution",
        ),
        pytest.param("rm -rf /", ["rm"], "BLOCK", id="block-override"),
        pytest.param('r"m" -rf /', [], "BLOCK", id="quote-removal"),
        pytest.param(r"r\m -rf /", [], "BLOCK", id="backslash"),
        pytest.param("r\\\nm -rf /", [], "BLOCK", id="line-continuation"),
        pytest.param(r"$'\x72\x6d' -rf /", [], "BLOCK", id="ansi-c"),
    ],
)
def test_classification(command, allowlist, action):
    assert CHECKER.check_command(command, TIERS, allowlist)["action"] == action


@pytest.mark.parametrize("command", [
    "rm -fr /",
    "rm -r -f / --no-preserve-root",
    "rm --recursive --force /",
    "rm -Rf /",
    "rm -rf {/,}",
    "rm -rf /tmp/../",
    "sudo rm -fr /",
    "rm -rf ~/",
    "rm -fr $HOME",
    "find / -delete",
    "shred /dev/sda",
])
def test_structural_block(command):
    structural_tiers = {"10": {**TIERS["10"], "patterns": []}}
    for tiers in (structural_tiers, TIERS):
        result = CHECKER.check_command(command, tiers, [".*"])
        assert (result["tier"], result["action"], result.get("name")) == (
            10, "BLOCK", TIERS["10"]["name"],
        )


@pytest.mark.parametrize("command", [
    "rm -fr /home/alice",
    "rm -fr /usr",
    "rm -r -f /etc",
    "find -d / -delete",
    "find -x / -delete",
    "find $HOME -delete",
    "find /bin -exec rm -rf / +",
    r"find . -exec rm -fr /usr \;",
])
def test_recursive_deletion_policy_blocks(command):
    structural_tiers = {"10": {**TIERS["10"], "patterns": []}}
    for tiers in (structural_tiers, TIERS):
        result = CHECKER.check_command(command, tiers, [])
        assert (result["tier"], result["action"]) == (10, "BLOCK")


@pytest.mark.parametrize("command", [
    "rm -rf /tmp/x",
    "rm -fr build/",
    "find . -name x -delete",
    "rm -rf /tmp/build",
    "rm -fr /var/tmp/cache",
    "rm -rf build",
    "find . -name '*.pyc' -delete",
    "find /tmp -delete",
    "find . -exec rm {} +",
    'find /home/alice/project -name "*.pyc" -delete',
    "find $HOME/project -name x -delete",
])
def test_structural_non_root(command):
    assert CHECKER.check_command(command, TIERS, [])["tier"] != 10


@pytest.mark.parametrize(("command", "tier", "action"), [
    ("rm -rf ./build", 4, "WARN"),
    ("rm notes.txt", 0, "ALLOW"),
    ("ls -la", 0, "ALLOW"),
    ("git status", 0, "ALLOW"),
])
def test_structural_controls(command, tier, action):
    result = CHECKER.check_command(command, TIERS, [])
    assert (result["tier"], result["action"]) == (tier, action)


def test_long_git_add_allows():
    filenames = " ".join(f"f{index}" for index in range(80))
    result = CHECKER.check_command(f"git add {filenames}", TIERS, [])
    assert (result["tier"], result["action"]) == (0, "ALLOW")


def test_long_recursive_root_removal_blocks():
    filenames = " ".join(f"f{index}" for index in range(80))
    result = CHECKER.check_command(f"rm {filenames} -rf /", TIERS, [])
    assert (result["tier"], result["action"]) == (10, "BLOCK")


def test_brace_expansion_over_limit_raises():
    with pytest.raises(ValueError, match="exceeded 64 words"):
        CHECKER.check_command("echo " + "{a,b}" * 7, TIERS, [])


def test_internal_error_asks(tmp_path):
    result = subprocess.run(
        [sys.executable, str(HOOK)],
        input=json.dumps({"tool_input": {"command": 42}}),
        text=True,
        capture_output=True,
        env={**os.environ, "CLAUDE_PLUGIN_ROOT": str(ROOT), "EVOLVING_TMP": str(tmp_path)},
    )
    assert result.returncode == 0
    assert json.loads(result.stdout) == {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "ask",
            "permissionDecisionReason": "security-tier-check could not classify this command",
        }
    }


@pytest.mark.parametrize(
    ("command", "allowlist", "tier"),
    [
        ("ls -la", [], 0),
        ("git status", [], 0),
        ('echo "a > b"', [], 0),
        ("rm -rf ./build", [r"rm -rf \./build"], 0),
        ("npm install -g typescript", [], 1),
        ("rm -rf /", [], 10),
        ("'rm' -rf /", [], 10),
        ("rm -rf \\\n/", [], 10),
        (r"$'\162\155' -rf /", [], 10),
        (r"r\\m -rf /", [], 0),
        ("echo safe && sudo true", ["echo"], 3),
        ("echo safe && s'udo' true", [], 3),
        ("echo safe && sudo true", ["^echo", "^sudo"], 0),
        ("sudo true > output", ["sudo"], 3),
        ('sudo echo "a > b; c"', ["^sudo"], 0),
    ],
)
def test_tier_controls(command, allowlist, tier):
    assert CHECKER.check_command(command, TIERS, allowlist)["tier"] == tier


@pytest.mark.parametrize(
    ("escaped", "decoded"),
    [
        (r"\u0065", "e"),
        (r"\U0001F642", "🙂"),
        (r"\u65", "e"),
        (r"\uA\UA", "\n\n"),
        (r"\a\b\e\E\f\r\v", "\a\b\x1b\x1b\f\r\v"),
        (r"\U0010FFFF", "\U0010ffff"),
        (r"\uD800\U0000DFFF\U00110000", r"\uD800\U0000DFFF\U00110000"),
        (r"\uZZZZ", r"\uZZZZ"),
    ],
)
def test_ansi_escape_decoding(escaped, decoded):
    assert CHECKER._ANSI_ESCAPE.sub(CHECKER._decode_ansi_escape, escaped) == decoded


@pytest.mark.parametrize(
    "command",
    [
        "$'" + BS + "u0072" + BS + "u006d' -rf /",
        "$'" + BS + "U00000072m' -rf /",
    ],
)
def test_unicode_ansi_escape_blocks(command):
    assert BS + "u" in command or BS + "U" in command
    result = CHECKER.check_command(command, CHECKER.load_tiers(), [])
    assert result["action"] == "BLOCK"
    assert result["tier"] == 10


@pytest.mark.parametrize("command", ["echo $'été'", r"printf $'\uZZZZ'"])
def test_ansi_safe_commands(command):
    result = CHECKER.check_command(command, TIERS, [])
    assert result["tier"] == 0
    assert result["action"] == "ALLOW"
