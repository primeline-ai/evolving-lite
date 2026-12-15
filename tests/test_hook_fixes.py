import importlib.util
import io
import json
import os
import subprocess
import sys
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from conftest import git_bash

ROOT = Path(os.environ.get("HOOK_FIXES_ROOT", Path(__file__).resolve().parents[1]))
HOOKS = ROOT / "hooks" / "scripts"


def load(path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def write_usage(path, tokens, model="claude-opus-5-5"):
    share = tokens // 3
    usage = dict(input_tokens=share, cache_read_input_tokens=share,
                 cache_creation_input_tokens=tokens - 2 * share)
    path.write_text(json.dumps(dict(type="assistant", message=dict(usage=usage, model=model))), encoding="utf-8")


def test_context_pct(tmp_path, monkeypatch):
    monkeypatch.delenv("EVOLVING_CONTEXT_WINDOW", raising=False)
    path = HOOKS / "lib" / "context_pct.py"
    assert path.is_file(), "context percentage helper is missing"
    monkeypatch.syspath_prepend(str(path.parent))
    pct = load(path).context_pct
    transcript = tmp_path / "transcript.jsonl"
    assert pct(transcript) == 0
    write_usage(transcript, 0)
    assert pct(transcript) == 0
    write_usage(transcript, 150000)
    assert pct(transcript) == 15
    monkeypatch.setenv("EVOLVING_CONTEXT_WINDOW", "200000")
    assert pct(transcript) == 75
    monkeypatch.setenv("EVOLVING_CONTEXT_WINDOW", "0")
    assert pct(transcript) == 15
    write_usage(transcript, 150000, "claude-haiku-5-5")
    assert pct(transcript) == 75
    with transcript.open("a", encoding="utf-8") as stream:
        entry = dict(type="assistant", message=dict(model="claude-opus-5-5"))
        stream.write("\n" + json.dumps(entry))
    assert pct(transcript) == 15
    monkeypatch.delenv("EVOLVING_CONTEXT_WINDOW")
    write_usage(transcript, 300000)
    assert pct(transcript) == 30


def test_context_warning(tmp_path, monkeypatch):
    session = uuid.uuid4().hex
    monkeypatch.setenv("EVOLVING_TMP", str(tmp_path))
    monkeypatch.setenv("EVOLVING_PYTHON", sys.executable)
    monkeypatch.setenv("CLAUDE_SESSION_ID", f"fallback-{session}")
    monkeypatch.delenv("EVOLVING_CONTEXT_WINDOW", raising=False)
    transcript = tmp_path / "transcript.jsonl"
    payload = json.dumps(dict(session_id=session, transcript_path=str(transcript)))

    def run_hook():
        result = subprocess.run(
            [git_bash(), str(HOOKS / "context-warning.sh")], input=payload,
            capture_output=True, text=True, check=True,
        )
        return json.loads(result.stdout)

    write_usage(transcript, 20000)
    assert run_hook() == {}
    write_usage(transcript, 190000)
    assert run_hook() == {}
    write_usage(transcript, 150000, "claude-haiku-5-5")
    assert "Context at 75%" in run_hook().get("systemMessage", "")
    assert (tmp_path / f"evolving-lite-ctx-warn-{session}.txt").is_file()
    assert run_hook() == {}
    (tmp_path / f"claude-context-pct-{session}.txt").write_text("93", encoding="utf-8")
    assert "AUTO-HANDOFF: Context at 93%" in run_hook().get("systemMessage", "")


def test_precompact_extract(tmp_path, monkeypatch):
    monkeypatch.setenv("EVOLVING_TMP", str(tmp_path))
    monkeypatch.syspath_prepend(str(HOOKS / "lib"))
    monkeypatch.delitem(sys.modules, "common", raising=False)
    hook = load(HOOKS / "precompact-extract.py")
    common = sys.modules["common"]
    experiences = tmp_path / "experiences"
    monkeypatch.setattr(common, "EXPERIENCES_DIR", experiences)
    monkeypatch.setattr(common, "ANALYTICS_DIR", tmp_path / "analytics")
    monkeypatch.setattr(common, "get_session_count", lambda: 10)
    transcript = tmp_path / "transcript.jsonl"

    def run_hook():
        payload = json.dumps(dict(transcript_path=str(transcript)))
        monkeypatch.setattr(sys, "stdin", io.StringIO(payload))
        with pytest.raises(SystemExit) as result:
            hook.main()
        assert result.value.code == 0
        return list(experiences.glob("exp-*.json"))

    transcript.write_text("", encoding="utf-8")
    assert run_hook() == []
    finding = "Fixed it: the root cause was a stale configuration cache after a settings change."
    entries = [
        dict(type="user", message=dict(content=finding)),
        dict(type="assistant", message=dict(content=[
            dict(type="thinking", thinking="Decision: discard this private reasoning."),
            dict(type="text", text="The configuration now reloads after settings changes."),
        ])),
    ]
    transcript.write_text("\n".join(map(json.dumps, entries)), encoding="utf-8")
    saved = [json.loads(path.read_text(encoding="utf-8")) for path in run_hook()]
    assert any("stale configuration cache" in entry["solution"] for entry in saved)
    assert all("private reasoning" not in entry["solution"] for entry in saved)


@pytest.fixture
def precompact_experiences(tmp_path, monkeypatch):
    monkeypatch.setenv("EVOLVING_TMP", str(tmp_path))
    monkeypatch.syspath_prepend(str(HOOKS / "lib"))
    monkeypatch.delitem(sys.modules, "common", raising=False)
    hook = load(HOOKS / "precompact-extract.py")
    common = sys.modules["common"]
    experiences = tmp_path / "experiences"
    monkeypatch.setattr(common, "EXPERIENCES_DIR", experiences)
    monkeypatch.setattr(common, "ANALYTICS_DIR", tmp_path / "analytics")
    monkeypatch.setattr(common, "get_session_count", lambda: 10)

    def run(entries):
        transcript = tmp_path / "transcript.jsonl"
        transcript.write_text("\n".join(map(json.dumps, entries)), encoding="utf-8")
        payload = json.dumps(dict(transcript_path=str(transcript)))
        monkeypatch.setattr(sys, "stdin", io.StringIO(payload))
        with pytest.raises(SystemExit) as result:
            hook.main()
        assert result.value.code == 0
        return [json.loads(path.read_text(encoding="utf-8"))
                for path in experiences.glob("exp-*.json")]

    return run


def test_precompact_ignores_client_blocks(precompact_experiences):
    entries = [
        dict(type="user", message=dict(content=(
            '<task-notification status="done">\n'
            "<summary>Task completed (exit code 0)</summary>\n"
            "</task-notification>"
        ))),
        dict(type="user", message=dict(content=(
            "<system-reminder>\n"
            "Fixed the bug because the root cause was a stale session cache.\n"
            "</system-reminder>"
        ))),
        dict(type="user", isMeta=True, message=dict(
            content="The bug was fixed by invalidating old session cache entries."
        )),
        dict(type="user", message=dict(
            content="<command-name>The bug was fixed by invalidating old session cache entries."
        )),
    ]
    assert precompact_experiences(entries) == []


def test_precompact_saves_whole_solution(precompact_experiences):
    sentence = (
        "The root cause was a stale cache key in the session loader, "
        "so I changed the key to include the version."
    )
    entries = [dict(type="assistant", message=dict(content=[
        dict(type="text", text=sentence),
    ]))]
    assert [entry["solution"] for entry in precompact_experiences(entries)] == [sentence]


def test_precompact_rejects_path_sentence(precompact_experiences):
    entries = [dict(type="user", message=dict(
        content="The bug was fixed by adding a guard in src/app/main.py."
    ))]
    assert precompact_experiences(entries) == []


def test_auto_archival(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(HOOKS / "lib"))
    hook = load(HOOKS / "auto-archival.py")
    experiences = tmp_path / "experiences"
    experiences.mkdir()
    archive = tmp_path / "archive"
    monkeypatch.setattr(hook, "EXPERIENCES_DIR", experiences)
    monkeypatch.setattr(hook, "ARCHIVE_DIR", archive)
    now = datetime.now()
    for name, days, uses, source in (
        ("stale", 200, 0, "auto"), ("used", 200, 3, "auto"),
        ("recent", 30, 0, "auto"), ("seeded", 200, 0, "prewarmed"),
    ):
        entry = dict(created=(now - timedelta(days=days)).isoformat(),
                     effective_relevance=60, access_count=uses, source=source)
        (experiences / f"exp-{name}.json").write_text(json.dumps(entry), encoding="utf-8")

    assert hook.archive_old_experiences() == 1
    archived = archive / "experiences" / "exp-stale.json"
    assert json.loads(archived.read_text(encoding="utf-8"))["effective_relevance"] == 60
    assert {path.stem for path in experiences.iterdir()} == {"exp-used", "exp-recent", "exp-seeded"}


def test_doctor_optional_kairn(monkeypatch):
    doctor = load(ROOT / "scripts" / "doctor.py")
    monkeypatch.setattr(doctor, "_run", lambda args: None)
    unavailable = doctor.kairn_pulse({"kairn_cli": True})
    board = {"security": {"status": doctor.GREEN}, "kairn-link": unavailable}
    assert unavailable["status"] == doctor.YELLOW
    assert unavailable["optional"] is True
    assert doctor.overall(board) == doctor.GREEN
    absent = doctor.kairn_pulse({"kairn_cli": False})
    assert absent["status"] == doctor.YELLOW
    assert absent["optional"] is True
    board["kairn-link"] = absent
    assert doctor.overall(board) == doctor.GREEN


def test_smoke_substrate_pending_marker():
    smoke = (ROOT / "scripts" / "dev" / "smoke-substrate.sh").read_text(encoding="utf-8")
    assert "/tmp/delegation-pending-" not in smoke


@pytest.mark.parametrize(("value", "expected"), [("72%", 72), ("72.5", 72), ("garbage", 15)])
def test_context_status_file(tmp_path, monkeypatch, capsys, value, expected):
    monkeypatch.delenv("EVOLVING_CONTEXT_WINDOW", raising=False)
    monkeypatch.syspath_prepend(str(HOOKS / "lib"))
    helper = load(HOOKS / "lib" / "context_pct.py")
    transcript = tmp_path / "transcript.jsonl"
    write_usage(transcript, 150000)
    (tmp_path / "claude-context-pct-session.txt").write_text(value, encoding="utf-8")
    payload = json.dumps(dict(session_id="session", transcript_path=str(transcript)))
    monkeypatch.setattr(sys, "stdin", io.StringIO(payload))
    helper.main("fallback", tmp_path, tmp_path)
    assert capsys.readouterr().out == f"session {expected}\n"


def test_precompact_unclosed_tags_finish_quickly(precompact_experiences):
    entries = [dict(type="user", message=dict(content="<br> hello " * 40000))]
    start = time.perf_counter()
    assert precompact_experiences(entries) == []
    elapsed = time.perf_counter() - start
    print(f"440 KB unclosed-tag extraction: {elapsed:.6f} seconds")
    assert elapsed < 1


def test_precompact_tag_span_and_nesting(monkeypatch):
    monkeypatch.syspath_prepend(str(HOOKS / "lib"))
    pattern = load(HOOKS / "precompact-extract.py").TAG_BLOCK
    assert pattern.fullmatch("<tag>" + "x" * 4000 + "</tag>")
    assert pattern.fullmatch("<tag>" + "x" * 4001 + "</tag>") is None
    assert pattern.fullmatch("<tag><tag>inner</tag></tag>") is None


def test_precompact_caps_each_message_part(precompact_experiences):
    hidden = "The bug was caused by a stale key in the session cache."
    visible = "The issue was a stale lock in the session loader."
    entries = [dict(type="assistant", message=dict(content=[
        dict(type="text", text="x" * 20000 + "\n" + hidden),
        dict(type="text", text=visible),
    ]))]
    assert [entry["solution"] for entry in precompact_experiences(entries)] == [visible]


def test_precompact_uses_newest_boundary(precompact_experiences):
    old = "The issue was a stale lock in the session loader."
    new = "The bug was caused by a stale key in the session cache."
    boundary = dict(type="system", subtype="compact_boundary")
    entries = [boundary, dict(type="user", message=dict(content=old)),
               boundary, dict(type="assistant", message=dict(content=new))]
    assert [entry["solution"] for entry in precompact_experiences(entries)] == [new]


def test_precompact_skips_compact_summary(precompact_experiences):
    entries = [dict(type="user", isCompactSummary=True, message=dict(
        content="The problem was a stale reference to the cached settings."
    ))]
    assert precompact_experiences(entries) == []


def test_precompact_picks_newest(precompact_experiences):
    subjects = ("session", "settings", "transcript", "configuration", "lookup", "status")
    sentences = [f"The root cause was a stale {subject} cache entry." for subject in subjects]
    entries = [dict(type="assistant", message=dict(content=" ".join(sentences)))]
    saved = precompact_experiences(entries)
    assert {entry["solution"] for entry in saved} == set(sentences[1:])
    assert precompact_experiences(entries) == saved


def test_precompact_repeat_run_creates_no_files(precompact_experiences):
    sentence = "The root cause was a stale cache key in the session loader."
    entries = [dict(type="assistant", message=dict(content=sentence))]
    saved = precompact_experiences(entries)
    assert [entry["solution"] for entry in saved] == [sentence]
    assert precompact_experiences(entries) == saved


@pytest.mark.parametrize("sentence", [
    "Let me fix the failing test in the parser module now.",
    "I will use the Read tool to look at the config loader.",
    "I never said that was the only approach available here.",
    "Checking whether the root cause was a stale cache key.",
])
def test_precompact_rejects_narration(precompact_experiences, sentence):
    entries = [dict(type="assistant", message=dict(content=sentence))]
    assert precompact_experiences(entries) == []


def test_precompact_saves_decision_with_reason(precompact_experiences):
    sentence = "I decided to keep the cache because the reload costs two seconds per call."
    narration = "I will use the Read tool to look at the config loader."
    entries = [dict(type="assistant", message=dict(content=f"{narration} {sentence}"))]
    assert [(entry["type"], entry["solution"])
            for entry in precompact_experiences(entries)] == [("decision", sentence)]


@pytest.mark.parametrize(("created", "protected"), [
    ("2026-01-01T10:00:00-05:00", {}),
    ("2000-01-01T10:00:00Z", {"source": "correction-detector"}),
    ("2000-01-01T10:00:00Z", {"type": "correction"}),
    ("2000-01-01T10:00:00Z", {"type": "preference"}),
])
def test_archival_continues_and_preserves_corrections(tmp_path, monkeypatch, created, protected):
    monkeypatch.syspath_prepend(str(HOOKS / "lib"))
    hook = load(HOOKS / "auto-archival.py")
    paths = [tmp_path / name for name in ("exp-first.json", "exp-later.json")]
    monkeypatch.setattr(hook, "EXPERIENCES_DIR", tmp_path)
    monkeypatch.setattr(hook, "ARCHIVE_DIR", tmp_path / "archive")
    monkeypatch.setattr(Path, "glob", lambda path, pattern: iter(paths))
    monkeypatch.setattr(hook, "datetime", type("FixedDatetime", (datetime,), {
        "now": staticmethod(lambda: datetime(2027, 1, 1)),
    }))
    paths[0].write_text(json.dumps(dict(created=created, **protected)), encoding="utf-8")
    paths[1].write_text(json.dumps(dict(created="2000-01-01")), encoding="utf-8")
    assert hook.archive_old_experiences() == (1 if protected else 2)
    assert paths[0].exists() == bool(protected)
    assert (hook.ARCHIVE_DIR / "experiences" / paths[1].name).is_file()


def test_context_warning_accepts_crlf_from_python(tmp_path, monkeypatch):
    """On Windows, Python writes \r\n; the hook must still read the percentage."""
    if os.name == "nt":
        pytest.skip("the fake interpreter below is a POSIX shell script")
    fake = tmp_path / "fake-python"
    fake.write_text("#!/bin/sh\nprintf 'sid-crlf 75\\r\\n'\n", encoding="utf-8")
    fake.chmod(0o755)
    monkeypatch.setenv("EVOLVING_TMP", str(tmp_path))
    monkeypatch.setenv("EVOLVING_PYTHON", str(fake))
    result = subprocess.run(
        [git_bash(), str(HOOKS / "context-warning.sh")], input="{}",
        capture_output=True, text=True, check=True,
    )
    assert "Context at 75%." in json.loads(result.stdout).get("systemMessage", "")
