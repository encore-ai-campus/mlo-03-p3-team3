"""가상 회원의 톡방. 방은 한 번 만들면 계속 쓰고, 정해 둔 실제 계정(guests)을 단체 방에 초대한다.

config의 talks
  direct   1:1 방 수. 가상 회원끼리만 한다
  groups   단체 방마다의 인원(초대한 실제 계정 포함, 최대 20). 화면의 목록은 최근 만든 방 100개까지라
           방을 늘리면 초대받은 사람의 원래 대화방이 목록에서 밀려난다
  always   모든 단체 방에 초대할 핸들
  guest_groups  앞에서부터 몇 개의 단체 방에만 초대할지. 없으면 모두
  rotate   방마다 돌아가며 초대할 핸들. 두 개면 첫째만, 둘째만, 둘 다 순서로 들어간다
  a_day    방마다 하루에 대화하는 횟수
  extras   true면 공감, 답장, 스티커와 단체 방에서 나갔다가 다시 초대받는 일을 HABITS의 비율로 섞는다.
           {"react": 0.5}처럼 적으면 그 비율만 바꾼다
  photos   사진이 든 폴더(config.json 옆). 있으면 가끔 한 장을 올린다. 적지 않으면 올리지 않는다

phrases/rooms.jsonl이 있으면 방마다 정해 둔 사람들이 그 방의 이야기를 순서대로 이어 간다. 다 쓰면 말투가 맞는
일반 대본(chats.jsonl)을 쓴다. 문장 파일이 하나도 없을 때만 순서 검사용 짧은 말(talk.py의 LINES)을 쓴다.
"""

from __future__ import annotations

import json
import random
import socket
import ssl
import threading
import time
from collections import Counter
from datetime import datetime
from pathlib import Path

import words
from scenario import member, plan_day
from talk import FEELINGS, Result, Talker, converse, perform

MOST = 20
GUEST_ROOMS = 30  # 초대한 사람의 목록 100개 중 30개까지만 쓴다
TITLES = (
    "동네 산책 모임",
    "주말 카페 탐방",
    "사진 같이 찍어요",
    "저녁 뭐 먹지",
    "운동 인증방",
    "책 읽는 밤",
)
LATE = 600
AT_ONCE = 12
# 모두 가정값. react와 reply는 앞사람 말을 받을 때, sticker는 짧은 반응 하나, photo와 rejoin은 대화 한 번마다.
HABITS = {"react": 0.15, "reply": 0.1, "sticker": 0.35, "photo": 0.15, "rejoin": 0.05}


def guests_of(number: int, conf: dict) -> list[str]:
    if number >= conf.get("guest_groups", number + 1):
        return []
    rotate = conf.get("rotate", [])
    picks = [[name] for name in rotate] + ([rotate] if len(rotate) > 1 else [])
    return [*conf.get("always", []), *(picks[number % len(picks)] if picks else [])]


def check_config(conf: dict) -> None:
    sizes = conf.get("groups", [])
    if any(not 3 <= size <= MOST for size in sizes):
        raise SystemExit(f"단체 방 인원은 3~{MOST}명입니다.")
    if min(len(sizes), conf.get("guest_groups", len(sizes))) > GUEST_ROOMS and (
        conf.get("always") or conf.get("rotate")
    ):
        raise SystemExit(f"실제 계정을 초대하는 방은 {GUEST_ROOMS}개까지만 만듭니다.")
    for number, size in enumerate(sizes):
        if size - len(guests_of(number, conf)) < 2:
            raise SystemExit(
                f"{number + 1}번째 단체 방({size}명)에 가상 회원이 두 명도 들어가지 못합니다."
            )


