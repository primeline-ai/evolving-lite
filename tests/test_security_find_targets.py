"""find start paths are the targets of -exec/-ok commands; leading slashes never hide a path."""

import importlib.util
import json
import os
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
HOOK = Path(os.environ.get(
    "SECURITY_TIER_TEST_HOOK", ROOT / "hooks" / "scripts" / "security-tier-check.py"
))
SPEC = importlib.util.spec_from_file_location("security_tier_check_find_targets", HOOK)
CHECKER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CHECKER)
TIERS = json.loads((ROOT / "hooks" / "security-tiers.json").read_text())["tiers"]
SEMI = chr(92) + ";"


@pytest.mark.parametrize("command", [
    "find / -exec rm -rf {} " + SEMI,
    "find / -exec rm -rf {} +",
    "find ~ -exec rm {} +",
    "find $HOME -execdir rm -r {} +",
    "find / -ok rm {} " + SEMI,
    "find ~/ -okdir rm -f {} +",
    "find -L / -exec /bin/rm {} +",
    "find // -exec rm {} +",
    "find / -name '*.log' -exec rm {} +",
])
def test_find_exec_rm_on_root_or_home_blocks(command):
    result = CHECKER.check_command(command, TIERS, [])
    assert result["action"] == "BLOCK", command
    assert result["tier"] == 10, command


@pytest.mark.parametrize("command", [
    "dd if=/dev/zero of=//dev/disk0",
    "shred //dev/disk0",
    "find // -delete",
    "rm -rf //home",
    "rm -rf //",
])
def test_leading_double_slash_blocks(command):
    result = CHECKER.check_command(command, TIERS, [])
    assert result["action"] == "BLOCK", command
    assert result["tier"] == 10, command


@pytest.mark.parametrize("command", [
    "find . -exec rm {} +",
    "find /home/alice/project -name x -exec rm {} +",
    "find /tmp/build -exec rm -rf {} +",
    "find / -name '*.log' -print",
    "find / -exec grep foo {} +",
    "find ~ -name '*.md' -exec cat {} +",
    "dd if=/dev/zero of=./disk.img bs=1m count=1",
])
def test_find_and_dd_non_catastrophic_stay_below_tier_10(command):
    result = CHECKER.check_command(command, TIERS, [])
    assert result["tier"] != 10, command


@pytest.mark.parametrize("command", [
    "timeout 5 rm -r -f /etc",
    "timeout -s KILL 5 rm -r -f /etc",
    "timeout --kill-after=2 5 rm -r -f /etc",
    "doas rm -r -f /etc",
    "doas -u root rm -r -f /etc",
    "xargs rm -r -f /etc",
    "xargs -n 1 rm -r -f /etc",
    "stdbuf -o0 rm -r -f /etc",
    "stdbuf -o 0 rm -r -f /etc",
    "ionice -c3 rm -r -f /etc",
    "ionice -c 3 rm -r -f /etc",
    "caffeinate -i rm -r -f /etc",
    "timeout 5 find / -delete",
])
def test_more_wrappers_reach_the_structural_check(command):
    result = CHECKER.check_command(command, TIERS, [])
    assert result["action"] == "BLOCK", command
    assert result["tier"] == 10, command


@pytest.mark.parametrize("command", [
    "timeout 5 pytest -q",
    "xargs -n 1 echo",
    "stdbuf -oL tail -f log.txt",
])
def test_wrappers_with_harmless_commands_stay_allowed(command):
    result = CHECKER.check_command(command, TIERS, [])
    assert result["tier"] != 10, command
