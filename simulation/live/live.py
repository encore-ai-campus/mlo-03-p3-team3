"""가상 사용자를 실제 시각에 맞춰 운영 서비스에 접속시킨다. 표준 라이브러리만 쓴다.

    python3 live.py dry-run 2026-12-26     # 네트워크 없이 하루를 빠르게 돌려 본다
    python3 live.py password               # 가상 회원이 쓸 비밀번호를 정한다(소유자만 읽음)
    python3 live.py test --send            # 지금 바로 20명으로 약 5분 시험하고 결과를 보여 준다
    python3 live.py run --send             # 오늘 계획을 실행한다. cron이 매분 부르고 하나만 돈다
    python3 live.py check                  # 설정과 오늘 계획, 서비스에서 켤 기능을 본다
    python3 live.py watch                  # 살아 있는지 보고, 문제가 있으면 멈춘다
    python3 live.py report 2026-12-26      # 하루 결과
    python3 live.py stop "이유"            # 바로 멈춤. 다시 켜려면 STOP 파일을 지운다

run은 config.json의 days에 적힌 날짜에만 움직인다. 처음 온 사람은 실제로 회원가입한다.
config에 social, talks, trends, ads, memory, badges, life가 없으면 글·댓글, 톡방, 트렌드 반영, 광고 보기, 이야기 잇기, 30초마다 새 글·알림 확인, 사람마다 다른 하루를 하지 않는다. talks에는 websockets 패키지가 필요하다.
"""

from __future__ import annotations

import argparse
import csv
import http.client
import importlib
import json
import os
import random
import re
import shutil
import signal
import socket
import ssl
import stat
import sys
import threading
import time
import urllib.request
from collections import Counter, defaultdict, deque
from datetime import UTC, date, datetime, timedelta
from getpass import getpass
from pathlib import Path
from statistics import median

import cases
import features
import groups
import life
import memory
import trends
import words
from scenario import VirtualClock, Visitor, add_ads, member, plan, plan_day
from talks import Rooms, TalkManager, cast, plan_talks  # noqa: E402
from talks import check_config as check_talks  # noqa: E402
from talks import summary as talk_summary  # noqa: E402

HERE = Path(__file__).resolve().parent
PHRASES = HERE / "phrases"
PASSWORD_FILE = Path.home() / ".config/tmi-sim/password"
LATE = 15 * 60  # 초. 이보다 늦으면 몰아서 하지 않고 건너뛴다
WINDOW, ENOUGH = 300, 50  # 최근 5분에 50건 이상일 때만 멈출지 정한다
HEARTBEAT_LIMIT = 180
LOGIN_REFUSED_LIMIT = 3
# 비밀번호 확인은 서버 CPU를 많이 쓴다. 12-30에 1분에 100건쯤 몰리자 응답이 2초를 넘었다.
LOGINS_A_SECOND = 1
STARTS_A_SECOND = 3  # 켤 때 밀린 방문이 한꺼번에 시작하지 않게 한다. 300명 피크도 초당 2.5번이다
LEAVE_AFTER = (2, 5)  # 떠나는 회원이 가입하고 며칠째부터 오지 않는지. 가정값
TREND_SECONDS = 600  # 받아 둔 트렌드를 다시 읽는 간격. 새로 받는 것은 한 시간에 한 번이다
AUTO = "[자동]"  # 서비스가 힘들어 보여 멈춘 것. 나아지면 스스로 다시 시작한다
REST_MINUTES, AUTO_STOPS_A_DAY = 30, 4
TIMEOUT = 15
AGREEMENTS = [{"type": kind, "version": "2026-12"} for kind in ("terms", "privacy")]
TRIAL_PEOPLE = 50  # 페르소나 파일의 끝 50명은 즉시 시험에만 쓴다
LOCAL = {"localhost", "127.0.0.1"}


class Stopped(Exception):
    """멈추라는 신호. 남은 행동을 보내지 않고 끝낸다."""


class Stopper:
    """STOP 파일 하나로 멈춘다. 사람이 만들어도, 프로그램이 만들어도 같다."""

    def __init__(self, root: Path) -> None:
        self.file, self.event = root / "STOP", threading.Event()

    def stop(self, reason: str) -> None:
        if not self.file.exists():
            line = f"{datetime.now():%F %T} {reason}\n"
            self.file.write_text(line, encoding="utf-8")
            with (self.file.parent / "stops.log").open("a", encoding="utf-8") as f:
                f.write(line)
        self.event.set()

    def check(self) -> bool:
        if self.file.exists():
            self.event.set()
        return self.event.is_set()


class RealClock:
    def __init__(self, stopper: Stopper) -> None:
        self.stopper = stopper

    def now(self) -> datetime:
        return datetime.now(UTC)

    def sleep(self, seconds: float) -> None:
        if self.stopper.event.wait(max(0.0, seconds)):
            raise Stopped


class Log:
    """하루 결과를 파일에 남긴다. 비밀번호와 쿠키는 남기지 않는다."""

    def __init__(self, folder: Path) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        self.folder, self.lock = folder, threading.Lock()

    def write(self, name: str, line: str) -> None:
        with self.lock, (self.folder / name).open("a", encoding="utf-8", newline="\n") as f:
            f.write(line + "\n")

    def row(self, name: str, *values) -> None:
        self.write(name, ",".join(str(value) for value in values))

    def request(self, at: float, name: str, status: int, ms: float) -> None:
        self.row("requests.csv", f"{at:.3f}", name, status, f"{ms:.1f}")

    def events(self, visit: dict, batch: list[dict], answer: dict) -> None:
        at = time.time_ns() // 1_000_000
        self.row("batches.csv", visit["id"], len(batch), answer["accepted"], answer["rejected"])
        for event in batch:
            self.write("events.jsonl", json.dumps(event | {"visit": visit["id"]}))
            # 어느 것이 거절됐는지는 알 수 없어, 모두 받은 묶음만 대조 대상으로 남긴다.
            if not answer["rejected"]:
                self.row("events.jsonl.sent.csv", event["event_id"], event["event_type"], at)

    def lost(self, visit: dict, batch: list[dict], status: int) -> None:
        self.row("lost.csv", visit["id"], len(batch), status)

    def search(self, visit: dict, scope: str, found: int, opened: int) -> None:
        self.row("searches.csv", visit["id"], scope, found, opened)

    def join(self, who: dict) -> None:
        self.row("joins.csv", f"{time.time():.0f}", who["email"], who["handle"])

    def touch(self, visit: dict, what: str, post_id: int) -> None:
        self.row("touches.csv", visit["account"], what, post_id)

    def visit(self, visit: dict, begin: float, end: float, result: str) -> None:
        self.row("visits.csv", visit["id"], visit["type"], f"{begin:.0f}", f"{end:.0f}", result)


