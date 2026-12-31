"""Jenkins가 발행기·컨슈머(data)와 Spark(spark)를 자동으로 설치할 때 쓴다 (표준 라이브러리만 사용).

    python3 scripts/data_deploy.py decide data <지난 성공 커밋> <이번 커밋>   # deploy | skip | hold
    python3 scripts/data_deploy.py package data <이번 커밋> <새 폴더>
    python3 scripts/data_deploy.py notify data <실패 단계>   # 실패를 디스코드로 알린다

설치를 쉬는 시간은 infra/jenkins/hold.txt에 적는다. 사용법은 infra/jenkins/README.md에 있다.
"""

import json
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.request import HTTPRedirectHandler, Request, build_opener

ROOT = Path(__file__).resolve().parents[1]
HOLD = ROOT / "infra/jenkins/hold.txt"
KST = timezone(timedelta(hours=9))
NAMES = {"data": "발행기·컨슈머", "spark": "Spark"}
# 묶음에 넣는 곳. 여기가 바뀌면 다시 설치한다.
PACKED = {
    "data": [
        "services/sns/backend/tmi_sns",  # 발행기가 SNS 백엔드의 DB 모델을 함께 쓴다.
        "services/sns/backend/requirements.txt",
        "contracts/events",
        "data-pipelines/ingestion/kafka",
        "data-pipelines/ingestion/mongodb",
        "data-pipelines/transforms",
    ],
    "spark": ["infra/systemd", "data-pipelines/transforms", "contracts/lake/tables.json"],
}
INSTALLER = {
    "data": ["infra/jenkins/install_data_pipelines.sh"],
    "spark": ["infra/jenkins/install_spark.sh", "infra/jenkins/package_spark.sh"],
}
IGNORED = re.compile(r"\.md$|(^|/)tests/|(^|/)test_[^/]*\.py$")


def git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=ROOT, check=True, capture_output=True, text=True, encoding="utf-8"
    ).stdout


def changed(target: str, before: str, after: str) -> bool:
    """지난 설치 뒤에 설치할 코드가 바뀌었는지. 지난 커밋을 모르면 바뀐 것으로 본다."""
    if not re.fullmatch(r"[0-9a-f]{40}", before):
        return True
    try:
        paths = [*PACKED[target], *INSTALLER[target]]
        found = git("diff", "--name-only", before, after, "--", *paths).splitlines()
    except subprocess.CalledProcessError:
        return True
    return any(not IGNORED.search(path) for path in found)


def held(text: str, now: datetime) -> str:
    """지금이 쉬는 시간이면 그 이유. 줄마다 '시작 끝 이유'이고 시각은 한국 시간이다."""
    for line in text.splitlines():
        if not (line := line.split("#")[0].strip()):
            continue
        start, end, reason = line.split(maxsplit=2)
        first, last = (datetime.fromisoformat(at).replace(tzinfo=KST) for at in (start, end))
        if first >= last:
            raise SystemExit(f"hold.txt의 끝이 시작보다 빠릅니다: {line}")
        if first <= now < last:
            return reason
    return ""


def decide(target: str, before: str, after: str, now: datetime) -> str:
    if not changed(target, before, after):
        return "skip"
    if reason := held(HOLD.read_text(encoding="utf-8"), now):
        print(f"설치를 미룹니다: {reason}", file=sys.stderr)
        return "hold"
    return "deploy"


def package(target: str, sha: str, out: str) -> None:
    """<out>/에 묶음 하나와 install.sh를 만든다. 서버에는 이 폴더만 보낸다."""
    folder = ROOT / out
    if target == "spark":
        subprocess.run(["bash", "infra/jenkins/package_spark.sh", sha, out], cwd=ROOT, check=True)
        (folder / f"install_spark-{sha}.sh").rename(folder / "install.sh")
        return
    folder.mkdir()
    # 폴더 이름이 서버의 설치 폴더 이름이 된다. 빌드마다 달라야 한다.
    git("archive", "--format=tar.gz", "-o", f"{out}/{folder.name}.tar.gz", sha, *PACKED[target])
    script = git("show", f"{sha}:{INSTALLER[target][0]}")
    (folder / "install.sh").write_text(script, encoding="utf-8", newline="\n")
    subprocess.run(["bash", "-n", f"{out}/install.sh"], cwd=ROOT, check=True)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def send(embed: dict) -> None:
    """디스코드에 한 건을 보내고 받았는지 확인한다. web_deploy.py도 함께 쓴다."""
    url = os.environ["TMI_DISCORD_URL"].strip()
    if not re.fullmatch(r"https://discord\.com/api/webhooks/[0-9]+/[a-zA-Z0-9_.-]+", url):
        raise SystemExit("Invalid Discord webhook format")
    body = json.dumps({"allowed_mentions": {"parse": []}, "embeds": [embed]}).encode()
    headers = {"Content-Type": "application/json", "User-Agent": "TMI-Jenkins/1.0"}
    try:
        request = Request(f"{url}?wait=true", body, headers)
        with build_opener(NoRedirect).open(request, timeout=5) as response:
            json.load(response)["id"]
    except Exception:
        # 오류 문장에는 웹훅 주소가 들어갈 수 있어 옮기지 않는다.
        raise SystemExit("Discord delivery unconfirmed") from None
    print("Discord delivery confirmed")


def notify(target: str, step: str) -> None:
    env = os.environ
    fields = [
        {"name": "실패 단계", "value": step},
        {"name": "바로가기", "value": f"[Jenkins 콘솔 · 내부망]({env['BUILD_URL']}console)"},
    ]
    title = f"TMI | {NAMES[target]} #{env['BUILD_NUMBER']} | 자동 설치 실패"
    send({"title": title, "color": 15158332, "fields": fields})


def main(args: list[str]) -> None:
    command, target, *rest = args
    if target not in NAMES:
        raise SystemExit("data와 spark 중 하나를 씁니다.")
    if command == "decide":
        before, after = rest
        print(decide(target, before, after, datetime.now(KST)))
    elif command == "package":
        package(target, *rest)
    elif command == "notify":
        notify(target, *rest)
    else:
        raise SystemExit("decide, package, notify 중 하나를 씁니다.")


if __name__ == "__main__":
    main(sys.argv[1:])
