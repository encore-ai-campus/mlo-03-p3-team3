"""배포 PR에 붙일 색(deploy: blue·green)을 직전 배포 PR의 라벨을 보고 정한다 (표준 라이브러리만).

    gh pr list --base main --state merged --limit 50 --json number,labels,mergedAt \\
        | python scripts/deploy_slot.py --labels '["deploy: frontend", ...]'

붙일 색을 출력한다. 배포 대상이 없거나 기록이 없으면 아무것도 출력하지 않는다.
화면과 API의 대기 쪽이 서로 다른데 함께 배포하려고 하면 실패한다.
서비스 주소가 사내망이라 GitHub에서는 접속할 수 없다. 실제 상태는 Jenkins가 배포 직전에 HAProxy에서 확인한다.
"""

import argparse
import json
import sys
from datetime import datetime

OTHER = {"blue": "green", "green": "blue"}
NAMES = {"backend": "API", "frontend": "화면"}


def last_deploy(target: str, merged: list[dict]) -> tuple[str, int] | None:
    """그 대상을 마지막으로 배포한 PR의 색과 번호. 색 라벨을 뗀 PR(실패하거나 되돌린 배포)은 빠진다."""
    found = []
    for pr in merged:
        labels = {label["name"] for label in pr["labels"]}
        slots = [slot for slot in OTHER if f"deploy: {slot}" in labels]
        if f"deploy: {target}" in labels and len(slots) == 1:
            found.append((datetime.fromisoformat(pr["mergedAt"]), slots[0], pr["number"]))
    return max(found)[1:] if found else None


def choose(labels: list[str], now: dict[str, str | None]) -> str | None:
    """배포할 대상의 대기 쪽. 모르면 None, 대상끼리 다르면 ValueError."""
    standby = {t: OTHER.get(now[t] or "") for t in NAMES if f"deploy: {t}" in labels}
    if not standby or None in standby.values():
        return None
    if len(set(standby.values())) > 1:
        plan = ", ".join(f"{NAMES[t]}은(는) {slot}" for t, slot in standby.items())
        raise ValueError(
            f"지금 대기 쪽이 서로 다릅니다: {plan}. 함께 배포할 수 없으니 "
            "deploy: backend와 deploy: frontend 중 하나만 남겨 먼저 배포합니다."
        )
    return next(iter(standby.values()))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--labels", required=True, help="라벨 이름 JSON 배열")
    labels = json.loads(parser.parse_args().labels)
    merged = json.load(sys.stdin)
    now = {}
    for target, name in NAMES.items():
        last = last_deploy(target, merged)
        now[target] = last and last[0]
        print(f"{name}: " + (f"{last[0]} (PR {last[1]})" if last else "기록 없음"), file=sys.stderr)
    try:
        slot = choose(labels, now)
    except ValueError as error:
        print(f"::error::{error}", file=sys.stderr)
        return 1
    if slot:
        print(slot)
    return 0


if __name__ == "__main__":
    sys.exit(main())
