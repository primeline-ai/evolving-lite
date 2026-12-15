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
TIERS = json.loads((ROOT / "hooks" / "security-tiers.json").read_text(encoding="utf-8"))["tiers"]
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


@pytest.mark.parametrize("command", [
    "doas -a style rm -r -f /etc",
    "xargs -J % rm -r -f /etc",
    "xargs -R 1 rm -r -f /etc",
    "xargs -S 255 rm -r -f /etc",
    "sudo -iu root rm -r -f /etc",
    "sudo --unknown-flag value rm -r -f /etc",
    "timeout --foreground -s TERM 5 rm -r -f /etc",
    "nohup nice -n 5 timeout 9 rm -r -f /etc",
])
def test_unknown_or_clustered_wrapper_options_fail_closed(command):
    result = CHECKER.check_command(command, TIERS, [])
    assert result["action"] == "BLOCK", command
    assert result["tier"] == 10, command


@pytest.mark.parametrize("command", [
    "sudo apt install mkfs-tools",
    "sudo -u alice ls /etc",
    "xargs -J % cp % /tmp/out",
    "timeout 5 grep -r rm /etc",
    "doas -u root systemctl restart nginx",
    "sudo -iu root whoami",
])
def test_wrapper_fail_closed_does_not_overblock(command):
    result = CHECKER.check_command(command, TIERS, [])
    assert result["tier"] != 10, command


@pytest.mark.parametrize("command", [
    "rm --rec --no-preserve-root / --",
    "rm --r -f /etc",
    "rm --recur --force ~",
    "rm --recursive=x /etc",
])
def test_rm_long_option_abbreviations_block(command):
    result = CHECKER.check_command(command, TIERS, [])
    assert result["action"] == "BLOCK", command
    assert result["tier"] == 10, command


def test_rm_other_long_options_stay_non_recursive():
    result = CHECKER.check_command("rm --force /etc/hosts.bak", TIERS, [])
    assert result["tier"] != 10


@pytest.mark.parametrize("command", [
    "find -Dtree / -delete",
    "find -Dexec,search / -delete",
    "find -O3 -L / -delete",
])
def test_find_attached_debug_option_keeps_root_start_path(command):
    result = CHECKER.check_command(command, TIERS, [])
    assert result["action"] == "BLOCK", command
    assert result["tier"] == 10, command


@pytest.mark.parametrize("command", [
    "if true; then rm -r -f /etc; fi",
    "for i in 1; do rm -r -f /etc; done",
    "while true; do rm -r -f /etc; done",
    "{ rm -r -f /etc; }",
    "( rm -r -f /etc )",
    "(rm -r -f /etc)",
    "! rm -r -f /etc",
    "if false; then :; else rm -r -f /etc; fi",
    "setsid rm -r -f ~ /tmp/cache",
    "time rm -r -f /etc",
])
def test_shell_keywords_and_setsid_do_not_hide_the_command(command):
    result = CHECKER.check_command(command, TIERS, [])
    assert result["action"] == "BLOCK", command
    assert result["tier"] == 10, command


@pytest.mark.parametrize("command", [
    "if [ -d build ]; then rm -r build; fi",
    "for f in *.log; do gzip $f; done",
    "( cd src && make )",
    "{ echo start; make; }",
    "setsid python3 server.py",
])
def test_shell_keywords_ordinary_commands_stay_below_tier_10(command):
    result = CHECKER.check_command(command, TIERS, [])
    assert result["tier"] != 10, command


@pytest.mark.parametrize("command", [
    "find / -exec unlink {} " + SEMI,
    "find ~ -exec shred -u {} +",
    "find / -exec truncate -s 0 {} +",
    "find ~ -type d -exec rmdir {} +",
    "find $HOME -exec /usr/bin/unlink {} +",
])
def test_find_destroying_programs_on_root_or_home_block(command):
    result = CHECKER.check_command(command, TIERS, [])
    assert result["action"] == "BLOCK", command
    assert result["tier"] == 10, command


@pytest.mark.parametrize("command", [
    "find ~root -delete",
    "find ~alice/ -exec rm {} +",
    "find ~alice/* -delete",
])
def test_find_tilde_user_home_blocks(command):
    result = CHECKER.check_command(command, TIERS, [])
    assert result["action"] == "BLOCK", command
    assert result["tier"] == 10, command


@pytest.mark.parametrize("command", [
    "find ~/project -name '*.pyc' -delete",
    "find ~alice/project -name x -exec rm {} +",
    "find . -exec truncate -s 0 {} +",
    "find / -name '*.log' -exec cat {} +",
])
def test_find_deeper_home_paths_stay_below_tier_10(command):
    result = CHECKER.check_command(command, TIERS, [])
    assert result["tier"] != 10, command


@pytest.mark.parametrize("command", [
    "{r,}m {-r,-v} ~",
    "{r,x}m -r -f /etc",
    "{ {r,}m -r -f /etc; }",
])
def test_brace_expansion_on_the_program_word_still_blocks(command):
    result = CHECKER.check_command(command, TIERS, [])
    assert result["action"] == "BLOCK", command
    assert result["tier"] == 10, command


@pytest.mark.parametrize("command", [
    "find ~ -maxdepth 1 -type f -name '.myapp.log' -exec truncate -s +1 -- {} +",
    "find ~ -name '*.img' -exec truncate --size=>1G {} +",
])
def test_find_truncate_that_only_grows_stays_below_tier_10(command):
    result = CHECKER.check_command(command, TIERS, [])
    assert result["tier"] != 10, command


@pytest.mark.parametrize("command", [
    "find ~ -exec truncate -s 0 {} +",
    "find / -exec truncate --size=0 {} +",
    "find ~ -exec truncate -s0 {} +",
    "find ~ -exec truncate -s -100 {} +",
])
def test_find_truncate_that_shrinks_blocks(command):
    result = CHECKER.check_command(command, TIERS, [])
    assert result["action"] == "BLOCK", command
    assert result["tier"] == 10, command


@pytest.mark.parametrize("command", [
    "find ~ -exec truncate -s 1 {} +",
    "find ~ -exec truncate --size=100 {} +",
    "find ~ -exec truncate --size 4K {} +",
    "find ~ -exec truncate -r /etc/hosts {} +",
    "find ~ -exec truncate --reference=/etc/hosts {} +",
    "find ~ -exec truncate --si=0 {} +",
    "find ~ -exec truncate -s +1 -s 0 {} +",
    "find ~ -exec truncate --unknown -s +1 {} +",
    "find ~ -exec truncate -cs1 {} +",
    "find ~ -exec truncate --siz 1 {} +",
])
def test_find_truncate_absolute_reference_or_unknown_blocks(command):
    result = CHECKER.check_command(command, TIERS, [])
    assert result["action"] == "BLOCK", command
    assert result["tier"] == 10, command


@pytest.mark.parametrize("command", [
    "find ~ -exec truncate -c -s +1 {} +",
    "find ~ -exec truncate --no-create --size=%4K {} +",
    "find ~ -exec truncate -o -s >1 {} +",
])
def test_find_truncate_only_growing_with_harmless_options_stays_below_tier_10(command):
    result = CHECKER.check_command(command, TIERS, [])
    assert result["tier"] != 10, command
