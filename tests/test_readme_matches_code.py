"""Compare README counts and names with the shipped plugin."""

import ast
import json
import re
import runpy
import sys
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
HOOK_SCRIPTS = ROOT / "hooks" / "scripts"
VERSION = r"([0-9]+(?:\.[0-9]+)+)"


def read(path):
    return (ROOT / path).read_text(encoding="utf-8")


def section(markdown, heading):
    match = re.search(
        rf"^#+[ \t]+{re.escape(heading)}[ \t]*$\n(.*?)(?=^#+[ \t]|\Z)",
        markdown,
        re.MULTILINE | re.DOTALL,
    )
    return match[1] if match else ""


def captures(pattern, text):
    return re.findall(pattern, text, re.MULTILINE)


def tier_checks(path, thresholds):
    source = path.read_text(encoding="utf-8")
    if path.suffix == ".sh":
        minimums = captures(
            r'^\s*if\s+\[\s+"\$\{?session_count\}?"\s+-lt\s+(\d+)\s+\]',
            source,
        )
        tiers = {minimum: tier for tier, minimum in thresholds.items()}
        return {tiers.get(int(minimum), f"{minimum}+ sessions") for minimum in minimums}

    return {
        ast.unparse(node.args[0]) if node.args else "<missing argument>"
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "is_tier_active"
    }


def recall_works_locally():
    with patch.object(sys, "path", sys.path.copy()), patch.dict(sys.modules):
        recall = runpy.run_path(str(HOOK_SCRIPTS / "thinking-recall.py"))
        summary = "amber lantern"
        return bool(recall["match_experiences"](set(summary.split()), [{"summary": summary}]))


def readme_drift():
    readme = read("README.md")
    drift = []

    def compare(claim, documented, shipped):
        if documented != shipped:
            drift.append(f"{claim}: documented {documented!r}, expected {shipped!r}")

    tree = section(readme, "What's Inside")
    commands = {path.stem for path in (ROOT / "commands").glob("*.md") if path.is_file()}
    agents = {path.stem for path in (ROOT / "agents").glob("*.md") if path.is_file()}
    skills = [path for path in (ROOT / "skills").iterdir() if path.is_dir()]
    hook_files = [
        path for path in HOOK_SCRIPTS.rglob("*")
        if path.is_file()
        and path.relative_to(HOOK_SCRIPTS).parts[0] != "lib"
        and "__pycache__" not in path.relative_to(HOOK_SCRIPTS).parts
        and path.suffix in {".py", ".sh"}
    ]
    for directory, files in (
        ("commands", commands), ("agents", agents), ("skills", skills), ("scripts", hook_files)
    ):
        prefix = r"^│[ \t]+" if directory == "scripts" else "^"
        counts = captures(rf"{prefix}[├└]── {directory}/\s+\((\d+)\)", tree)
        compare(f"{directory}/ count in README tree", list(map(int, counts)), [len(files)])

    command_cells = captures(r"^\|([^|]*)\|", section(readme, "Commands"))
    documented_commands = set(captures(r"`/([\w-]+)`", " ".join(command_cells)))
    compare("Commands table names", sorted(documented_commands), sorted(commands))

    agent_tree = re.search(r"^[├└]── agents/[^\n]*\n((?:│[^\n]*\n)*)", tree, re.MULTILINE)
    documented_agents = captures(r"^│\s+[├└]──\s+([\w-]+)", agent_tree[1] if agent_tree else "")
    compare("agents/ tree names", sorted(documented_agents), sorted(agents))

    registrations = json.loads(read("hooks/hooks.json"))["hooks"]
    hook_count = sum(len(matcher["hooks"]) for event in registrations.values() for matcher in event)
    claims = captures(r"\b(\d+)\s+(hook registrations|background hooks)\b", readme)
    if not claims:
        drift.append("README hook registration count is missing")
    for count, label in claims:
        compare(f"README {label}", int(count), hook_count)

    version = json.loads(read(".claude-plugin/plugin.json"))["version"]
    banner = rf"^[ \t]*Evolving Lite v{VERSION}\b"
    first_start = re.search(r"On first start\s*:\s*```[^\n]*\n(.*?)^```", readme, re.M | re.S)
    compare("README version badge", captures(rf"/badge/version-{VERSION}-", readme), [version])
    compare("README On first start banner", captures(banner, first_start[1] if first_start else ""), [version])
    compare("system-boot banner", captures(banner, read("skills/system-boot/SKILL.md")), [version])

    common = ast.parse(read("hooks/scripts/lib/common.py"))
    thresholds = next(
        ast.literal_eval(node.value)
        for node in common.body
        if isinstance(node, ast.Assign)
        and any(isinstance(target, ast.Name) and target.id == "TIER_THRESHOLDS" for target in node.targets)
    )
    scripts = {path.stem: path for path in hook_files}
    rows = captures(
        r"^\|\s*\**(\d+)\b[^|]*\|[^|]*\|([^|]*)\|",
        section(readme, "Tiered Activation"),
    )
    compare("Tiered Activation table tiers", sorted(int(tier) for tier, _ in rows), sorted(thresholds))
    for tier, cell in rows:
        names = set(captures(r"[\w-]+", cell)) & scripts.keys()
        if not names:
            drift.append(f"Tiered Activation tier {tier} lists no known hook")
        for name in cell.split(","):
            name = name.strip().strip("`")
            if re.fullmatch(r"[\w-]+", name) and name not in scripts:
                drift.append(f"Tiered Activation tier {tier} names missing hook {name}")
        for name in sorted(names):
            checks = {str(check) for check in tier_checks(scripts[name], thresholds)}
            documented = [] if tier == "1" else [tier]
            compare(f"Tiered Activation tier {tier} hook {name}", documented, sorted(checks))

    docs = [ROOT / "README.md"]
    for directory in ("skills", "commands"):
        docs.extend(sorted(path for path in (ROOT / directory).rglob("*.md") if path.is_file()))
    requirement = re.compile(
        r"\b(?:Kairn\s+(?:is\s+)?(?:an?\s+)?(?:required|prerequisite)"
        r"|(?:required|prerequisite)\s+Kairn|prerequisite\s*:\s*Kairn)\b",
        re.IGNORECASE,
    )
    required_by = []
    for path in docs:
        prose = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", read(path))
        if requirement.search(prose.replace("*", "").replace("`", "")):
            required_by.append(path.relative_to(ROOT))
    if required_by and recall_works_locally():
        for path in required_by:
            drift.append(f"{path} calls Kairn required even though recall supports local keyword matching")
    return drift


def test_readme_matches_code():
    drift = readme_drift()
    assert not drift, "\n" + "\n".join(drift)
