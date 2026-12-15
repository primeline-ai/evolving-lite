import json
import os
import subprocess
import sys
from pathlib import Path


PLUGIN_ROOT = Path(__file__).resolve().parents[1]
HOOK = PLUGIN_ROOT / "hooks" / "scripts" / "forced-verify-stop-gate.py"
LEDGER = Path("_ledgers") / "stop-gate-observations.jsonl"
CLAIM = "The change is done and shipped."
STOP_PAYLOAD = {"last_assistant_message": CLAIM}


def run_hook(tmp_path, payload, **switches):
    env = {
        "HOME": str(tmp_path),
        "CLAUDE_PLUGIN_ROOT": str(tmp_path),
        "PYTHONPATH": str(PLUGIN_ROOT),
        **switches,
    }
    # Windows Python 3.10 needs SYSTEMROOT to initialize hash randomization.
    if "SYSTEMROOT" in os.environ:
        env["SYSTEMROOT"] = os.environ["SYSTEMROOT"]
    return subprocess.run(
        [sys.executable, "-B", str(HOOK)],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        cwd=tmp_path,
        env=env,
        timeout=10,
    )


def assert_observation(tmp_path, mode):
    ledger = tmp_path / LEDGER
    assert ledger.is_file()
    row, = map(json.loads, ledger.read_text(encoding="utf-8").splitlines())
    assert row["mode"] == mode
    assert row["claim_excerpt"] == CLAIM


def test_stop_field_blocks_with_opt_in(tmp_path):
    result = run_hook(
        tmp_path, STOP_PAYLOAD, STOP_GATE_MODE="enforce", STOP_GATE_ENFORCE_NARROWED="1"
    )
    assert result.returncode == 0, result.stderr
    output = json.loads(result.stdout)
    reason = output["reason"]
    assert isinstance(reason, str) and reason.strip()
    assert output == {"decision": "block", "reason": reason}
    assert result.stderr == reason + "\n"


def test_stop_field_would_block_without_opt_in(tmp_path):
    result = run_hook(tmp_path, STOP_PAYLOAD, STOP_GATE_MODE="enforce")
    assert result.returncode == 0, result.stderr
    assert_observation(tmp_path, "would-block")


def test_stop_field_observed_in_interactive_session(tmp_path):
    result = run_hook(tmp_path, STOP_PAYLOAD, STOP_GATE_ENFORCE_NARROWED="1")
    assert result.returncode == 0, result.stderr
    assert_observation(tmp_path, "observe")


def test_legacy_message_content_is_observed(tmp_path):
    payload = {"message": {"content": [{"type": "text", "text": CLAIM}]}}
    result = run_hook(tmp_path, payload)
    assert result.returncode == 0, result.stderr
    assert_observation(tmp_path, "observe")


def test_off_disables_stop_gate(tmp_path):
    result = run_hook(
        tmp_path, STOP_PAYLOAD, STOP_GATE_MODE="off", STOP_GATE_ENFORCE_NARROWED="1"
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == result.stderr == ""
    assert not list(tmp_path.iterdir())


def test_stop_hook_active_never_blocks_twice(tmp_path):
    payload = {**STOP_PAYLOAD, "stop_hook_active": True}
    result = run_hook(
        tmp_path, payload, STOP_GATE_MODE="enforce", STOP_GATE_ENFORCE_NARROWED="1"
    )
    assert result.returncode == 0, result.stderr
    assert "block" not in result.stdout
    assert_observation(tmp_path, "would-block")
