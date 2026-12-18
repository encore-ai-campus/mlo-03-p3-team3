"""Validate the project skill pack from any working directory (Python 3.12+)."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILLS = ROOT / ".agents" / "skills"
EXPECTED = {
    "team-git-workflow", "team-jenkins", "api-developer", "team-incident",
    "team-db-migration", "frontend-design", "security-review", "repo-architecture",
}


def validate():
    guide = (ROOT / "docs/team-skills.md").read_text(encoding="utf-8")
    for name in sorted(EXPECTED):
        path = SKILLS / name / "SKILL.md"
        lines = path.read_text(encoding="utf-8").splitlines()
        if (len(lines) < 6 or lines[:2] != ["---", f"name: {name}"]
                or not lines[2].startswith("description: ") or lines[3] != "---"):
            raise ValueError(f"{name}: invalid header")
        description = json.loads(lines[2].removeprefix("description: "))
        if not isinstance(description, str) or not description.strip() or not any(lines[5:]):
            raise ValueError(f"{name}: missing content")
        if f"${name}" not in guide:
            raise ValueError(f"{name}: missing usage example")
    for item in ["frontend-design/LICENSE.txt", "security-review/LICENSE"]:
        if not (SKILLS / item).read_text(encoding="utf-8").strip():
            raise ValueError(f"{item}: empty license")
    print(f"PASS: {len(EXPECTED)} skill headers, bodies, guide entries and 2 licenses")


if __name__ == "__main__":
    validate()