def cast(phrases: Path, personas: list[dict]) -> dict[str, dict]:
    """오늘까지 가입하기로 한 사람(personas)만으로 이루어진 방."""
    path = phrases / "rooms.jsonl"
    if not path.exists():
        return {}
    number = {p["persona_id"]: n for n, p in enumerate(personas)}
    out = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        room = json.loads(line)
        if all(who in number for who in room["people"]):
            accounts = [number[who] for who in room["people"]]
            room["people"] = [{"account": n, "member": member(personas[n])} for n in accounts]
            for item in room["talks"]:
                item["hours"] = words.hours_of(" ".join(line["text"] for line in item["lines"]))
            out[room["key"]] = room
    return out


def next_talk(room: dict, told: dict[str, str], talk_id: str) -> dict | None:
    """이 방에서 아직 하지 않은 다음 대화. 같은 날 다시 켜도 같은 것을 고른다."""
    for item in room["talks"]:
        if told.get(talk_id) == item["id"]:
            return item
    return next((item for item in room["talks"] if item["id"] not in told.values()), None)


def plan_talks(
    visits: list[dict],
    conf: dict,
    rooms: dict,
    seed: int,
    day,
    end: float,
    ready_rooms=None,
    now: float = 0,
) -> list[dict]:
    """오늘 들어오는 회원으로 대화를 잡는다. 이미 있는 방은 그 방의 회원이 그대로 이어 간다."""
    check_config(conf)
    first: dict[int, float] = {}
    for visit in visits:
        first[visit["account"]] = min(visit["start"], first.get(visit["account"], visit["start"]))
    members = {visit["account"]: visit["member"] for visit in visits}
    out = []
    wanted = [("direct", n, 2) for n in range(conf.get("direct", 0))]
    wanted += [("group", n, size) for n, size in enumerate(conf.get("groups", []))]
    for kind, number, size in wanted:
        key = f"{kind}-{number}"
        rng = random.Random(f"talk-{seed}-{key}")
        guests = guests_of(number, conf) if kind == "group" else []
        mine = (ready_rooms or {}).get(key)
        if mine and len(mine["people"]) + len(guests) > MOST:
            mine = None
        if key in rooms:
            people, ready = rooms[key]["people"], 0.0
            if mine and [p["account"] for p in people] != [p["account"] for p in mine["people"]]:
                mine = None  # 다른 사람들이 이미 쓰고 있는 방이다
        elif mine:
            # 오늘 가입하는 사람이 있으면 그 뒤에 방을 만든다.
            people = mine["people"]
            ready = max(first.get(p["account"], 0.0) for p in people) + 180
        else:
            if len(first) < size - len(guests):
                continue
            chosen = rng.sample(sorted(first), size - len(guests))
            people = [{"account": account, "member": members[account]} for account in chosen]
            ready = max(first[account] for account in chosen) + 180
        today = random.Random(f"talk-{seed}-{key}-{day}")
        # 늦게 켠 날은 남은 시간 안에서 잡는다. 지나간 시각에 잡으면 그날은 대화를 못 한다.
        low = max(ready, min(first.values(), default=0), now)
        high = max((visit["start"] for visit in visits), default=0)
        if now:
            high = min(max(high, now + 3600), end - 301)
        told = dict(rooms.get(key, {}).get("told", {}))
        casual = mine["casual"] if mine else rng.random() < 0.5
        for turn in range(conf.get("a_day", 1)):
            talk_id = f"talk-{day:%m%d}-{key}-{turn}"
            script = next_talk(mine, told, talk_id) if mine else None
            start = today.uniform(low, max(low, high))
            if script:
                told[talk_id] = script["id"]
                # '점심', '밤' 같은 말이 있으면 그때에 맞춘다.
                for _ in range(60):
                    if datetime.fromtimestamp(start, plan_day.KST).hour in script["hours"]:
                        break
                    start = today.uniform(low, max(low, high))
            if start < end - 300:
                out.append(
                    {
                        "id": talk_id, "key": key, "kind": kind, "start": start,
                        "people": people, "guests": guests, "messages": today.randint(3, 9),
                        "title": mine["title"] if mine else TITLES[number % len(TITLES)] + f" {number + 1}",
                        "casual": casual, "script": script,
                    }
                )  # fmt: skip
    return sorted(out, key=lambda talk: (talk["start"], talk["id"]))


