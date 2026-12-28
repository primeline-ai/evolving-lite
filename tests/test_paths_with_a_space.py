"""Every hook command must start from a plugin folder with a space in its path.

A Windows user name such as "Jane Doe" puts one there. Without quotes the shell
splits the path, the hook ends with "No such file" and nothing says so.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
HOOKS = json.loads((REPO / "hooks" / "hooks.json").read_text(encoding="utf-8"))["hooks"]
COMMANDS = [
    (event, hook["command"]) for event, groups in HOOKS.items() for group in groups for hook in group["hooks"]
]


def shell() -> str:
    """Git Bash on Windows: a bare `bash` there can be the WSL launcher."""
    if os.name == "nt":
        git = shutil.which("git")
        for parent in Path(git).resolve().parents if git else []:
            if (parent / "bin" / "bash.exe").exists():
                return str(parent / "bin" / "bash.exe")
    return shutil.which("bash") or "bash"


@pytest.fixture(scope="module")
def root(tmp_path_factory) -> Path:
    target = tmp_path_factory.mktemp("space") / "Jane Doe" / "my plugin"
    shutil.copytree(
        REPO, target,
        ignore=shutil.ignore_patterns(".git", "tests", "assets", "__pycache__", ".pytest_cache"),
    )
    return target


def test_there_are_commands_to_check():
    assert len(COMMANDS) >= 20


@pytest.mark.parametrize("event, command", COMMANDS)
def test_hook_starts_from_a_folder_with_a_space(root, event, command):
    env = {**os.environ, "CLAUDE_PLUGIN_ROOT": root.as_posix(), "EVOLVING_TMP": str(root.parent)}
    env.pop("CLAUDE_PLUGIN_DATA", None)
    payload = {"hook_event_name": event, "tool_name": "Read", "tool_input": {}, "prompt": "hello"}
    result = subprocess.run(
        [shell(), "-c", command], input=json.dumps(payload), capture_output=True,
        text=True, encoding="utf-8", errors="replace", env=env, cwd=root.parent, timeout=60,
    )
    assert "No such file" not in result.stderr and "can't open file" not in result.stderr, result.stderr
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("name", ["commands", "agents", "skills"])
def test_shell_lines_in_texts_quote_the_plugin_folder(name):
    """`git -C ${CLAUDE_PLUGIN_ROOT} fetch` splits in the same way."""
    bad = [
        f"{path.relative_to(REPO)}: {line.strip()}"
        for path in (REPO / name).rglob("*.md") for line in path.read_text(encoding="utf-8").splitlines()
        if any(f"{tool} ${{CLAUDE_PLUGIN_ROOT}}" in line for tool in ("git -C", "bash", "python3", "cat", "ls", "cd"))
    ]
    assert bad == []
