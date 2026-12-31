"""배포 PR에 붙일 색(deploy: blue·green)을 지금 서비스 중인 쪽을 보고 정한다 (표준 라이브러리만).

    gh pr list --base main --state merged --limit 50 --json labels,mergedAt \\
        | python scripts/deploy_slot.py --labels '["deploy: frontend", ...]'

붙일 색을 출력한다. 배포 대상이 없거나 서비스에 닿지 못하면 아무것도 출력하지 않는다.
화면과 API의 대기 쪽이 서로 다른데 함께 배포하려고 하면 실패한다.
"""

import argparse
import json
import sys
from datetime import datetime
from email.utils import parsedate_to_datetime
from urllib.request import Request, urlopen

SITE = "https://www.mytmi.kro.kr"
SERVERS = {"fastapi-01": "blue", "fastapi-02": "green"}
OTHER = {"blue": "green", "green": "blue"}
NAMES = {"backend": "API", "frontend": "화면"}


def slots(labels: list[str]) -> list[str]:
    return [slot for slot in OTHER if f"deploy: {slot}" in labels]


def screen_slot(built: datetime, merged: list[dict]) -> str | None:
    """화면 파일이 만들어진 시각 바로 앞에 병합된 배포의 색. 실패하거나 되돌린 배포는 빠진다."""
    found = []
    for pr in merged:
        labels = [label["name"] for label in pr["labels"]]
        at = datetime.fromisoformat(pr["mergedAt"])
        if "deploy: frontend" in labels and len(slots(labels)) == 1 and at <= built:
            found.append((at, slots(labels)[0]))
    return max(found)[1] if found else None


def serving(merged: list[dict]) -> dict[str, str | None]:
    """지금 서비스 중인 색."""
    with urlopen(f"{SITE}/api/health", timeout=10) as response:
        server = json.load(response).get("server")
    with urlopen(Request(f"{SITE}/", method="HEAD"), timeout=10) as response:
        built = parsedate_to_datetime(response.headers["Last-Modified"])
    return {"backend": SERVERS.get(server), "frontend": screen_slot(built, merged)}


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
    if not any(f"deploy: {target}" in labels for target in NAMES):
        return 0
    try:
        now = serving(json.load(sys.stdin))
    except (OSError, ValueError, TypeError) as error:
        name = type(error).__name__
        print(f"::warning::서비스 중인 색을 읽지 못했습니다: {name}", file=sys.stderr)
        return 0
    print(f"지금 서비스 중: {now}", file=sys.stderr)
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