class Rooms:
    """만든 방의 번호와 회원. 다시 켜도 같은 방을 쓴다."""

    def __init__(self, path: Path) -> None:
        self.path, self.lock = path, threading.Lock()
        self.known = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}

    def add(self, key: str, room_id: int, people: list[dict]) -> None:
        with self.lock:
            self.known[key] = {"id": room_id, "people": people}
            self.save()

    def tell(self, key: str, talk_id: str, script_id: str) -> None:
        """이 방에서 나눈 이야기로 적어 둔다. 다음에는 그 뒤의 이야기를 한다."""
        with self.lock:
            self.known[key].setdefault("told", {})[talk_id] = script_id
            self.save()

    def away(self, key: str, account: int | None) -> None:
        """방에서 나간 회원. 다시 들어오면 지운다. 중간에 꺼져도 다음 대화 전에 다시 초대할 수 있게 적어 둔다."""
        with self.lock:
            if account is None:
                self.known[key].pop("away", None)
            else:
                self.known[key]["away"] = account
            self.save()

    def save(self) -> None:
        self.path.write_text(json.dumps(self.known, ensure_ascii=False), encoding="utf-8")


def typing(rng: random.Random, text: str, again: bool) -> float:
    """읽고 치는 데 걸리는 초. 이어서 보내는 말은 빠르고, 가끔은 다른 일을 하다 한참 뒤에 답한다."""
    seconds = 0.6 + len(text) * rng.uniform(0.15, 0.35)
    if not again and rng.random() < 0.12:
        seconds += rng.uniform(20, 120)
    return seconds


