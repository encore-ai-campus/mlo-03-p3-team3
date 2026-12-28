"""배포 PR 라벨 검사와 다음 릴리스 버전 계산 (Python 3.12+, 표준 라이브러리만 사용).

    python scripts/release_version.py check --head develop --labels '["deploy: backend", ...]'
    python scripts/release_version.py check --labels '[...]' --tags "v0.1.0 v0.1.1" --readme README.md
    python scripts/release_version.py next --labels '[...]' --tags "v0.1.0 v0.1.1"

규칙은 docs/development-guide.md의 'GitHub 라벨'과 같다.
"""

import argparse
import json
import re
import sys
from pathlib import Path

TARGETS = {"deploy: backend", "deploy: frontend"}
SLOTS = {"deploy: blue", "deploy: green"}
BUMPS = {"release: major": "major", "release: minor": "minor", "release: patch": "patch"}
TAG = re.compile(r"^v(\d+)\.(\d+)\.(\d+)$")
README = re.compile(r"^> \[(v[\d.]+)\]\(\S+/releases/tag/(v[\d.]+)\) 기준 · \d{4}-\d{2}-\d{2}$", re.MULTILINE)


def check_labels(labels: list[str], head: str) -> list[str]:
    """develop → main 배포 PR의 라벨 오류 목록을 돌려준다. 빈 목록이면 통과."""
    found = set(labels)
    errors = []
    if head != "develop":
        errors.append(f"main 대상 PR은 develop에서만 올립니다(현재 출발 브랜치: {head}).")
    bumps = found & BUMPS.keys()
    if len(bumps) != 1:
        errors.append("release: major·minor·patch 중 정확히 하나를 붙입니다.")
    targets, slots = found & TARGETS, found & SLOTS
    if targets and len(slots) != 1:
        errors.append(
            "deploy: backend·frontend가 있으면 deploy: blue·green 중 정확히 하나를 붙입니다."
        )
    if slots and not targets:
        errors.append("deploy: blue·green은 deploy: backend·frontend와 함께 씁니다.")
    return errors


def next_version(tags: list[str], labels: list[str]) -> str:
    """기존 vX.Y.Z 태그 중 가장 높은 버전에서 release 라벨만큼 올린다. 태그가 없으면 v0.0.0 기준."""
    versions = [tuple(map(int, m.groups())) for t in tags if (m := TAG.match(t.strip()))]
    major, minor, patch = max(versions, default=(0, 0, 0))
    bumps = [BUMPS[label] for label in labels if label in BUMPS]
    if len(bumps) != 1:
        raise ValueError("release 라벨이 정확히 하나여야 합니다.")
    if bumps[0] == "major":
        return f"v{major + 1}.0.0"
    if bumps[0] == "minor":
        return f"v{major}.{minor + 1}.0"
    return f"v{major}.{minor}.{patch + 1}"


def check_readme(readme: str, version: str) -> list[str]:
    """README 첫머리의 기준 버전이 이번에 나갈 버전인지 본다."""
    found = README.search(readme)
    if not found:
        return ["README.md에서 '> [vX.Y.Z](릴리스 주소) 기준 · 날짜' 줄을 찾지 못했습니다."]
    if set(found.groups()) != {version}:
        now = f"README.md의 기준 버전이 {found[1]}입니다. 이번 배포는 {version}입니다."
        return [f"{now} develop에서 버전, 날짜, 바뀐 내용을 고칩니다."]
    return []


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["check", "next"])
    parser.add_argument("--labels", required=True, help="라벨 이름 JSON 배열")
    parser.add_argument("--head", default="develop")
    parser.add_argument("--tags", default="", help="공백으로 구분한 기존 태그")
    parser.add_argument("--readme", help="기준 버전을 확인할 README 경로")
    args = parser.parse_args()
    labels = json.loads(args.labels)

    if args.command == "check":
        errors = check_labels(labels, args.head)
        # 서버에 배포하지 않는 문서 릴리스는 README의 기준 버전을 바꾸지 않아도 된다.
        if args.readme and not errors and TARGETS & set(labels):
            readme = Path(args.readme).read_text(encoding="utf-8")
            errors = check_readme(readme, next_version(args.tags.split(), labels))
        for error in errors:
            print(f"::error::{error}")
        if not errors:
            print("PASS: 배포 PR 규칙 충족")
        return 1 if errors else 0

    print(next_version(args.tags.split(), labels))
    return 0


if __name__ == "__main__":
    sys.exit(main())
