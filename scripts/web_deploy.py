"""Jenkins가 화면(frontend)과 API(backend)를 배포할 때 쓴다 (표준 라이브러리만 사용).

    python3 scripts/web_deploy.py decide backend <이번 커밋>   # blue | green | skip
    python3 scripts/web_deploy.py standby backend              # 지금 대기 중인 쪽: blue | green
    python3 scripts/web_deploy.py package backend <이번 커밋> <묶음 이름>
    python3 scripts/web_deploy.py notify backend               # 결과를 디스코드로 알린다

HAProxy 상태 주소(HA_STATS)와 진행 상황(TMI_*)은 환경 변수로 받는다: infra/jenkins/Jenkinsfile.web
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import platform
import py_compile
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from data_deploy import ROOT, git, send

REPO = "encore-ai-campus/mlo-03-p3-team3"
APPS = ("sns", "admin", "advertiser")
# HAProxy의 풀 이름과 서버 이름 앞부분. blue가 1번, green이 2번이다.
POOLS = {"backend": ("fastapi-server", "fastapi"), "frontend": ("nginx-server", "nginx")}
NODE = "https://nodejs.org/dist/latest-v24.x/"

# 디스코드에는 오류 문장을 옮기지 않고 여기 적힌 말만 보낸다. 위에서부터 처음 맞는 것을 쓴다.
REASONS = (
    ("healthy standby", "HAProxy 대기 슬롯 상태 불일치 또는 서버 DOWN"),
    ("expected one deploy slot", "Blue/Green 배포 라벨은 하나만 지정해야 합니다"),
    ("invalid github response", "GitHub PR 조회 응답 형식 오류"),
    ("checksum mismatch", "Node.js 다운로드 체크섬 불일치"),
    ("timed out", "외부 요청 응답 시간 초과"),
    ("connection refused", "대상 서버가 연결을 거부함"),
    ("certificate_verify_failed", "TLS 인증서 검증 실패"),
    ("name resolution", "DNS 이름 조회 실패"),
    ("release_version.py", "릴리스 버전 또는 PR 라벨 검사 실패"),
    ("cat-file", "배포 커밋에서 설치 스크립트 확인 실패"),
)
SAFE = re.compile(
    r"(GitHub API|HAProxy|Node\.js) HTTP [1-5][0-9]{2}( · 요청 한도 초과)?"
    r"|(sns|admin|advertiser) · (npm ci|npm run build|dist/index\.html 확인|빌드 결과 복사) 실패"
)
# Jenkinsfile.web이 알려 주는 실패 종류
CODES = {
    "slot": "PR 지정 슬롯과 실제 HAProxy 대기 슬롯 불일치",
    "decision": "배포 대상 판정값 오류",
}


class BuildFailed(Exception):
    """화면 빌드 실패. 문장을 그대로 디스코드에 보내므로 SAFE에 맞게 적는다."""


# ── 판정 ──


def merged_pr(sha: str, target: str) -> dict | None:
    """이 커밋으로 병합된 develop → main PR. 병합 직후에는 늦게 보일 수 있어 세 번까지 묻는다."""
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": f"jenkins-team3-{target}",
    }
    if token := os.getenv("TEAM3_GITHUB_TOKEN"):
        headers["Authorization"] = f"Bearer {token}"
    for attempt in range(3):
        if attempt:
            time.sleep(3)
        url = f"https://api.github.com/repos/{REPO}/commits/{sha}/pulls"
        with urlopen(Request(url, headers=headers), timeout=15) as response:
            found = json.load(response)
        if not isinstance(found, list):
            raise ValueError("Invalid GitHub response")
        for pr in found:
            if (
                pr.get("merged_at")
                and pr.get("merge_commit_sha") == sha
                and pr["base"]["ref"] == "main"
                and pr["head"]["ref"] == "develop"
                and (pr["head"].get("repo") or {}).get("full_name") == REPO
            ):
                return pr
    return None


def standby(target: str) -> str:
    """대기 중인 쪽. 한쪽은 사용 중, 다른 쪽은 대기이고 둘 다 정상일 때만 돌려준다."""
    pool, prefix = POOLS[target]
    with urlopen(os.environ["HA_STATS"], timeout=6) as response:
        rows = list(csv.reader(io.StringIO(response.read().decode())))
    states = {r[1]: (r[17], r[19], r[20]) for r in rows if len(r) > 20 and r[0] == pool}
    active, waiting = ("UP", "1", "0"), ("UP", "0", "1")
    pair = (states.get(f"{prefix}1"), states.get(f"{prefix}2"))
    if pair not in [(active, waiting), (waiting, active)]:
        raise RuntimeError(f"Expected one healthy active and one healthy standby: {states}")
    return "green" if pair[0] == active else "blue"


def decide(target: str, sha: str) -> str:
    # PR 병합이 아닌 커밋(회의록 직접 수정 등)은 GitHub에 묻지 않고 건너뛴다.
    # 묻는 횟수가 시간당 60번을 넘으면 진짜 배포까지 막힌다.
    parents, _, subject = git("log", "-1", "--format=%P%n%s", sha).partition("\n")
    if len(parents.split()) < 2 and "(#" not in subject:
        return "skip"
    pr = merged_pr(sha, target)
    labels = sorted({label["name"] for label in pr["labels"]}) if pr else []
    if f"deploy: {target}" not in labels:
        return "skip"
    command = [sys.executable, "scripts/release_version.py", "check", "--head", pr["head"]["ref"]]
    command += ["--labels", json.dumps(labels)]
    subprocess.run(command, cwd=ROOT, check=True, stdout=sys.stderr)
    slots = set(labels) & {"deploy: blue", "deploy: green"}
    if len(slots) != 1:
        raise RuntimeError("Expected one deploy slot")
    slot = slots.pop().split()[-1]
    if standby(target) != slot:
        # 한 번 병합해도 작업이 두 번 시작될 때가 있다. 방금 배포를 마친 커밋이면 조용히 끝낸다.
        # 되돌린 뒤에는 이 슬롯이 다시 대기 쪽이라 여기 오지 않고 새로 배포한다.
        last = os.environ.get("TMI_LAST", "")
        if f"-> {slot} " in last and last.endswith(sha[:8]):
            return "skip"
        raise RuntimeError(f"deploy: {target}: {slot} is not healthy standby")
    git("cat-file", "-e", f"{sha}:infra/jenkins/install_{target}.sh")
    return slot


# ── 묶음 만들기 ──


def install_node() -> Path:
    """Node.js 24를 작업 폴더에 한 번만 받아 두고 실행 파일 폴더를 돌려준다."""
    folder = ROOT / ".ci-tools/node24"
    node = folder / "bin/node"
    version = [str(node), "--version"]
    if node.is_file() and (folder / "bin/npm").exists():
        if subprocess.check_output(version, text=True).startswith("v24."):
            return node.parent
    arch = {"x86_64": "x64", "aarch64": "arm64"}.get(platform.machine())
    if platform.system() != "Linux" or arch is None:
        raise RuntimeError("This pipeline requires Linux x64 or arm64")
    with urlopen(NODE + "SHASUMS256.txt", timeout=30) as response:
        sums = [line.split() for line in response.read().decode().splitlines()]
    checksum, name = next(s for s in sums if s[-1:] and s[-1].endswith(f"-linux-{arch}.tar.gz"))
    with tempfile.TemporaryDirectory() as temp:
        archive = Path(temp) / name
        digest = hashlib.sha256()
        with urlopen(NODE + name, timeout=60) as response, archive.open("wb") as output:
            while chunk := response.read(1024 * 1024):
                digest.update(chunk)
                output.write(chunk)
        if digest.hexdigest() != checksum:
            raise RuntimeError("Node.js archive checksum mismatch")
        folder.mkdir(parents=True, exist_ok=True)
        extract = ["tar", "-xzf", str(archive), "--strip-components=1", "-C", str(folder)]
        subprocess.run(extract, check=True)
    if not subprocess.check_output(version, text=True).startswith("v24."):
        raise RuntimeError("Node.js 24 required")
    return node.parent


def build(app: str, out: Path, env: dict[str, str]) -> None:
    folder = ROOT / "services" / app / "frontend"
    for name, options in (
        ("npm ci", ["--include=dev", "--no-audit", "--no-fund"]),
        ("npm run build", []),
    ):
        if subprocess.run([*name.split(), *options], cwd=folder, env=env).returncode:
            raise BuildFailed(f"{app} · {name} 실패")
    index = folder / "dist/index.html"
    if not index.is_file() or not index.stat().st_size:
        raise BuildFailed(f"{app} · dist/index.html 확인 실패")
    try:
        shutil.copytree(folder / "dist", out / app)
    except OSError:
        raise BuildFailed(f"{app} · 빌드 결과 복사 실패") from None


def package(target: str, sha: str, bundle: str) -> None:
    """<묶음>.tar.gz, 설치 스크립트 <묶음>.sh, 전환 스크립트 <묶음>-switch.py를 만든다."""
    if target == "backend":
        paths = [f"services/{app}/backend" for app in APPS]
        git("archive", "--format=tar.gz", f"--output={bundle}.tar.gz", sha, *paths)
    else:
        env = {**os.environ, "PATH": f"{install_node()}{os.pathsep}{os.environ['PATH']}"}
        with tempfile.TemporaryDirectory() as temp:
            for app in APPS:
                build(app, Path(temp), env)
            command = ["tar", "-C", temp, "-czf", f"{bundle}.tar.gz", *APPS]
            subprocess.run(command, cwd=ROOT, check=True)
    shutil.copy(ROOT / f"infra/jenkins/install_{target}.sh", ROOT / f"{bundle}.sh")
    shutil.copy(ROOT / "infra/jenkins/switch_haproxy.py", ROOT / f"{bundle}-switch.py")
    subprocess.run(["bash", "-n", f"{bundle}.sh"], cwd=ROOT, check=True)
    py_compile.compile(str(ROOT / f"{bundle}-switch.py"), doraise=True)


# ── 실패 이유와 알림 ──


def explain(error: BaseException) -> str:
    """오류를 디스코드에 보내도 되는 말로 바꾼다. 모르는 오류면 빈 문자열."""
    if isinstance(error, BuildFailed):
        return str(error)
    text = str(error).lower()
    if isinstance(error, HTTPError):
        host = "Node.js" if os.getenv("TMI_STEP") == "Package" else "HAProxy"
        if error.geturl().startswith("https://api.github.com/"):
            host = "GitHub API"
        left = error.headers.get("X-RateLimit-Remaining") if error.headers else None
        limited = "rate limit" in text or error.code == 429 or left == "0"
        return f"{host} HTTP {error.code}" + (" · 요청 한도 초과" if limited else "")
    return next((reason for word, reason in REASONS if word in text), "")


def reason_file() -> Path:
    return ROOT / f".tmi-reason-{os.environ['BUILD_NUMBER']}"


def steps(target: str) -> list[tuple[str, str, str, str]]:
    """(Jenkinsfile.web의 단계, 알림에 쓰는 이름, 확인할 것, 원인을 모를 때 쓰는 이유)"""
    api = target == "backend"
    return [
        (
            "Checkout main",
            "main 체크아웃",
            "Git 접근과 main 브랜치 확인",
            "main 체크아웃 또는 커밋 조회 실패",
        ),
        (
            "PR labels",
            "PR·배포 라벨",
            "GitHub API 응답과 병합 SHA 확인",
            "PR 조회 또는 배포 조건 검증 실패",
        ),
        (
            "Package",
            "패키징" if api else "Vue 빌드",
            "backend 아카이브 확인" if api else "npm ci 및 빌드 로그 확인",
            "배포 패키지 생성 또는 검사 실패",
        ),
        (
            "Select standby",
            "대기 슬롯 선택",
            "HAProxy의 active·backup 상태 확인",
            "대기 슬롯 상태 조회 실패",
        ),
        (
            "HAProxy preflight",
            "HAProxy 사전 검사",
            "프록시 SSH 및 HAProxy 서비스 확인",
            "HAProxy 사전 검사 명령 또는 SSH 전송 실패",
        ),
        (
            "Deploy and verify standby",
            "FastAPI 재시작·헬스 체크" if api else "Nginx 파일·응답 검사",
            "systemd 및 /api/health 확인" if api else "index.html과 정적 파일 확인",
            "대기 서버 설치 또는 응답 검증 실패",
        ),
        (
            "Switch HAProxy and verify",
            "트래픽 전환·응답 검증",
            "HAProxy 활성 슬롯과 복원 로그 확인",
            "HAProxy 전환 또는 전환 후 검증 실패",
        ),
    ]


def message(target: str, env: dict[str, str], detail: str = "") -> dict:
    """배포 결과 알림 한 건. detail은 explain이 남긴 이유다."""
    state = env["TMI_RESULT"]
    verified = env.get("TMI_VERIFIED") == "yes"
    ok = state == "SUCCESS" and env.get("DECISION") == "deploy" and verified
    listed = steps(target)
    step = env.get("TMI_STEP", "Checkout main")
    now = next((i for i, item in enumerate(listed) if item[0] == step), 0)
    _, name, check, reason = listed[now]
    # 전환 뒤 확인을 마치지 못했으면 사용자가 보는 서버가 어느 쪽인지 바로 봐야 한다.
    urgent = not ok and not verified and now == 6

    def mark(i: int) -> str:
        if verified or i < now:
            return "✅"
        return "➖" if i > now else "❌" if state == "FAILURE" else "⚠️"

    fields: list[dict] = []

    def add(name: str, value: str, inline: bool = False) -> None:
        fields.append({"name": name, "value": value, **({"inline": True} if inline else {})})

    if state == "FAILURE":
        if verified:
            name, reason = "후처리", "전환 검증을 마친 뒤 후처리 실패"
        if detail in dict(REASONS).values() or SAFE.fullmatch(detail):
            reason = detail
        add("실패 단계", name, inline=True)
        add("실패 사유", CODES.get(env.get("TMI_FAIL_CODE", ""), reason))
    slot = "슬롯 선택 전"
    if env.get("SLOT") in ("blue", "green"):
        slot = f"{env.get('OLD', '?').upper()} → {env['SLOT'].upper()}"
        slot = slot if verified else f"계획 · {slot}"
    seconds = int(env.get("TMI_MS", "0")) // 1000
    sha = env.get("DEPLOY_SHA", "")
    known = re.fullmatch("[a-f0-9]{40}", sha)
    add("슬롯", slot, inline=True)
    add("소요 시간", f"{seconds // 60}분 {seconds % 60}초", inline=True)
    link = f"[{sha[:8]}](https://github.com/{REPO}/commit/{sha})"
    add("main", link if known else "미확인", inline=True)
    add("단계별 결과", "\n".join(f"{mark(i)} {item[1]}" for i, item in enumerate(listed)))

    results = {
        "FAILURE": "실패",
        "ABORTED": "중단",
        "UNSTABLE": "불안정",
        "NOT_BUILT": "미실행",
    }
    title = "전환 검증 완료" if ok else results.get(state, "전환 미확인")
    color = 3066993 if ok else 15158332 if state == "FAILURE" else 15844367
    if not ok:
        title = ("[긴급 확인] " if urgent else "[점검] ") + title
        note = "전환 검증 이후 오류 · 후처리 확인" if verified else check
        add("확인 필요", note + (" · 롤백 여부 미확인" if urgent else ""))
        if urgent:
            add("우선 조치", "활성 슬롯과 외부 응답 대조 후 재배포 판단")
        elif now == 5 and not verified:
            add("대기 서버", "전환 단계 진입 전 · 대기 서버 복구 로그 확인")
    elif seconds >= 180:
        title, color = f"[지연] {title}", 15844367
        add("소요 시간 주의", "3분 이상 · 빌드 및 헬스 체크 지연 확인")
    console = f"{env.get('BUILD_URL', '')}console"
    add("바로가기", f"[Jenkins 콘솔 · 내부망]({console}) · [서비스](https://www.mytmi.kro.kr/)")
    label = "백엔드 · FastAPI" if target == "backend" else "프론트엔드 · Nginx"
    return {
        "title": f"TMI | {label} #{env['BUILD_NUMBER']} | {title}",
        "color": color,
        "fields": fields,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


def notify(target: str) -> None:
    try:
        detail = reason_file().read_text(encoding="utf-8")[:160].strip()
    except (OSError, UnicodeError):
        detail = ""
    send(message(target, dict(os.environ), detail))


def main(args: list[str]) -> None:
    command, target, *rest = args
    if target not in POOLS:
        raise SystemExit("backend와 frontend 중 하나를 씁니다.")
    if command == "notify":
        notify(target)
        return
    try:
        if command == "decide":
            print(decide(target, *rest))
        elif command == "standby":
            print(standby(target))
        elif command == "package":
            package(target, *rest)
        else:
            raise SystemExit("decide, standby, package, notify 중 하나를 씁니다.")
    except Exception as error:
        if reason := explain(error):
            reason_file().write_text(reason, encoding="utf-8")
        raise


if __name__ == "__main__":
    main(sys.argv[1:])