class TalkManager:
    """때가 된 대화를 시작한다. client_of(account, member)는 로그인한 회원의 Client를 준다."""

    def __init__(
        self, talks, rooms: Rooms, client_of, config, log, clock, stopper, done: set
    ) -> None:
        self.waiting = [talk for talk in talks if talk["id"] not in done]
        self.rooms, self.client_of, self.config = rooms, client_of, config
        self.log, self.clock, self.stopper = log, clock, stopper
        self.running: dict[str, threading.Thread] = {}
        self.pace = lambda rng: rng.uniform(1, 5)
        self.typing = typing
        conf = config.get("talks") or {}
        extras = conf.get("extras")
        self.habits = HABITS | (extras if isinstance(extras, dict) else {}) if extras else {}
        self.feelings = FEELINGS | ({"question": 2} if "question" in config.get("can", ()) else {})
        folder = Path(conf["photos"]) if extras and conf.get("photos") else None
        self.photos = sorted(
            file for file in (folder.iterdir() if folder and folder.is_dir() else ())
            if file.suffix in (".jpg", ".jpeg", ".png")
        )  # fmt: skip

    @property
    def busy(self) -> bool:
        self.running = {key: t for key, t in self.running.items() if t.is_alive()}
        return bool(self.waiting or self.running)

    def tick(self) -> None:
        if not self.busy:
            return
        now = time.time()
        for talk in list(self.waiting):
            if talk["start"] > now or len(self.running) >= AT_ONCE:
                break
            if talk["key"] in self.running:
                continue
            self.waiting.remove(talk)
            self.log.write("claimed.txt", talk["id"])
            if talk["start"] < now - LATE:
                self.log.row("talks.csv", talk["id"], talk["kind"], 0, 0, 0, 0, 0, 0, "missed", 0)
                continue
            thread = threading.Thread(target=self.hold, args=(talk,), daemon=True)
            self.running[talk["key"]] = thread
            thread.start()

    def hold(self, talk: dict) -> None:
        size, result, state = len(talk["people"]) + len(talk["guests"]), Result(0, 0), "error"
        try:
            result = self.talk(talk)
            state = "ok" if result.ok else "bad"
            if result.errors or result.refused:
                kinds = [f"{k}={v}" for k, v in [*result.errors.items(), *result.refused.items()]]
                self.log.row("talk_errors.csv", talk["id"], result.room_id, *kinds)
        except Exception as error:
            if type(error).__name__ == "Stopped":
                state = "stopped"
            else:
                self.log.row("errors.csv", talk["id"], type(error).__name__, str(error)[:200])
        self.log.row(
            "talks.csv", talk["id"], talk["kind"], size, result.acked, result.vanished,
            result.swapped, result.reconnects, result.pushes, state, result.late,
        )  # fmt: skip
        if result.extras:
            self.log.row("talk_extras.csv", talk["id"], *(result.extras[name] for name in HABITS))

    def talk(self, talk: dict) -> Result:
        people = []
        for one in talk["people"]:
            client = self.client_of(one["account"], one["member"])
            status, me = client.call("profile", "GET", "/api/auth/me")
            if status != 200:
                raise ConnectionError(f"회원 확인 실패 {status}")
            people.append((me["handle"], client))
        known = self.rooms.known.get(talk["key"])
        room_id = known["id"] if known else self.make(talk, people)
        if known and "away" in known:
            self.bring_back(talk, room_id, people)
        talkers = [
            Talker(
                handle, room_id, lambda method, path, body, c=client: c.call(
                    "photo" if path.endswith("/attachment") else "chat", method, path, body
                ),
                self.url, client.cookie, self.options,
            )
            for handle, client in people
        ]  # fmt: skip
        rng = random.Random(talk["id"])
        script = talk.get("script")
        if script:
            scripts = [[(line["who"], line["text"]) for line in script["lines"]]]
            self.rooms.tell(talk["key"], talk["id"], script["id"])
        else:
            scripts = self.scripts(rng, len(people), talk.get("casual"))
        if scripts:
            result = perform(
                talkers,
                scripts,
                rng,
                self.pace,
                0.03,
                self.clock.sleep,
                self.typing,
                talk.get("casual"),
                self.habits,
                self.photos,
                self.feelings,
            )
            if (
                talk["kind"] == "group"
                and len(people) > 3
                and rng.random() < self.habits.get("rejoin", 0)
            ):
                try:
                    self.go_away(talk, room_id, people, rng)
                    self.clock.sleep(rng.uniform(20, 90))
                    self.bring_back(talk, room_id, people)
                    result.extras["rejoin"] += 1
                except ConnectionError as error:  # 끝난 대화의 검사 결과는 남긴다
                    result.errors["rejoin"] += 1
                    self.log.row("errors.csv", talk["id"], "ConnectionError", str(error))
            return result
        if any(key[0] == "people" for key in words.BOOK.pools):
            raise LookupError("이 시각에 맞는 대본이 없음")
        return converse(
            talkers,
            talk["messages"],
            rng,
            self.pace,
            rng.choice((1, 1, 2)),
            0.03,
            0.01,
            True,
            self.clock.sleep,
            True,
        )

    def scripts(self, rng: random.Random, size: int, casual=None) -> list[list[tuple[int, str]]]:
        """사람이 많으면 대본을 여러 개 이어서, 말하는 사람을 바꿔 가며 쓴다. 문장 파일이 없으면 빈 목록."""
        hour = self.clock.now().astimezone(plan_day.KST).hour
        out = []
        for _ in range(1 + size // 5):
            chat = words.BOOK.chat(rng, size, hour, casual)
            if chat:
                who = rng.sample(range(size), chat["people"])
                out.append([(who[line["who"]], line["text"]) for line in chat["lines"]])
        return out

    def go_away(self, talk: dict, room_id: int, people: list, rng: random.Random) -> None:
        """단체 방에서 한 명이 나간다. 방을 만든 사람은 다시 초대해야 하므로 남는다."""
        one = rng.randrange(1, len(people))
        self.rooms.away(talk["key"], talk["people"][one]["account"])
        status, _ = people[one][1].call("room", "POST", f"/api/rooms/{room_id}/leave")
        if status != 204:
            raise ConnectionError(f"톡방 나가기 실패 {status}")

    def bring_back(self, talk: dict, room_id: int, people: list) -> None:
        """나간 회원을 다시 초대하고 들어오게 한다. 이미 들어와 있어도 문제없다."""
        account = self.rooms.known[talk["key"]]["away"]
        one = [person["account"] for person in talk["people"]].index(account)
        handle, client = people[one]
        path = f"/api/rooms/{room_id}"
        invited, _ = people[0][1].call("room", "POST", f"{path}/invites", {"handles": [handle]})
        joined, _ = client.call("room", "POST", f"{path}/accept")
        if (invited, joined) != (204, 204):
            raise ConnectionError(f"톡방에 다시 초대 실패 {invited} {joined}")
        self.rooms.away(talk["key"], None)

    def make(self, talk: dict, people: list) -> int:
        (_, owner), others = people[0], people[1:]
        handles = [handle for handle, _ in others] + talk["guests"]
        body = {"kind": talk["kind"], "handles": handles}
        if talk["kind"] == "group":
            body["title"] = talk["title"]
        status, room = owner.call("room", "POST", "/api/rooms", body)
        if status not in (200, 201):
            raise ConnectionError(f"톡방 만들기 실패 {status} {(room or {}).get('code')}")
        if talk["kind"] == "group":
            for _, client in others:
                client.call("room", "POST", f"/api/rooms/{room['id']}/accept")
        self.rooms.add(talk["key"], room["id"], talk["people"])
        return room["id"]

    @property
    def url(self) -> str:
        scheme = "ws" if self.config.get("plain_http") else "wss"
        return f"{scheme}://{self.config['name']}:{self.config['port']}"

    def options(self) -> dict:
        """내부 주소로 접속하면서 인증서는 서비스 이름으로 확인한다."""
        plain = socket.create_connection((self.config["address"], self.config["port"]), 15)
        if self.config.get("plain_http"):
            return {"sock": plain}
        return {
            "sock": plain, "ssl": ssl.create_default_context(), "server_hostname": self.config["name"],
        }  # fmt: skip


def summary(
    rows: list[list[str]], errors: list[list[str]], extras: list[list[str]] = ()
) -> list[str]:
    if not rows:
        return []
    states = Counter(row[8] for row in rows)
    add = lambda column: sum(int(row[column]) for row in rows)  # noqa: E731
    sizes = Counter(int(row[2]) for row in rows if row[8] == "ok")
    lines = [
        "",
        f"톡방 대화 {len(rows):,}번 (순서 정상 {states['ok']:,}, 이상 {states['bad']:,}, "
        f"실패 {states['error']:,}, 그 밖 {len(rows) - states['ok'] - states['bad'] - states['error']:,})",
        f"  메시지 {add(3):,}건, 사라짐 {add(4):,}건, 끊김 {add(6):,}번, 실시간 도착 {add(7):,}건 중 순서 바뀜 {add(5):,}건",
        f"  실시간으로 오지 않아 다시 불러온 것 {add(9):,}건",
        "  인원별 정상: " + ", ".join(f"{size}명 {n}" for size, n in sorted(sizes.items())),
    ]
    if extras:
        names = ("공감", "답장", "스티커", "사진", "나갔다 다시 들어옴")
        counts = [sum(int(row[n]) for row in extras) for n in range(1, len(names) + 1)]
        lines.append("  " + ", ".join(f"{n} {c:,}번" for n, c in zip(names, counts, strict=True)))
    return lines + [f"  확인할 것: {row[0]} 방 {row[1]} {','.join(row[2:])}" for row in errors[:10]]
