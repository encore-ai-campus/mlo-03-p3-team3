"""부하 테스트 전체 단계를 한 번에 실행한다. 이름(--label)만 바꿔 같은 조건으로 되풀이해 비교한다.

2026-12-22 v0.7.0 측정과 같은 단계다. 지속·혼합 부하의 인원도 그때와 같게 고정한다.

  python run_stages.py --label es --accounts accounts.txt --queries queries.json \\
    --monitor app=계정@192.168.0.204 --monitor db=계정@192.168.0.206 --monitor es=계정@192.168.0.230
  python compare.py ../../../reports/이전결과 runs/es-1222-1900

- 비밀번호는 실행할 때 물어보고 파일에 남기지 않는다. LOAD_PASSWORD 환경변수가 있으면 그것을 쓴다.
  SSH_ASKPASS 프로그램이 있으면 그 창으로 묻는다.
- 실패가 5%를 넘은 단계가 나오거나 응답하는 서버가 바뀌면(배포) 남은 단계를 하지 않는다.
"""

import argparse
import csv
import getpass
import hashlib
import json
import os
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
CTX = ssl._create_unverified_context()  # 사설 인증서

# (이름, 사용자 수 계단, 회차, 단계 길이(초), 대상)
STAGES = [
    ("1-single", [1], 1, 180, "search"),
    ("2-same", [2, 4, 6, 8, 12], 2, 180, "search"),
    ("3-more", [16, 24, 32, 40, 50], 2, 180, "search"),
    ("4-steady70", [14], 1, 1200, "search"),
    ("5-feed", [4, 8, 16], 1, 180, "feed"),
    ("6-mix50", [10], 1, 600, "mix"),
    # 기본으로는 하지 않는다. 3단계가 50명(초당 25건)까지 멈추지 않았을 때 상한을 찾는 용도
    ("7-beyond", [64, 80, 100], 1, 180, "search"),
]
TOP = (
    "nproc; free -m; top -b -d 5 -n 2400 -w 200"
    " | grep --line-buffered -E '^top -|^%Cpu|^MiB Mem|uvicorn|mariadbd|java'"
)


def ask(prompt: str) -> str:
    helper = os.getenv("SSH_ASKPASS")
    if not helper:
        return getpass.getpass(prompt + ": ")
    done = subprocess.run([helper, prompt], capture_output=True, text=True)
    return done.stdout.rstrip("\r\n")


def call(url: str, body: dict | None = None) -> dict:
    data = json.dumps(body).encode() if body else None
    request = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=20, context=CTX) as response:
        return json.loads(response.read() or b"{}")


def login_password(host: str, email: str) -> str:
    for _ in range(3):
        password = os.getenv("LOAD_PASSWORD") or ask("부하 테스트용 계정 비밀번호")
        try:
            call(host + "/api/auth/login", {"email": email, "password": password})
            return password
        except urllib.error.HTTPError as error:
            print(f"로그인 실패: HTTP {error.code}", flush=True)
            # 제한에 걸렸거나 환경변수 값이 틀렸으면 다시 시도해도 같다.
            if error.code != 401 or os.getenv("LOAD_PASSWORD"):
                break
    raise SystemExit("로그인할 수 없어 시작하지 않았습니다.")


def start_monitor(name: str, target: str, out: Path) -> subprocess.Popen:
    """서버의 top 출력을 mon-{name}.txt에 남긴다. CPU 줄이 보일 때까지 기다린다."""
    path = out / f"mon-{name}.txt"
    with open(path, "wb") as file:
        process = subprocess.Popen(
            ["ssh", "-o", "ServerAliveInterval=30", target, TOP],
            stdin=subprocess.DEVNULL,
            stdout=file,
        )
    deadline = time.time() + 240
    while time.time() < deadline and process.poll() is None:
        if b"%Cpu" in path.read_bytes():
            return process
        time.sleep(1)
    process.kill()
    raise SystemExit(f"{name} 서버의 CPU를 기록할 수 없어 시작하지 않았습니다.")