class Guard:
    """요청 속도를 묶고, 서비스가 힘들어 보이면 전체를 멈춘다."""

    def __init__(self, config: dict, stopper: Stopper) -> None:
        self.config, self.stopper = config, stopper
        self.gap = 1 / config["max_requests_per_second"]
        self.recent: deque[tuple[float, bool, float]] = deque()
        self.lock, self.next, self.refused = threading.Lock(), 0.0, 0
        self.door_gap, self.door = 1 / config.get("logins_per_second", LOGINS_A_SECOND), 0.0
        self.door_lock = threading.Lock()

    def turn(self, name: str = "") -> None:
        if name in ("login", "signup"):
            # 로그인 순서를 기다리는 동안 일반 요청은 계속 보낸다.
            with self.door_lock:
                if self.stopper.event.wait(self.door - time.monotonic()):
                    raise Stopped
                self.request_turn()
                self.door = time.monotonic() + self.door_gap
        else:
            self.request_turn()

    def request_turn(self) -> None:
        with self.lock:
            now = time.monotonic()
            at = self.next = max(now, self.next + self.gap)
        if self.stopper.event.wait(at - now):
            raise Stopped

    def seen(self, status: int, ms: float) -> None:
        now = time.monotonic()
        # 지워진 글(404)은 실제 이용자도 겪는 일이라 실패로 세지 않는다.
        failed = status in (0, 401, 403, 429) or status >= 500
        with self.lock:
            self.recent.append((now, failed, ms))
            while self.recent[0][0] < now - WINDOW:
                self.recent.popleft()
            count = len(self.recent)
            if count < ENOUGH:
                return
            fails = sum(row[1] for row in self.recent) / count
            p95 = sorted(row[2] for row in self.recent)[int((count - 1) * 0.95)]
        if fails > self.config["stop_fail_ratio"]:
            self.stopper.stop(f"{AUTO} 최근 요청 {count}건 중 {fails:.0%} 실패")
        elif p95 > self.config["stop_p95_ms"]:
            self.stopper.stop(f"{AUTO} 최근 요청 {count}건의 p95가 {p95:.0f}ms")

    def login_refused(self) -> None:
        with self.lock:
            self.refused += 1
            enough = self.refused >= LOGIN_REFUSED_LIMIT
        if enough:
            self.stopper.stop("로그인이나 가입이 거절됨. 비밀번호를 확인하세요")


class Connection(http.client.HTTPSConnection):
    """내부 주소로 접속하면서 인증서는 서비스 이름으로 확인한다."""

    def __init__(self, name: str, address: str, port: int, context: ssl.SSLContext) -> None:
        super().__init__(name, port, timeout=TIMEOUT, context=context)
        self.address = address

    def connect(self) -> None:
        plain = socket.create_connection((self.address, self.port), self.timeout)
        self.sock = self._context.wrap_socket(plain, server_hostname=self.host)


def connect(config: dict) -> http.client.HTTPConnection:
    name, address, port = (config[key] for key in ("name", "address", "port"))
    if not config.get("plain_http"):
        return Connection(name, address, port, ssl.create_default_context())
    if address not in LOCAL:
        raise SystemExit("암호화하지 않은 접속은 이 PC의 시험 서버에만 쓸 수 있습니다.")
    return http.client.HTTPConnection(address, port, timeout=TIMEOUT)


class Members:
    """이미 가입한 가상 회원. 날이 바뀌거나 다시 켜도 또 가입하지 않게 파일에 둔다."""

    def __init__(self, path: Path) -> None:
        self.path, self.lock = path, threading.Lock()
        path.parent.mkdir(parents=True, exist_ok=True)
        self.emails = set(path.read_text(encoding="utf-8").split()) if path.exists() else set()

    def add(self, email: str) -> None:
        with self.lock:
            if email not in self.emails:
                self.emails.add(email)
                with self.path.open("a", encoding="utf-8", newline="\n") as f:
                    f.write(email + "\n")


class Client:
    """로그인한 회원 하나. 방문이 끝나도 쿠키를 남겨 다음 방문에 다시 로그인하지 않는다."""

    def __init__(
        self, config: dict, who: dict, password: str, guard: Guard, log: Log, members: Members
    ) -> None:
        self.config, self.who, self.password, self.members = config, who, password, members
        self.guard, self.log, self.cookie = guard, log, None

    def send(
        self, name: str, method: str, path: str, body=None, more: dict | None = None
    ) -> tuple[int, dict | None]:
        self.guard.turn(name)
        headers = {"Accept": "application/json", "User-Agent": "tmi-sim"} | (more or {})
        if self.cookie:
            headers["Cookie"] = self.cookie
        data = None
        if isinstance(body, tuple):  # 사진처럼 JSON이 아닌 것. (형식, 내용)
            headers["Content-Type"], data = body
        elif body is not None:
            data, headers["Content-Type"] = json.dumps(body).encode(), "application/json"
        at, began, status, answer = time.time(), time.perf_counter(), 0, None
        connection = connect(self.config)
        try:
            connection.request(method, path, data, headers)
            response = connection.getresponse()
            raw = response.read()
            status = response.status
            answer = json.loads(raw) if raw and status < 500 else None
            if name in ("login", "signup") and status in (200, 201):
                cookies = response.headers.get_all("Set-Cookie") or []
                self.cookie = "; ".join(cookie.split(";", 1)[0] for cookie in cookies)
        except ssl.SSLCertVerificationError as error:
            self.guard.stopper.stop(f"인증서를 확인할 수 없음: {error.verify_message}")
            raise Stopped from None
        except (OSError, http.client.HTTPException, ValueError):
            status, answer = 0, None
        finally:
            connection.close()
        ms = (time.perf_counter() - began) * 1000
        self.log.request(at, name, status, ms)
        self.guard.seen(status, ms)
        return status, answer

    def login(self) -> bool:
        body = {"email": self.who["email"], "password": self.password}
        status, me = self.send("login", "POST", "/api/auth/login", body)
        if status == 401:
            self.guard.login_refused()
        return status == 200

    def signup(self) -> bool:
        """처음 온 사람만 가입한다. 가입한 뒤 기록하지 못하고 죽었으면 로그인으로 이어 간다."""
        wanted = self.who["handle"]
        for handle in (wanted, *(f"{wanted[:17]}_{n}" for n in range(10, 13))):
            body = self.who | {"handle": handle, "password": self.password}
            status, answer = self.send(
                "signup", "POST", "/api/auth/signup", body | {"agreements": AGREEMENTS}
            )
            if status == 201:
                self.members.add(self.who["email"])
                self.log.join(self.who | {"handle": handle})
                return True
            code = (answer or {}).get("code")
            if code == "EMAIL_TAKEN":
                if self.login():
                    self.members.add(self.who["email"])
                    return True
                return False
            if code != "HANDLE_TAKEN":
                break
        if 400 <= status < 500:
            self.guard.login_refused()
        return False

    def enter(self) -> bool:
        return self.login() if self.who["email"] in self.members.emails else self.signup()

    def call(
        self, name: str, method: str, path: str, body=None, more: dict | None = None
    ) -> tuple[int, dict | None]:
        """more는 덧붙일 헤더."""
        if not self.cookie and not self.enter():
            return 0, None
        status, answer = self.send(name, method, path, body, more)
        if status == 401:
            self.cookie = None
            if self.login():
                return self.send(name, method, path, body, more)
        return status, answer


