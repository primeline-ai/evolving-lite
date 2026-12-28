"""User data must survive a plugin update.

A plugin installed from a marketplace lives in
`<config>/plugins/cache/<marketplace>/<plugin>/<version>/`. That folder is
replaced on every update, and Claude Code removes the old one later. Data that
has to stay belongs in `CLAUDE_PLUGIN_DATA`.

These tests run the real hook entry points from hooks/hooks.json, not the
helper on its own: a helper that works and is never called would lose the data
just the same.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import git_bash

REPO = Path(__file__).resolve().parents[1]
CORRECTION = "You keep forgetting to check tsconfig first"


def _install(target: Path) -> Path:
    shutil.copytree(
        REPO,
        target,
        ignore=shutil.ignore_patterns(
            ".git", "assets", "docs", "tests", "_runtime", "_ledgers", "__pycache__",
            "exp-2*.json", ".session-count", ".doctor-bootstrapped", "*.jsonl",
        ),
    )
    return target


@pytest.fixture
def world(tmp_path):
    class World:
        cache = tmp_path / "plugins" / "cache" / "market" / "evolving-lite"
        data = tmp_path / "plugins" / "data" / "evolving-lite-market"

        def version(self, name: str) -> Path:
            return _install(self.cache / name)

        def env(self, root: Path) -> dict:
            env = dict(os.environ)
            env.pop("EVOLVING_TMP", None)
            env.update(
                CLAUDE_PLUGIN_ROOT=str(root),
                CLAUDE_PLUGIN_DATA=str(self.data),
                EVOLVING_PYTHON=sys.executable,
                PYTHONUTF8="1",
            )
            return env

        def start(self, root: Path, session: str):
            env = self.env(root)
            env["CLAUDE_SESSION_ID"] = session
            return subprocess.run(
                [git_bash(), str(root / "hooks" / "scripts" / "health-sentinel.sh")],
                input="{}", text=True, encoding="utf-8", capture_output=True, env=env, timeout=60,
            )

        def correct_args(self, root: Path) -> list:
            return [
                git_bash(),
                str(root / "hooks" / "scripts" / "run-py.sh"),
                str(root / "hooks" / "scripts" / "correction-detector.py"),
            ]

        def correct(self, root: Path, text: str = CORRECTION):
            return subprocess.run(
                self.correct_args(root), input=json.dumps({"prompt": text}), text=True,
                encoding="utf-8", capture_output=True, env=self.env(root), timeout=60,
            )

    return World()


def _stored(root: Path) -> list:
    folder = root / "_memory" / "experiences"
    return sorted(p for p in folder.glob("exp-*.json"))


def _same_place(a: Path, b: Path) -> bool:
    return os.path.realpath(a) == os.path.realpath(b)


def test_correction_and_session_count_survive_an_update(world):
    old = world.version("1.1.0")
    for n in range(4):
        result = world.start(old, f"s{n}")
        assert result.returncode == 0, result.stderr
    assert "CORRECTION DETECTED" in world.correct(old).stdout
    assert len(_stored(old)) == 1

    new = world.version("1.1.1")
    banner = json.loads(world.start(new, "after-update").stdout.strip().splitlines()[-1])
    assert "Session 5 " in banner["systemMessage"]
    assert len(_stored(new)) == 1
    assert CORRECTION in _stored(new)[0].read_text(encoding="utf-8")


def test_a_python_hook_alone_also_keeps_the_data(world):
    """SessionStart hooks run in parallel, so any hook may be the first one."""
    old = world.version("1.1.0")
    (old / "_memory" / ".session-count").write_text("5", encoding="utf-8")
    assert "CORRECTION DETECTED" in world.correct(old).stdout
    new = world.version("1.1.1")
    assert "CORRECTION DETECTED" in world.correct(new, "You keep forgetting to run the linter").stdout
    assert len(_stored(new)) == 2


def test_removing_the_old_version_keeps_the_data(world):
    old = world.version("1.1.0")
    (old / "_memory" / ".session-count").write_text("5", encoding="utf-8")
    world.correct(old)
    shutil.rmtree(old)
    new = world.version("1.1.1")
    world.start(new, "x")
    assert len(_stored(new)) == 1


def test_files_from_before_the_link_are_kept(world):
    root = world.version("1.1.0")
    (root / "_memory" / ".session-count").write_text("7", encoding="utf-8")
    early = root / "_memory" / "experiences" / "exp-20260101-000000.json"
    early.write_text('{"id": "early"}', encoding="utf-8")
    world.start(root, "x")
    assert _same_place(root / "_memory", world.data / "_memory")
    assert early.read_text(encoding="utf-8") == '{"id": "early"}'
    assert (world.data / "_memory" / ".session-count").read_text(encoding="utf-8").strip() == "8"


def test_same_name_with_other_content_keeps_both(world):
    old = world.version("1.1.0")
    world.start(old, "x")
    name = "exp-20260101-000000.json"
    (old / "_memory" / "experiences" / name).write_text('{"id": "one"}', encoding="utf-8")
    new = world.version("1.1.1")
    (new / "_memory" / "experiences" / name).write_text('{"id": "two"}', encoding="utf-8")
    world.start(new, "y")
    texts = {p.read_text(encoding="utf-8") for p in _stored(new)}
    assert texts == {'{"id": "one"}', '{"id": "two"}'}


def test_shipped_files_new_edited_and_deleted(world):
    old = world.version("1.1.0")
    world.start(old, "x")
    seeds = old / "_memory" / "experiences" / "_prewarmed"
    (seeds / "exp-pw-001.json").unlink()
    allow = old / "_memory" / "security" / "allowlist.json"
    allow.write_text('{"mine": true}', encoding="utf-8")

    new = world.version("1.1.1")
    (new / "_memory" / "experiences" / "_prewarmed" / "exp-pw-999.json").write_text("{}", encoding="utf-8")
    world.start(new, "y")
    seeds = new / "_memory" / "experiences" / "_prewarmed"
    assert (seeds / "exp-pw-999.json").exists(), "a new shipped file must arrive"
    assert not (seeds / "exp-pw-001.json").exists(), "a deleted shipped file must stay deleted"
    assert json.loads((new / "_memory" / "security" / "allowlist.json").read_text(encoding="utf-8")) == {"mine": True}


def test_git_clone_install_is_not_touched(world, tmp_path):
    clone = _install(tmp_path / "skills" / "evolving-lite")
    (clone / "_memory" / ".session-count").write_text("5", encoding="utf-8")
    world.start(clone, "x")
    assert "CORRECTION DETECTED" in world.correct(clone).stdout
    assert _same_place(clone / "_memory", clone.resolve() / "_memory")
    assert not (world.data / "_memory").exists()
    assert len(_stored(clone)) == 1


def test_parallel_first_start_loses_nothing(world):
    old = world.version("1.1.0")
    (old / "_memory" / ".session-count").write_text("5", encoding="utf-8")
    world.correct(old)
    new = world.version("1.1.1")
    running = []
    for n in range(8):
        process = subprocess.Popen(
            world.correct_args(new), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, env=world.env(new),
        )
        process.stdin.write(json.dumps({"prompt": f"{CORRECTION} number {n}"}).encode())
        process.stdin.close()
        running.append(process)
    for process in running:
        process.stdout.read()
        process.stderr.read()
        assert process.wait(timeout=60) == 0
    assert _same_place(new / "_memory", world.data / "_memory")
    assert len(_stored(new)) == 9


def test_unusable_data_folder_does_not_stop_the_hooks(world):
    root = world.version("1.1.0")
    (root / "_memory" / ".session-count").write_text("5", encoding="utf-8")
    world.data.parent.mkdir(parents=True)
    world.data.write_text("a file where the folder should be", encoding="utf-8")
    assert world.start(root, "x").returncode == 0
    assert "CORRECTION DETECTED" in world.correct(root).stdout
    assert len(_stored(root)) == 1
    assert (root / "_memory" / "security" / "allowlist.json").exists()


@pytest.mark.parametrize("recreated", [False, True])
def test_a_killed_run_is_repaired(world, recreated):
    """Killed after the rename. Another hook may have made a new _memory since."""
    old = world.version("1.1.0")
    (old / "_memory" / ".session-count").write_text("5", encoding="utf-8")
    world.correct(old)

    new = world.version("1.1.1")
    (new / "_memory" / "experiences" / "exp-20260101-000000.json").write_text('{"id": "a"}', encoding="utf-8")
    (new / "_memory").rename(new / "_memory.before-link")
    if recreated:
        (new / "_memory" / "experiences").mkdir(parents=True)
        (new / "_memory" / "experiences" / "exp-20260102-000000.json").write_text('{"id": "b"}', encoding="utf-8")
        (new / "_memory" / ".session-count").write_text("1", encoding="utf-8")
    world.start(new, "x")

    assert _same_place(new / "_memory", world.data / "_memory")
    assert len(_stored(new)) == (3 if recreated else 2)
    assert (new / "_memory" / ".session-count").read_text(encoding="utf-8").strip() == "6"


def test_the_moved_folder_is_never_deleted(world):
    """Nothing the user had is removed, so a bug in the move can not lose it."""
    root = world.version("1.1.0")
    early = root / "_memory" / "projects" / "early.json"
    early.write_text("{}", encoding="utf-8")
    world.start(root, "x")
    assert (root / "_memory.before-link" / "projects" / "early.json").exists()


@pytest.mark.skipif(os.name == "nt", reason="a junction always holds a full path")
def test_a_moved_config_folder_keeps_working(world, tmp_path):
    root = world.version("1.1.0")
    (root / "_memory" / ".session-count").write_text("5", encoding="utf-8")
    world.correct(root)
    moved = tmp_path / "elsewhere"
    (tmp_path / "plugins").rename(moved)
    assert len(_stored(moved / "cache" / "market" / "evolving-lite" / "1.1.0")) == 1


def test_a_link_to_the_wrong_place_is_made_again(world):
    root = world.version("1.1.0")
    (root / "_memory" / ".session-count").write_text("5", encoding="utf-8")
    world.correct(root)
    moved = world.data.with_name("evolving-lite-renamed")
    world.data.rename(moved)
    world.data = moved
    world.correct(root, "You keep forgetting to run the linter")
    assert _same_place(root / "_memory", moved / "_memory")
    assert len(_stored(root)) == 2


def test_an_emptied_data_folder_gets_the_shipped_files_again(world):
    root = world.version("1.1.0")
    world.start(root, "x")
    shutil.rmtree(world.data)
    world.start(root, "y")
    assert len(list((root / "_memory" / "experiences" / "_prewarmed").glob("exp-pw-*.json"))) == 20
    assert (root / "_memory" / "security" / "allowlist.json").exists()


def test_a_corrected_shipped_file_arrives_when_the_user_did_not_change_it(world):
    old = world.version("1.1.0")
    world.start(old, "x")
    new = world.version("1.1.1")
    seed = new / "_memory" / "experiences" / "_prewarmed" / "exp-pw-001.json"
    seed.write_text('{"id": "corrected"}', encoding="utf-8")
    world.start(new, "y")
    assert seed.read_text(encoding="utf-8") == '{"id": "corrected"}'


@pytest.mark.skipif(os.name == "nt", reason="making a link needs admin rights there")
def test_a_link_inside_the_memory_does_not_stop_the_move(world, tmp_path):
    root = world.version("1.1.0")
    (tmp_path / "notes").mkdir()
    (tmp_path / "notes" / "a.md").write_text("mine", encoding="utf-8")
    (root / "_memory" / "projects" / "notes").symlink_to(tmp_path / "notes", target_is_directory=True)
    world.start(root, "x")
    assert _same_place(root / "_memory", world.data / "_memory")
    assert (root / "_memory" / "projects" / "notes" / "a.md").read_text(encoding="utf-8") == "mine"


def test_the_first_start_check_runs_again_for_a_new_version(world):
    old = world.version("1.1.0")
    world.start(old, "x")
    marker = old / "_memory" / ".doctor-bootstrapped"
    marker.write_text("done", encoding="utf-8")
    world.start(old, "x2")
    assert marker.exists(), "not for the same version"
    new = world.version("1.1.1")
    world.start(new, "y")
    assert not (new / "_memory" / ".doctor-bootstrapped").exists()


def test_a_linked_install_does_not_start_the_helper_again(world):
    """Hooks run on every tool call, so the normal case may cost file checks only."""
    root = world.version("1.1.0")
    world.start(root, "x")
    called = root / "helper-was-called"
    helper = root / "hooks" / "scripts" / "lib" / "link_data.py"
    helper.write_text(f"open({str(called)!r}, 'w').close()\n", encoding="utf-8")
    world.start(root, "y")
    world.correct(root)
    assert not called.exists()
    (root / ".data-home").unlink()
    world.correct(root)
    assert called.exists(), "without the marker the helper has to run"


def test_a_link_that_a_copy_turned_into_a_folder_is_repaired(world):
    """Some copy tools follow links. The copy then has a real _memory again."""
    root = world.version("1.1.0")
    (root / "_memory" / ".session-count").write_text("5", encoding="utf-8")
    world.correct(root)
    copied = root.parent / "copied"
    shutil.copytree(root / "_memory", copied)
    if os.name == "nt":
        os.rmdir(root / "_memory")
    else:
        (root / "_memory").unlink()
    copied.rename(root / "_memory")
    world.correct(root, "You keep forgetting to run the linter")
    assert _same_place(root / "_memory", world.data / "_memory")
    assert len(_stored(root)) == 2
