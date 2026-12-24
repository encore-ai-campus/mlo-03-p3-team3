"""HAProxy에서 FastAPI 세 서비스(8000·8010·8020)를 함께 blue/green 전환한다.

Jenkins가 HAProxy 서버에서 root로 실행한다.
    switch_haproxy.py check <blue|green> <blue IP> <green IP>   # 바꾸지 않고 준비만 확인
    switch_haproxy.py switch <blue|green> <blue IP> <green IP>

backend 이름은 정하지 않는다. 주소와 포트로 찾고, server 줄의 다른 옵션은 그대로 둔다.
"""

import csv
import fcntl
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.request import urlopen

CONFIG = Path("/etc/haproxy/haproxy.cfg")
STATS = "http://127.0.0.1:9000/stats;csv"
HOST = "www.mytmi.kro.kr"
SERVICES = {"8000": "sns", "8010": "advertiser", "8020": "admin"}
SECTIONS = ("global", "defaults", "frontend", "backend", "listen")


def find(text: str, ips: dict[str, str]) -> dict[str, dict]:
    """backend마다 {port, blue: (줄, 서버 이름, backup 여부), green: (...)}를 찾는다."""
    found: dict[str, dict] = {}
    section = None
    for number, line in enumerate(text.splitlines()):
        fields = line.split("#")[0].split()
        if not fields:
            continue
        if fields[0] in SECTIONS:
            section = fields[1] if fields[0] == "backend" and len(fields) > 1 else None
        if section is None or fields[0] != "server" or len(fields) < 3:
            continue
        ip, _, port = fields[2].rpartition(":")
        color = next((c for c, address in ips.items() if address == ip), None)
        if color is None or port not in SERVICES:
            continue
        pool = found.setdefault(section, {"port": port})
        if pool["port"] != port or color in pool:
            raise RuntimeError(f"backend {section}: 서버 구성이 예상과 다릅니다.")
        pool[color] = (number, fields[1], "backup" in fields[3:])
    missing = [
        f"{p}({n})" for p, n in SERVICES.items() if p not in {x["port"] for x in found.values()}
    ]
    if missing:
        raise RuntimeError(f"HAProxy에 {', '.join(missing)} 연결이 없습니다. 배포를 멈춥니다.")
    return found


def change(text: str, ips: dict[str, str], target: str) -> str:
    """target을 사용 중으로, 반대쪽을 backup으로 바꾼다. 지금 상태가 섞여 있으면 멈춘다."""
    old = "green" if target == "blue" else "blue"
    lines = text.splitlines(keepends=True)
    for name, pool in find(text, ips).items():
        if old not in pool or target not in pool:
            raise RuntimeError(f"backend {name}: blue와 green 서버가 모두 필요합니다.")
        if pool[old][2] or not pool[target][2]:
            raise RuntimeError(f"backend {name}: {target}이 대기 서버가 아닙니다.")
        number = pool[target][0]
        body, mark, comment = lines[number].rstrip("\r\n").partition("#")
        indent = body[: len(body) - len(body.lstrip())]
        kept = [field for field in body.split() if field != "backup"]
        lines[number] = indent + " ".join(kept) + (f" {mark}{comment}" if mark else "") + "\n"
        number = pool[old][0]
        body, mark, comment = lines[number].rstrip("\r\n").partition("#")
        lines[number] = body.rstrip() + " backup" + (f" {mark}{comment}" if mark else "") + "\n"
    return "".join(lines)


def states() -> dict[tuple[str, str], tuple[str, str, str]]:
    with urlopen(STATS, timeout=3) as response:
        rows = csv.reader(io.StringIO(response.read().decode()))
        return {(r[0], r[1]): (r[17], r[19], r[20]) for r in rows if len(r) > 20}


def up(pools: dict[str, dict], color: str, active: bool) -> bool:
    now = states()
    want = ("1", "0") if active else ("0", "1")
    seen = [now.get((name, pool[color][1]), ("", "", "")) for name, pool in pools.items()]
    return all(s[0].startswith("UP") and s[1:] == want for s in seen)


def wait(condition, message: str) -> None:
    for _ in range(15):
        if condition():
            return
        time.sleep(1)
    raise RuntimeError(message)


def install(content: str) -> None:
    with tempfile.NamedTemporaryFile(dir=CONFIG.parent, delete=False, mode="w") as file:
        file.write(content)
    try:
        shutil.copystat(CONFIG, file.name)
        os.chown(file.name, CONFIG.stat().st_uid, CONFIG.stat().st_gid)
        subprocess.run(["/usr/sbin/haproxy", "-c", "-f", file.name], check=True)
        os.replace(file.name, CONFIG)
        subprocess.run(["systemctl", "reload", "haproxy"], check=True, timeout=15)
    finally:
        Path(file.name).unlink(missing_ok=True)


def served_by() -> str:
    """서비스 주소로 들어온 요청에 응답한 서버 이름."""
    command = ["curl", "-kfsS", "--max-time", "4", "--resolve", f"{HOST}:443:127.0.0.1"]
    try:
        return json.loads(subprocess.check_output([*command, f"https://{HOST}/api/health"]))[
            "server"
        ]
    except (subprocess.CalledProcessError, ValueError, KeyError):
        return ""


def main() -> None:
    mode, target, blue, green = sys.argv[1:]
    if mode not in ("check", "switch") or target not in ("blue", "green"):
        raise SystemExit(__doc__)
    ips = {"blue": blue, "green": green}
    with open("/run/lock/team3-haproxy.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        original = CONFIG.read_text()
        updated = change(original, ips, target)
        if mode == "check":
            print("HAProxy ready:", ", ".join(find(original, ips)))
            return
        pools = find(original, ips)
        wait(lambda: up(pools, target, active=False), f"{target} 서버가 HAProxy에서 UP이 아닙니다.")
        with urlopen(f"http://{ips[target]}:8000/api/health", timeout=4) as response:
            expected = json.load(response)["server"]
        shutil.copy2(CONFIG, f"{CONFIG}.before-fastapi")
        try:
            install(updated)
            wait(lambda: up(pools, target, active=True), "전환 뒤 HAProxy 상태가 예상과 다릅니다.")
            wait(lambda: served_by() == expected, "서비스 주소가 새 서버로 연결되지 않습니다.")
        except BaseException:
            if CONFIG.read_text() == updated:
                install(original)
                print("이전 HAProxy 설정으로 되돌렸습니다.")
            raise
        print(", ".join(pools), "->", target, expected, "verified")


if __name__ == "__main__":
    main()