class FakeClient:
    """네트워크를 쓰지 않는 가짜 서비스. 응답 모양은 운영과 같고 내용은 지어낸다."""

    def __init__(self, clock: VirtualClock, log: Log, rng: random.Random, visit: dict) -> None:
        self.clock, self.log, self.rng = clock, log, rng
        self.newcomer = visit["member"] if visit["join"] else None
        # 지난 방문 뒤에 온 알림. 글 한두 개에 좋아요와 댓글이 붙은 정도로 지어낸다.
        at = (clock.now() - timedelta(minutes=5)).isoformat()
        self.alerts = [
            {
                "id": n, "type": kind, "target_type": "user" if kind == "follow" else "post",
                "target_id": n + 1, "read": False, "created_at": at, "actor": {"handle": f"writer{n}"},
            }
            for n, kind in enumerate(rng.choices(("like", "comment", "follow"), (7, 2, 1), k=rng.randint(0, 3)))
        ]  # fmt: skip

    def post(self, number: int) -> dict:
        rng = random.Random(f"fake-{number}")
        kind = rng.choices((None, "image", "video"), (35, 50, 15))[0]
        words = rng.sample(sum(plan_day.SEARCH_TERMS.values(), []), 3)
        return {
            "id": number,
            "title": f"{words[0]} 이야기",
            "excerpt": " ".join(words) * rng.randint(1, 8),
            "tags": words[:1],
            "created_at": (self.clock.now() - timedelta(hours=rng.expovariate(1 / 40))).isoformat(),
            "author": {"handle": f"writer{number % 300}"},
            "is_mine": False,
            "thumbnail_kind": kind,
            "liked_by_me": False,
            "bookmarked_by_me": False,
            "reposted_by_me": False,
        }

    def ad(self) -> dict:
        number = self.rng.randrange(1, 9)
        rng = random.Random(f"fake-ad-{number}")
        said = rng.sample(sum(plan_day.SEARCH_TERMS.values(), []), 3)
        return {
            "slot_index": 5,
            "impression_token": "fake",
            "creative": {
                "id": number,
                "headline": said[0],
                "body": " ".join(said),
                "landing": {"type": "profile", "handle": f"shop{number}"},
            },
            "post": {"id": 100_000 + number, "liked_by_me": False, "bookmarked_by_me": False},
        }

    def page(self, count: int) -> list[dict]:
        return [self.post(int(5000 * self.rng.random() ** 2) + 1) for _ in range(count)]

    def latest(self) -> list[dict]:
        """2분에 하나씩 글이 올라온다고 보고, 같은 때에는 모두에게 같은 글을 준다."""
        now = self.clock.now()
        newest = int(now.timestamp() // 120)
        return [
            self.post(n) | {"created_at": datetime.fromtimestamp(n * 120, UTC).isoformat()}
            for n in range(newest, newest - 20, -1)
        ]

    def call(
        self, name: str, method: str, path: str, body=None, more: dict | None = None
    ) -> tuple[int, dict | None]:
        if self.newcomer:
            at = self.clock.now().timestamp()
            self.log.request(at, "signup", 201, 200)
            self.log.row("joins.csv", f"{at:.0f}", self.newcomer["email"], self.newcomer["handle"])
            self.newcomer = None
        ms = self.rng.uniform(20, 120)
        self.log.request(self.clock.now().timestamp(), name, 200, ms)
        self.clock.sleep(ms / 1000)
        if name == "feed":
            ads = [self.ad()] if "ads=true" in path and self.rng.random() < 0.7 else []
            new = "tab=latest" in path and "cursor=" not in path
            return 200, {
                "items": self.latest() if new else self.page(20), "next_cursor": "next", "ads": ads,
            }  # fmt: skip
        if name == "search":
            found = self.page(self.rng.choice((0, 3, 20)))
            scope = "all" if "scope=all" in path else "other"
            more = "next" if "scope=posts" in path and len(found) == 20 else None
            return 200, {
                "counts": {"posts": len(found), "users": 0, "tags": 0},
                "items": [] if scope == "all" else found,
                "sections": {"posts": found[:5]},
                "next_cursor": more,
            }
        if name in ("post", "unfold"):
            post = self.post(int(path.rsplit("/", 1)[1]))
            kind = post.pop("thumbnail_kind")
            return 200, post | {"media": [{"kind": kind}] if kind else []}
        if name == "profile":
            return 200, {"handle": "me"}
        if name in ("alerts", "badge_alerts"):
            return 200, {"items": self.alerts, "unread_count": len(self.alerts)}
        if name == "read_alerts":
            self.alerts = [a for a in self.alerts if a["id"] not in body.get("ids", [a["id"]])]
            return 204, None
        if name in ("trend_tags", "my_tags"):
            return 200, {"items": [{"name": word} for word in ("카페", "여행", "운동", "독서")]}
        if name in ("tag_posts", "bookmarks"):
            return 200, {"items": self.page(20), "next_cursor": None}
        if name == "fix_comment":
            return 200, {"id": 1}
        if name in ("write", "comment", "reply", "report"):
            return 201, {"id": 1}
        if name == "events":
            return 202, {"accepted": len(body["events"]), "rejected": 0}
        return (
            (204, None)
            if method in ("PUT", "DELETE")
            else (200, {"items": [], "next_cursor": None})
        )


# ---- 계획 ----


def load_config(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def end_time(config: dict) -> float:
    """이 시각이 되면 진행 중인 방문까지 끝낸다."""
    return datetime.fromisoformat(config["until"]).timestamp()


PEAK_RAMP, PEAK_EVERY = 120, 420  # 초. 들어오는 데 걸리는 시간, 다음 방문 간격(방문은 평균 8분)


def add_peaks(visits: list[dict], day: date, peaks: list[dict], seed: int) -> None:
    """정한 시각에 여러 명이 한꺼번에 들어와 정한 시간 동안 머문다. 동시 접속 한계를 볼 때 쓴다.

    한 사람이 이어서 여러 번 방문하므로 동시 접속이 people에 가깝게 유지된다. 글은 쓰지 않는다.
    """
    joining = {visit["account"] for visit in visits if visit["join"]}
    first: dict[int, dict] = {}
    for visit in visits:
        first.setdefault(visit["account"], visit)
    for number, peak in enumerate(peaks):
        at = datetime.fromisoformat(peak["at"])
        if at.date() != day:
            continue
        rng = random.Random(f"{seed}-peak-{peak['at']}")
        people = sorted(first.keys() - joining)
        rng.shuffle(people)
        for account in people[: peak["people"]]:
            start = at.timestamp() + rng.uniform(0, PEAK_RAMP)
            for turn in range(max(1, round(peak["minutes"] * 60 / PEAK_EVERY))):
                visit = json.loads(json.dumps(first[account]))
                visit["id"] = f"{visit['id'].rsplit('-', 1)[0]}-k{number}{turn:02d}"
                visit["start"] = start + turn * PEAK_EVERY
                if visit.get("social"):
                    visit["social"]["post"] = False
                visits.append(visit)
    visits.sort(key=lambda visit: (visit["start"], visit["id"]))


COMPANY_HOURS = (7.6, 12.5, 19.4, 23.4)  # 회사 계정이 들르는 때
COMPANY_ACCOUNT = 1_000_000  # 회원 번호와 겹치지 않게 뒤에서 매긴다


def add_companies(
    visits: list[dict], day: date, first: date, seed: int, file="advertisers.json", before: int = 0
) -> int:
    """가상 회사도 회원처럼 들러 글을 쓰고 댓글에 답한다. first부터 하루에 하나씩 준비한 글을 올린다.

    회사 묶음(file)마다 시작하는 날이 다를 수 있다. before는 앞 묶음까지의 회사 수이고, 이 묶음까지의 수를 준다.
    """
    midnight = datetime(day.year, day.month, day.day, tzinfo=plan_day.KST).timestamp()
    rows = json.loads(Path(__file__).with_name(file).read_text(encoding="utf-8"))
    if day < first:
        return before + len(rows)
    for number, row in enumerate(rows, before):
        rng = random.Random(f"{seed}-company-{row['handle']}-{day}")
        turn = (day - first).days
        for order, hour in enumerate(COMPANY_HOURS):
            writes = order == (len(COMPANY_HOURS) - 1 if not turn else 0)
            visit = {
                "id": f"{day:%m%d}-C{number:06d}-{order + 1}",
                "account": COMPANY_ACCOUNT + number,
                "member": {
                    "email": f"{row['handle']}@sim.tmi.invalid",
                    "handle": row["handle"],
                    "nickname": row["name"],
                },
                "join": False,
                "start": midnight + (hour + rng.random() / 3) * 3600,
                "type": "TALKER",
                "interest": row["interest"],
                "device": "desktop",
                "tab": "latest",
                "views": rng.randint(8, 16),
                "queries": [],
                "social": {
                    "comments": 0.3, "post": False, "answer": 0.9,
                    "topic": row["field"], "casual": False,
                },
            }  # fmt: skip
            if writes and 0 <= turn < len(row["posts"]):
                visit["say"], visit["social"]["post"] = row["posts"][turn], True
            visits.append(visit)
    visits.sort(key=lambda visit: (visit["start"], visit["id"]))
    return before + len(rows)


def squeeze(visits: list[dict], day: date, begin: float, end: float) -> None:
    """하루 계획을 begin시부터 end시 사이로 줄여 넣는다. 순서와 할 일은 그대로고 간격만 좁아진다.

    짧은 시간에 모든 회원과 행동을 한 번씩 겪어 볼 때 쓴다. 같은 사람의 앞 방문이 안 끝났으면 run이 기다린다.
    """
    if not visits:
        return
    midnight = datetime(day.year, day.month, day.day, tzinfo=plan_day.KST).timestamp()
    first, last = (pick(visit["start"] for visit in visits) for pick in (min, max))
    for visit in visits:
        done = (visit["start"] - first) / max(1, last - first)
        visit["start"] = midnight + (begin + (end - begin) * done) * 3600


def add_night(visits: list[dict], day: date, hours: dict[str, int], seed: int) -> None:
    """밤에 깨어 있는 사람. 계획표는 7시부터라 새벽이 빈다. {"0": 6}은 0시대에 여섯 번이라는 뜻이다.

    이미 가입한 사람만, 그날의 다른 방문과 30분 넘게 떨어진 때에 온다. 짧게 보고 글은 쓰지 않는다.
    """
    midnight = datetime(day.year, day.month, day.day, tzinfo=plan_day.KST).timestamp()
    rng = random.Random(f"{seed}-night-{day}")
    joining = {visit["account"] for visit in visits if visit["join"]}
    busy, first = defaultdict(list), {}
    for visit in visits:
        busy[visit["account"]].append(visit["start"])
        first.setdefault(visit["account"], visit)
    people = sorted(first.keys() - joining)
    for hour, count in sorted(hours.items(), key=lambda pair: int(pair[0])):
        for number in range(count):
            start = midnight + (int(hour) + rng.random()) * 3600
            free = [a for a in people if all(abs(start - other) > 1800 for other in busy[a])]
            if not free:
                continue
            visit = json.loads(json.dumps(first[rng.choice(free)]))
            busy[visit["account"]].append(start)
            visit |= {
                "id": f"{visit['id'].rsplit('-', 1)[0]}-n{hour}{number:02d}",
                "start": start,
                "views": max(5, visit["views"] // 2),
                "queries": visit["queries"][:1],
            }
            if visit.get("social"):
                visit["social"]["post"] = False
            visits.append(visit)
    visits.sort(key=lambda visit: (visit["start"], visit["id"]))


def without_leavers(visits: list[dict], config: dict, day: date) -> list[dict]:
    """leave의 비율만큼은 며칠 다니다 오지 않는다. 마지막 날에는 한 번만 들른다.

    누가 언제 떠나는지는 회원마다 정해져 있어 날이 바뀌어도 같고, 떠난 회원은 돌아오지 않는다.
    """
    days = sorted((date.fromisoformat(text), n) for text, n in config["days"].items())
    last: dict[int, date | None] = {}
    for account in {visit["account"] for visit in visits}:
        rng = random.Random(f"leave-{config['seed']}-{account}")
        joined = next(at for at, n in days if n > account)
        leaves = rng.random() < config["leave"]
        last[account] = joined + timedelta(rng.randint(*LEAVE_AFTER) - 1) if leaves else None
    out, seen = [], set()
    for visit in visits:
        end = last[visit["account"]]
        if end and (day > end or day == end and visit["account"] in seen):
            continue
        seen.add(visit["account"])
        out.append(visit)
    return out


def addon(config: dict):
    """이 컴퓨터에만 두는 추가 동작(addon.py의 주소). prepare()와 Visitor가 있다. 적지 않으면 쓰지 않는다."""
    path = config.get("addon")
    if not path:
        return None
    if "addon" not in sys.modules:
        sys.path.append(str(Path(path).expanduser().parent))
    return importlib.import_module("addon")


def followed(root: Path, day: date) -> list[tuple[str, str]]:
    """어제까지 이 실행기가 팔로우했고 아직 취소하지 않은 (회원, 상대)."""
    now: dict[tuple[str, str], bool] = {}
    for path in sorted((root / "state").glob("20??-??-??")):
        if path.name < day.isoformat():
            for row in rows(path, "said.csv"):
                if row[1] in ("follow", "unfollow"):
                    now[row[0].split("-")[1], row[3]] = row[1] == "follow"
    return [pair for pair, on in now.items() if on]


def add_unfollows(
    visits: list[dict], pairs: list[tuple[str, str]], conf: dict, day: date, seed: int
) -> None:
    """전에 맺은 팔로우 중 하루에 rate만큼을 오늘 방문에서 취소한다. 앞의 keep명은 취소하지 않는다."""
    mine: dict[str, list[dict]] = defaultdict(list)
    for visit in visits:
        if conf.get("keep", 0) <= visit["account"] < COMPANY_ACCOUNT:
            mine[visit["id"].split("-")[1]].append(visit)
    for who, handle in pairs:
        rng = random.Random(f"unfollow-{seed}-{day}-{who}-{handle}")
        if who in mine and rng.random() < conf["rate"]:
            rng.choice(mine[who]).setdefault("unfollow", []).append(handle)


def day_plan(config: dict, day: date) -> list[dict]:
    """days의 숫자는 그날까지 가입한 누적 인원이다. 전날보다 늘어난 만큼이 오늘 가입한다."""
    people = config["days"].get(day.isoformat())
    if not people:
        return []
    personas = plan_day.load("personas_v2.csv")
    if len(personas) - TRIAL_PEOPLE < people:
        raise SystemExit(f"{people}명은 많습니다. {len(personas) - TRIAL_PEOPLE}명까지 됩니다.")
    before = [n for text, n in config["days"].items() if text < day.isoformat()]
    holidays = {date.fromisoformat(text) for text in config["holidays"]}
    visits = plan(
        personas[:people], day, holidays, config["seed"], max(before, default=0),
        config.get("stay", 0), config.get("social", 0),
    )  # fmt: skip
    if config.get("night"):
        add_night(visits, day, config["night"], config["seed"])
    if config.get("peaks"):
        add_peaks(visits, day, config["peaks"], config["seed"])
    if config.get("leave"):
        visits = without_leavers(visits, config, day)
    if config.get("life"):
        visits = life.apply(visits, personas[:people], config["life"], day, holidays, config)
    if config.get("groups"):  # 밤 방문을 뽑은 뒤에 바꿔야 다른 회원의 계획이 그대로다
        visits = groups.apply(visits, personas[:people], config["groups"], day, holidays, config)
    trends.in_season(visits, day, config["seed"])
    if config.get("trends"):
        trends.mix(visits, trends.load(), config["seed"], words.BOOK.has)
    if config.get("memory"):
        for visit in visits:
            visit["who"] = personas[visit["account"]]["persona_id"]
    if config.get("ads"):
        add_ads(visits, personas, plan_day.load("ad_traits.csv"))
        for visit in visits:
            visit["ad_effects"] = config.get("ad_effects")
    if more := addon(config):
        more.prepare(visits, personas, config, day)
    if firms := config.get("companies"):
        firms = {"advertisers.json": firms} if isinstance(firms, str) else firms
        count = 0
        for file, first in firms.items():
            first = date.fromisoformat(first)
            count = add_companies(visits, day, first, config["seed"], file, count)
    if config.get("reports"):
        cases.add(visits, day, config["reports"], config["seed"], PHRASES)
    if config.get("badges"):
        for visit in visits:
            visit["badges"] = True
    if config.get("interest"):
        for visit in visits:
            visit["taste"] = True
    if (card := config.get("new_card")) and day >= date.fromisoformat(card):
        for visit in visits:
            visit["card"] = True
    if (look := config.get("interest_look")) and day >= date.fromisoformat(look):
        for visit in visits:
            visit["look"] = True
    if hours := config.get("squeeze", {}).get(day.isoformat()):
        squeeze(visits, day, *hours)
    return [visit for visit in visits if visit["start"] < end_time(config)]


def abilities(config: dict) -> list[str]:
    """배포된 서비스에 있는 기능. 읽지 못하면 새 기능 없이 돈다."""
    api, connection = None, connect(config)
    try:
        connection.request("GET", "/openapi.json", headers={"User-Agent": "tmi-sim"})
        response = connection.getresponse()
        if response.status == 200:
            api = json.loads(response.read())
    except (OSError, http.client.HTTPException, ValueError) as error:
        print(f"API 목록을 읽지 못해 새 기능은 끕니다: {type(error).__name__}", flush=True)
    finally:
        connection.close()
    return features.find(api, config.get("off", []))


def check(config: dict) -> str:
    """보내지 않고 설정과 오늘·내일 계획, 켤 기능을 본다. 새 코드를 설치하기 전에도 부른다."""
    today, lines = datetime.now(plan_day.KST).date(), []
    words.BOOK = words.Book(PHRASES)
    if config.get("talks"):
        check_talks(config["talks"])
        import websockets  # noqa: F401
    for day in (today, today + timedelta(1)):
        visits = day_plan(config, day)
        people = len({visit["account"] for visit in visits})
        lines.append(f"{day} 방문 {len(visits):,}번, {people:,}명")
    lines.append("켤 기능: " + (", ".join(abilities(config)) or "없음"))
    return "\n".join(lines)


def dry_run(config: dict, day: date, root: Path) -> Path:
    words.BOOK = words.Book(PHRASES)
    folder = root / "state" / f"dry-{day}"
    if folder.exists():
        folder = root / "state" / f"dry-{day}-{int(time.time())}"
    log = Log(folder)
    memory.MEMORY = memory.Memory(folder / "memory", PHRASES) if config.get("memory") else None
    cases.POSTED = cases.Posted(folder / "cases.json") if config.get("reports") else None
    visitor = getattr(addon(config), "Visitor", Visitor)
    if config.get("groups"):
        for row in groups.rows(plan_day.load("personas_v2.csv"), config["groups"], day):
            log.row("groups.csv", *row)
    visits = day_plan(config, day)
    can = [name for name in features.KNOWN if name not in config.get("off", [])]
    for visit in visits:
        visit["can"] = can  # 서비스에 새 기능이 모두 배포됐다고 본다
    for row in life.rows(visits):
        log.row("life.csv", *row)
    ads_today: dict[int, Counter[int]] = defaultdict(Counter)
    for visit in visits:  # 다시 오기로 한 방문이 뒤에 더해진다
        visit["ads_today"] = ads_today[visit["account"]]
        clock = VirtualClock(visit["start"])
        client = FakeClient(clock, log, random.Random(f"fake-{visit['id']}"), visit)
        visitor(visit, client, clock, log).run()
        log.visit(visit, visit["start"], clock.now().timestamp(), "done")
        if back := visit.get("life") and life.come_back(visit, clock.now().timestamp(), visits):
            visits.append(back)
            log.row("life.csv", *life.rows([back])[0])
    return folder


# ---- 실행 ----


def read_password() -> str:
    if not PASSWORD_FILE.exists():
        raise SystemExit("비밀번호가 없습니다. 먼저 python3 live.py password를 실행하세요.")
    if os.name == "posix" and stat.S_IMODE(PASSWORD_FILE.stat().st_mode) & 0o077:
        raise SystemExit(
            f"{PASSWORD_FILE}을 다른 사용자가 읽을 수 있습니다. chmod 600이 필요합니다."
        )
    return PASSWORD_FILE.read_text(encoding="utf-8").strip()


def save_password() -> None:
    password = getpass("가상 회원이 가입할 때 쓸 비밀번호(새로 정함, 8자 이상): ")
    if not 8 <= len(password) <= 64 or password != getpass("한 번 더: "):
        raise SystemExit("8~64자가 아니거나 서로 다릅니다. 저장하지 않았습니다.")
    PASSWORD_FILE.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    PASSWORD_FILE.unlink(missing_ok=True)
    with os.fdopen(os.open(PASSWORD_FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
        f.write(password + "\n")
    print(f"저장함: {PASSWORD_FILE}")


class Lock:
    """한 번에 하나만 돈다. 프로세스가 죽으면 운영체제가 풀어 준다."""

    def __init__(self, path: Path) -> None:
        self.file = path.open("a+")

    def take(self) -> bool:
        try:
            if os.name == "nt":
                import msvcrt

                self.file.seek(0)
                msvcrt.locking(self.file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(self.file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return False
        return True


def run(
    config: dict,
    root: Path,
    password: str,
    stopper: Stopper,
    visits: list[dict] | None = None,
) -> str:
    """오늘 계획이 끝날 때까지 돈다. 중간에 죽으면 다음에 이어서 하되, 시작한 방문은 되풀이하지 않는다."""
    day = datetime.now(plan_day.KST).date()
    words.BOOK = words.Book(PHRASES, root / "state/used-phrases.txt")
    memory.MEMORY = memory.Memory(root / "state/memory", PHRASES) if config.get("memory") else None
    cases.POSTED = cases.Posted(root / "state/cases.json") if config.get("reports") else None
    # 트렌드는 하루에도 바뀌므로 미리 섞지 않고 방문을 시작할 때 그때의 것을 섞는다.
    follow = bool(config.get("trends") and config["days"].get(day.isoformat()))
    if follow:
        trends.refresh(root)  # 코드 폴더는 설치할 때마다 바뀌므로 data에 모은다
    visits = day_plan(config | {"trends": False}, day) if visits is None else visits
    if not visits:
        return "오늘은 실행하는 날이 아님"
    if config.get("unfollow"):
        add_unfollows(visits, followed(root, day), config["unfollow"], day, config["seed"])
    folder = root / "state" / day.isoformat()
    log, guard, clock = Log(folder), Guard(config, stopper), RealClock(stopper)
    # 다음 방문이나 재시작 뒤에도 취소한 글에는 다시 누르지 않는다.
    undone: dict[int, set[int]] = defaultdict(set)
    for path in (root / "state").glob("????-??-??/touches.csv"):
        for account, action, post_id in rows(path.parent, path.name):
            if action in ("undislike", "unlike", "unbookmark", "unrepost"):
                undone[int(account)].add(int(post_id))
    ads_today: dict[str, Counter[int]] = defaultdict(Counter)  # 다시 켜도 이어서 센다
    for visit_id, creative, *_ in rows(folder, "ads.csv"):
        ads_today[visit_id.split("-")[1]][int(creative)] += 1
    claimed = folder / "claimed.txt"
    done = set(claimed.read_text(encoding="utf-8").split()) if claimed.exists() else set()
    waiting = deque(visit for visit in visits if visit["id"] not in done)
    conf, rooms = config.get("talks"), Rooms(root / "state/rooms.json")
    until = end_time(config) if "until" in config else float("inf")
    joined = plan_day.load("personas_v2.csv")[: config["days"].get(day.isoformat()) or 0]
    ready = cast(PHRASES, joined) if conf else {}
    grouped = groups.people(config["groups"]) if groups.started(config.get("groups"), day) else {}
    others = [visit for visit in visits if visit["account"] not in grouped]
    talks = (
        plan_talks(others, conf, rooms.known, config["seed"], day, until, ready, time.time())
        if conf
        else []
    )
    talks = [talk for talk in talks if talk["id"] not in done]
    if grouped:
        # 전부터 있던 방에 묶음의 회원이 있으면 그 방은 쉰다.
        talks = [t for t in talks if not any(p["account"] in grouped for p in t["people"])]
        if not (folder / "groups.csv").exists():
            for row in groups.rows(joined, config["groups"], day):
                log.row("groups.csv", *row)
    if not (folder / "life.csv").exists():
        for row in life.rows(visits):
            log.row("life.csv", *row)
    if not waiting and not talks:
        return ""  # 다 마친 뒤에도 cron은 매분 부른다
    can = abilities(config)
    config = config | {"can": can}
    if conf and conf.get("photos"):
        config["talks"] = conf | {"photos": str(root / conf["photos"])}
    for visit in waiting:
        visit["can"] = can
    print(
        f"{datetime.now():%F %T} 시작, 남은 방문 {len(waiting)}번, 켠 기능 {', '.join(can) or '없음'}",
        flush=True,
    )
    visits_end = end_time(config) if "until" in config else None
    members = Members(root / "state/members.txt")
    clients: dict[int, Client] = {}
    clients_lock = threading.Lock()

    def client_of(account: int, who: dict) -> Client:
        with clients_lock:
            if account not in clients:
                clients[account] = Client(config, who, password, guard, log, members)
            return clients[account]

    manager = TalkManager(talks, rooms, client_of, config, log, clock, stopper, done)
    active: dict[int, threading.Thread] = {}

    visitor = getattr(addon(config), "Visitor", Visitor)

    returning: deque[dict] = deque()  # 반응을 받아 다시 오기로 한 방문. 다시 켜면 잊는다

    def work(visit: dict) -> None:
        begin, result = time.time(), "error"
        try:
            visit["undone"] = undone[visit["account"]]
            visit["ads_today"] = ads_today[visit["id"].split("-")[1]]
            visitor(visit, clients[visit["account"]], clock, log).run()
            result = "done"
            if visit.get("back"):
                returning.append(visit)
        except Stopped:
            result = "stopped"
        except Exception as error:  # 한 방문의 오류가 나머지를 멈추지 않게 한다
            log.row("errors.csv", visit["id"], type(error).__name__, str(error)[:200])
        finally:
            log.visit(visit, begin, time.time(), result)

    ended, hot, looked = False, trends.load(saved=root) if follow else [], time.time()
    while (waiting or active or manager.busy) and not stopper.check():
        if visits_end is not None and time.time() >= visits_end:
            ended = True
            stopper.event.set()
            break
        (root / "heartbeat").write_text(str(int(time.time())), encoding="utf-8")
        active = {account: thread for account, thread in active.items() if thread.is_alive()}
        while returning:
            if back := life.come_back(returning.popleft(), time.time(), visits):
                visits.append(back)
                log.row("life.csv", *life.rows([back])[0])
                waiting = deque(sorted([*waiting, back], key=lambda visit: visit["start"]))
        begun = 0
        for visit in list(waiting):
            now = time.time()
            if visit["start"] > now or len(active) >= config["max_visits"]:
                break
            if begun >= config.get("starts_per_second", STARTS_A_SECOND):
                break
            if visit["account"] in active and visit["start"] > now - LATE:
                continue  # 같은 사람의 앞 방문이 끝나기를 기다린다
            waiting.remove(visit)
            log.write("claimed.txt", visit["id"])
            if visit["start"] < now - LATE:
                log.visit(visit, now, now, "missed")
                continue
            account = visit["account"]
            if account < COMPANY_ACCOUNT:
                trends.mix([visit], hot, config["seed"], words.BOOK.has)
            client_of(account, visit["member"])
            active[account] = threading.Thread(target=work, args=(visit,), daemon=True)
            active[account].start()
            begun += 1
        manager.tick()
        if follow and time.time() - looked > TREND_SECONDS:
            hot, looked = trends.load(saved=root), time.time()
            threading.Thread(target=trends.refresh, args=(root,), daemon=True).start()
        stopper.event.wait(1)
    for thread in [*active.values(), *manager.running.values()]:
        thread.join(TIMEOUT + 5)
    if ended:
        return "정해 둔 종료 시각이 되어 끝냄"
    return "멈춤" if stopper.event.is_set() else "오늘 계획을 마침"


def test_visits(people: int) -> list[dict]:
    """지금부터 2분 동안 차례로 들어와 짧게 보고 나가는 방문."""
    personas, now = plan_day.load("personas_v2.csv")[-people:], time.time()
    stamp, out = datetime.now(plan_day.KST).strftime("%m%d%H%M%S"), []
    for n, p in enumerate(personas):
        rng = random.Random(f"test-{stamp}-{n}")
        out.append(
            {
                "id": f"test{stamp}-{p['persona_id']}-1",
                "account": n,
                "member": member(p),
                "join": True,
                "start": now + n * 120 / len(personas),
                "type": p["활동_유형"],
                "interest": p["관심사_클러스터"],
                "device": rng.choice(("mobile", "desktop")),
                "tab": rng.choice(("recommended", "recommended", "latest")),
                "views": rng.randint(12, 20),
                "queries": [plan_day.search_query(rng, p)],
            }
        )
    return out


def activity_count(config: dict) -> int | None:
    """행동 토픽에 지금까지 쌓인 건수. Kafbat이 답하지 않으면 None."""
    try:
        with urllib.request.urlopen(config["activity_topic"], timeout=10) as response:
            return sum(part["offsetMax"] for part in json.load(response)["partitions"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def test(config: dict, root: Path, password: str, people: int) -> str:
    """기록과 STOP 파일을 따로 두어 주말 실행과 섞이지 않는다."""
    place = root / "state" / f"test-{datetime.now(plan_day.KST):%m%d-%H%M%S}"
    place.mkdir(parents=True)
    before = activity_count(config)
    stopper = Stopper(place)
    trial = {key: value for key, value in config.items() if key != "until"}
    result = run(trial, place, password, stopper, test_visits(people))
    folder = next(path for path in (place / "state").iterdir() if path.is_dir())
    lines = [report(folder), "", f"결과: {result}"]
    if stopper.file.exists():
        lines.append("멈춘 이유: " + stopper.file.read_text(encoding="utf-8").strip())
    print("Kafka 도착 건수를 확인하려고 45초 기다립니다.", flush=True)
    time.sleep(45)  # Kafbat은 건수를 30초마다 새로 읽는다
    after = activity_count(config)
    accepted = sum(int(row[2]) for row in rows(folder, "batches.csv"))
    if before is None or after is None:
        lines.append("Kafka: Kafbat이 답하지 않아 확인하지 못함")
    else:
        lines.append(
            f"Kafka 행동 토픽: {before:,} → {after:,}건 (서비스가 받은 행동 {accepted:,}건)"
        )
        # 좋아요와 저장은 발행기가 따로 보내므로, 조금 늘었다고 행동이 도착한 것은 아니다.
        if after - before < accepted * 0.9:
            lines.append("  → 받은 만큼 늘지 않음. 백엔드에 Kafka 설정이 없는 것으로 보입니다")
    return "\n".join(lines)


def healthy(config: dict) -> bool:
    """비회원으로 피드를 세 번 열어 모두 제때 답하는지 본다."""
    for _ in range(3):
        began = time.perf_counter()
        connection = connect(config)
        try:
            connection.request(
                "GET", "/api/feed?tab=recommended", headers={"User-Agent": "tmi-sim"}
            )
            response = connection.getresponse()
            response.read()
            if response.status != 200:
                return False
        except (OSError, http.client.HTTPException):
            return False
        finally:
            connection.close()
        if (time.perf_counter() - began) * 1000 > config["stop_p95_ms"]:
            return False
    return True


def resume(config: dict, root: Path) -> bool:
    """서비스 때문에 스스로 멈춘 것만 다시 켠다. 사람이 멈췄거나 로그인·인증서 문제면 그대로 둔다."""
    text = (root / "STOP").read_text(encoding="utf-8")
    now = datetime.now()
    if AUTO not in text or now - datetime.fromisoformat(text[:19]) < timedelta(
        minutes=REST_MINUTES
    ):
        return False
    today = [
        line
        for line in (root / "stops.log").read_text(encoding="utf-8").splitlines()
        if AUTO in line and line.startswith(f"{now:%F}")
    ]
    if len(today) >= AUTO_STOPS_A_DAY or not healthy(config):
        return False
    (root / "STOP").unlink()
    return True


def watch(config: dict, root: Path) -> str:
    """cron이 10분마다 부른다. 멈춘 이유나 지금 상태를 한 줄로 준다."""
    if time.time() >= end_time(config):
        return "정해 둔 기간이 끝남"
    stop = root / "STOP"
    if stop.exists():
        if resume(config, root):
            return "서비스가 정상으로 돌아와 다시 시작함"
        return "멈춰 있음: " + stop.read_text(encoding="utf-8").strip()
    if shutil.disk_usage(root).free < 1024**3:
        Stopper(root).stop("디스크가 1GB보다 적게 남음")
        return "멈춤: 디스크 부족"
    now = datetime.now(plan_day.KST)
    visits = day_plan(config, now.date())
    if not visits:
        return "오늘은 실행하는 날이 아님"
    folder = root / "state" / now.date().isoformat()
    claimed = folder / "claimed.txt"
    started = len(claimed.read_text(encoding="utf-8").split()) if claimed.exists() else 0
    beat = root / "heartbeat"
    age = time.time() - float(beat.read_text()) if beat.exists() else float("inf")
    state = (
        "정상" if age < HEARTBEAT_LIMIT or started == len(visits) else "경고: 실행기가 돌지 않음"
    )
    return f"{state}, 시작한 방문 {started}/{len(visits)}"


# ---- 결과 ----


def rows(folder: Path, name: str) -> list[list[str]]:
    path = folder / name
    if not path.exists():
        return []
    with path.open(encoding="utf-8", newline="") as f:
        return list(csv.reader(f))


def p95(values: list[float]) -> float:
    return sorted(values)[int((len(values) - 1) * 0.95)] if values else 0


def busiest(spans: list[tuple[float, float]]) -> int:
    """동시에 진행된 방문의 최대 수."""
    now = most = 0
    for _, step in sorted([(a, 1) for a, _ in spans] + [(b, -1) for _, b in spans]):
        now += step
        most = max(most, now)
    return most


def ad_summary(ads: list[list[str]]) -> list[str]:
    if not ads:
        return []
    did = Counter(act for row in ads for act in row[5].split("+"))
    lines = [
        f"광고 {len(ads):,}번 보임, 1초 이상 {did['viewed']:,}번, 누름 {did['clicked']:,}번"
        f"(잘못 누름 {did['slipped']:,}번 따로), 숨김 {did['hidden']:,}번, "
        f"좋아요 {did['like']:,}개, 저장 {did['bookmark']:,}개, 댓글 {did['comment']:,}개"
    ]
    for name, flag in (("관심사에 맞는 광고", "1"), ("맞지 않는 광고", "0")):
        some = [row[5].split("+") for row in ads if row[3] == flag and "viewed" in row[5]]
        if some:
            clicks = sum("clicked" in acts for acts in some)
            lines.append(
                f"  {name}: 본 것 {len(some):,}번 중 {clicks:,}번 누름({clicks / len(some):.1%})"
            )
    return lines


def peak_summary(visits: list[list[str]], requests: list[list[str]]) -> list[str]:
    """피크마다 실제 동시 접속과 그때의 응답. 들어오는 2분은 빼고 잰다."""
    groups: dict[str, list[tuple[float, float]]] = defaultdict(list)
    for row in visits:
        turn = re.fullmatch(r".*-k(\d+)\d\d", row[0])
        if turn and row[4] != "missed":
            groups[turn[1]].append((float(row[2]), float(row[3])))
    lines = []
    for _, spans in sorted(groups.items()):
        begin, end = min(a for a, _ in spans), max(b for _, b in spans)
        inside = [row for row in requests if begin + PEAK_RAMP <= float(row[0]) <= end]
        if not inside:
            continue
        minutes = Counter(int(float(row[0]) // 60) for row in inside)
        failed = sum(int(r[2]) in (0, 401, 403, 429) or int(r[2]) >= 500 for r in inside)
        now = [(float(r[2]), float(r[3])) for r in visits if r[4] != "missed"]
        most = busiest([(a, b) for a, b in now if a <= end and b >= begin])
        times = [float(row[3]) for row in inside]
        lines.append(
            f"피크 {datetime.fromtimestamp(begin, plan_day.KST):%H:%M}~"
            f"{datetime.fromtimestamp(end, plan_day.KST):%H:%M} 동시 최대 {most}명, "
            f"가장 바쁜 1분 초당 {max(minutes.values()) / 60:.1f}건, "
            f"응답 p50 {median(times):.0f}ms p95 {p95(times):.0f}ms, 실패 {failed}/{len(inside):,}"
        )
    return lines


def report(folder: Path) -> str:
    visits, requests = rows(folder, "visits.csv"), rows(folder, "requests.csv")
    if not visits:
        return f"{folder.name}: 기록 없음"
    results = Counter(row[4] for row in visits)
    who = {row[0]: row[1] for row in visits}
    lines = [
        f"# {folder.name}",
        f"방문 {len(visits):,}번 ({', '.join(f'{k} {v:,}' for k, v in results.items())}), "
        f"이용자 {len({key.rsplit('-', 1)[0] for key in who}):,}명, "
        f"동시 최대 {busiest([(float(r[2]), float(r[3])) for r in visits])}번",
    ]
    joins = [float(row[0]) for row in rows(folder, "joins.csv")]
    if joins:
        by_hour = Counter(datetime.fromtimestamp(at, plan_day.KST).hour for at in joins)
        when = ", ".join(f"{h:02d}시 {by_hour[h]}" for h in sorted(by_hour))
        lines.append(f"신규 가입 {len(joins):,}명 ({when})")
    minutes = Counter(int(float(row[0]) // 60) for row in requests)
    hours = Counter(datetime.fromtimestamp(float(r[2]), plan_day.KST).hour for r in visits)
    if requests:
        top = max(minutes.values())
        lines.append(f"요청 {len(requests):,}건, 가장 바쁜 1분 {top}건(초당 {top / 60:.1f}건)")
    lines += peak_summary(visits, requests)
    lines += ["", "요청          건수    실패   p95"]
    kinds: dict[str, list[tuple[int, float]]] = defaultdict(list)
    for _, name, status, ms in requests:
        kinds[name].append((int(status), float(ms)))
    for name, got in sorted(kinds.items()):
        failed = sum(status in (0, 401, 403, 429) or status >= 500 for status, _ in got)
        lines.append(f"{name:<12}{len(got):>6,}{failed:>8,}{p95([ms for _, ms in got]):>6.0f}ms")

    events: Counter[str] = Counter()
    leave: Counter[str] = Counter()
    dwell: dict[str, list[int]] = defaultdict(list)
    path = folder / "events.jsonl"
    if path.exists():
        with path.open(encoding="utf-8") as f:
            for event in map(json.loads, f):
                events[event["event_type"]] += 1
                body = event["payload"]
                if event["event_type"] == "post.exposed" and body["surface"] != "post_detail":
                    leave[body["exit_reason"]] += 1
                    dwell[who.get(event["visit"], "?")].append(body["visible_ms"])
    refused = sum(int(row[3]) for row in rows(folder, "batches.csv"))
    lost = sum(int(row[1]) for row in rows(folder, "lost.csv"))
    lines += [
        "",
        f"행동 이벤트 {sum(events.values()):,}건, 거절 {refused:,}건, 전송 포기 {lost:,}건",
    ]
    lines += [f"  {kind} {count:,}" for kind, count in sorted(events.items())]
    lines.append("  피드를 떠난 이유: " + ", ".join(f"{k} {v:,}" for k, v in leave.most_common()))
    searches = rows(folder, "searches.csv")
    opened = sum(row[3] != "0" for row in searches)
    lines.append(f"검색 {len(searches):,}번, 결과 글을 연 검색 {opened:,}번")
    touches = Counter(row[1] for row in rows(folder, "touches.csv"))
    lines.append(
        f"좋아요 {touches['like']:,}개, 저장 {touches['bookmark']:,}개, "
        f"리포스트 {touches['repost']:,}개"
    )
    lines.append(
        f"관심 없음 {touches['dislike']:,}개, 관심 없음 되돌리기 {touches['undislike']:,}개, "
        f"좋아요 취소 {touches['unlike']:,}개, 저장 취소 {touches['unbookmark']:,}개, "
        f"리포스트 취소 {touches['unrepost']:,}개"
    )
    if tastes := [[int(n) for n in row[1:]] for row in rows(folder, "tastes.csv")]:
        seen, other, *acts = map(sum, zip(*tastes, strict=True))
        rates = (
            f"{name} {100 * mine / max(1, seen):.1f}% 대 {100 * rest / max(1, other):.1f}%"
            for name, mine, rest in zip(
                ("좋아요", "저장", "댓글"), acts[::2], acts[1::2], strict=True
            )
        )
        lines.append(
            f"자세히 본 피드 글 중 관심사 글 {100 * seen / max(1, seen + other):.1f}%. "
            f"관심사 글 대 그 밖의 글: {', '.join(rates)}"
        )
    said = Counter(row[1] for row in rows(folder, "said.csv"))
    if said:
        names = {"write": "글", "comment": "댓글", "reply": "답글", "follow": "팔로우"}
        if said["unfollow"]:
            names["unfollow"] = "팔로우 취소"
        if said["promote"]:
            names["promote"] = "광고 신청"
        lines.append(", ".join(f"{name} {said[key]:,}개" for key, name in names.items()))
    lines += ad_summary(rows(folder, "ads.csv"))
    lines += life.summary(rows(folder, "life.csv"), visits)
    lines += groups.summary(rows(folder, "groups.csv"), visits, rows(folder, "said.csv"))
    lines += talk_summary(
        rows(folder, "talks.csv"), rows(folder, "talk_errors.csv"), rows(folder, "talk_extras.csv")
    )
    lines += ["", "유형            노출   건너뜀  체류(중앙값)"]
    for kind, times in sorted(dwell.items()):
        skipped = sum(ms < 500 for ms in times) / len(times)
        lines.append(f"{kind:<12}{len(times):>8,}{skipped:>8.0%}{median(times) / 1000:>9.1f}초")
    lines += ["", "시간대별 방문: " + ", ".join(f"{h:02d}시 {hours[h]}" for h in sorted(hours))]
    return "\n".join(lines)


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="가상 사용자 실행기")
    ap.add_argument("--root", type=Path, default=HERE, help="config.json과 결과가 있는 폴더")
    do = ap.add_subparsers(dest="do", required=True)
    for name in ("dry-run", "report"):
        do.add_parser(name).add_argument("date", nargs="?", type=date.fromisoformat)
    do.add_parser("run").add_argument("--send", action="store_true", help="실제로 보낸다")
    trial = do.add_parser("test")
    trial.add_argument("--send", action="store_true", help="실제로 보낸다")
    trial.add_argument(
        "--people", type=int, default=20, choices=range(1, TRIAL_PEOPLE + 1), metavar="1~50"
    )
    do.add_parser("password")
    do.add_parser("check")
    do.add_parser("watch")
    do.add_parser("stop").add_argument("reason", nargs="?", default="사람이 멈춤")
    args = ap.parse_args()
    root, config = args.root, load_config(args.root / "config.json")
    today = datetime.now(plan_day.KST).date()

    if args.do == "password":
        save_password()
    elif args.do == "stop":
        Stopper(root).stop(args.reason)
        print("멈춤 파일을 만들었습니다.")
    elif args.do == "check":
        print(check(config))
    elif args.do == "watch":
        print(f"{datetime.now():%F %T} {watch(config, root)}")
    elif args.do == "report":
        print(report(root / "state" / (args.date or today).isoformat()))
    elif args.do == "dry-run":
        began = time.perf_counter()
        folder = dry_run(config, args.date or today, root)
        print(report(folder))
        print(f"\n전송 없이 {time.perf_counter() - began:.0f}초 → {folder}")
    else:
        if not args.send:
            raise SystemExit("보내지 않았습니다. 실제로 보내려면 --send를 붙이세요.")
        if args.do == "test":
            print(test(config, root, read_password(), args.people))
            return
        stopper, lock = Stopper(root), Lock(root / "run.lock")
        if stopper.check() or not lock.take():
            return  # cron이 매분 부르므로 조용히 끝낸다
        if today.isoformat() not in config["days"] or time.time() >= end_time(config):
            return
        signal.signal(signal.SIGTERM, lambda *_: stopper.event.set())
        if result := run(config, root, read_password(), stopper):
            print(f"{datetime.now():%F %T} {result}")


if __name__ == "__main__":
    main()