def failure_rate(folder: Path) -> float:
    with open(folder / "requests.csv", encoding="utf-8") as file:
        statuses = [row["status"] for row in csv.DictReader(file)]
    return sum(status != "200" for status in statuses) / len(statuses) if statuses else 1.0


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", required=True, help="결과를 구분할 이름. 예: es, mariadb")
    ap.add_argument("--host", default="https://192.168.0.201")
    ap.add_argument("--accounts", required=True, type=Path, help="한 줄에 이메일 하나")
    ap.add_argument("--queries", type=Path, help="검색어 파일. 비교할 측정과 같은 파일을 쓴다")
    ap.add_argument("--monitor", action="append", default=[], metavar="이름=계정@주소")
    ap.add_argument("--stages", default="1,2,3,4,5,6", help="실행할 단계 번호")
    ap.add_argument("--note", default="", help="버전, 게시물 수 등 남길 조건")
    ap.add_argument("--out", type=Path, default=HERE / "runs")
    ap.add_argument("--smoke", action="store_true", help="단계마다 몇 초만 실행해 도구를 점검한다")
    a = ap.parse_args()

    monitors = dict(item.split("=", 1) for item in a.monitor)
    accounts, queries = a.accounts.resolve(), a.queries.resolve() if a.queries else None
    password = login_password(a.host, accounts.read_text(encoding="utf-8").split()[0])
    server = call(a.host + "/api/health").get("server")
    out = (a.out / f"{a.label}-{time.strftime('%m%d-%H%M')}").resolve()
    out.mkdir(parents=True)
    meta = {
        "label": a.label,
        "host": a.host,
        "note": a.note,
        "smoke": a.smoke,
        "server": server,
        "started": time.strftime("%Y-%m-%d %H:%M:%S"),
        # 비교할 두 측정이 같은 검색어를 썼는지 확인하는 값
        "queries_sha256": hashlib.sha256(queries.read_bytes()).hexdigest() if queries else None,
        "stages": [],
    }

    def save() -> None:
        text = json.dumps(meta, ensure_ascii=False, indent=2)
        (out / "meta.json").write_text(text, encoding="utf-8")

    save()
    running: list[subprocess.Popen] = []
    try:
        for name, target in monitors.items():
            running.append(start_monitor(name, target, out))
            print(f"CPU 기록 시작: {name}", flush=True)
        for name, steps, rounds, seconds, target in STAGES:
            if name[0] not in a.stages.split(","):
                continue
            folder = out / name
            folder.mkdir()
            env = os.environ | {
                "LOAD_PASSWORD": password,
                "LT_MODE": "ladder",
                "LT_TARGET": target,
                "LT_STEPS": ",".join(map(str, steps)),
                "LT_ROUNDS": "1" if a.smoke else str(rounds),
                "LT_STEP_SEC": "4" if a.smoke else str(seconds),
                "LT_COOLDOWN": "1" if a.smoke else "60",
                "PER_USER_RPS": "0.5",
                "LT_ACCOUNTS": str(accounts),
                "LT_OUT": str(folder),
                "QUERY_SOURCE": "import",
                "PYTHONUTF8": "1",
            }
            if queries:
                env["QUERIES_FILE"] = str(queries)
            print(time.strftime("%H:%M:%S"), name, "사용자", steps, flush=True)
            command = [sys.executable, "-m", "locust", "-f", str(HERE / "locustfile.py")]
            command += ["--headless", "--only-summary", "--host", a.host]
            command += ["--html", str(folder / "report.html"), "--logfile", str(folder / "log.txt")]
            with open(folder / "stdout.txt", "w", encoding="utf-8") as file:
                subprocess.run(command, env=env, cwd=HERE, stdout=file, stderr=subprocess.STDOUT)
            failed, now = failure_rate(folder), call(a.host + "/api/health").get("server")
            meta["stages"].append({"name": name, "failed": round(failed, 4), "server": now})
            save()
            print(time.strftime("%H:%M:%S"), name, f"끝, 실패 {failed:.1%}", flush=True)
            if failed > 0.05 or now != server:
                meta["stopped"] = f"{name}: 실패 {failed:.1%}, 서버 {server} → {now}"
                raise SystemExit("중단: " + meta["stopped"])
    finally:
        for process in running:
            process.kill()
        meta["ended"] = time.strftime("%Y-%m-%d %H:%M:%S")
        save()
        print("결과:", out, flush=True)


if __name__ == "__main__":
    main()
