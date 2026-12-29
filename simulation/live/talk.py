"""톡방 대화 한 번과 순서 검사. 화면(MessagesView.vue)과 같은 방식으로 WebSocket에 붙어 주고받는다.

검사하는 것
  gap          방 순번(seq)이 1부터 빠짐없이 이어지는가
  duplicate    같은 메시지가 두 번 저장됐는가 (같은 요청 번호로 다시 보낸 것 포함)
  lost         화면에 뜬(저장이 확인된) 메시지가 대화방에 없는가
  sender_order 한 사람이 보낸 순서와 저장된 순서가 같은가
  cause        메시지를 보고 쓴 답이 그 메시지보다 앞에 놓였는가
  time_order   순번은 뒤인데 저장 시각이 앞인가
  view         참여자마다 보이는 대화가 다른가
  screen       실시간으로 받은 것과 재접속 때 받은 것을 합치면 저장된 대화와 같은가
  reply        답장이 고른 메시지에 붙었는가
  reaction     누른 공감이 그대로 저장됐는가
  sticker      스티커와 사진이 대화에 남았는가 (photo는 올리기가 거절된 것)

오류로 세지 않고 숫자만 남기는 것
  vanished     저장됐다는 답을 받기 전에 끊겨 사라진 메시지. 지금 화면은 다시 보내지 않는다(resend=False)
  swapped      실시간 도착 순서가 순번과 다른 횟수. 화면은 순번으로 다시 정렬한다
"""

from __future__ import annotations

import json
import random
import threading
import time
import uuid
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from websockets.exceptions import ConnectionClosed
from websockets.sync.client import connect

LINES = (
    "ㅋㅋㅋ", "응", "좋아", "지금 어디야?", "나 방금 도착했어", "점심 뭐 먹을까?", "오늘 저녁 어때?",
    "그 글 봤어?", "이따 다시 얘기하자", "내일 몇 시에 볼까?", "조금 늦을 것 같아", "고마워!",
    "주말에 산책 갈래?", "비 온다니까 우산 챙겨", "새로 생긴 카페 가 봤는데 조용하고 좋더라",
)  # fmt: skip
ANSWER_SECONDS = 15
ZERO, ONE, MARK = "\u200b", "\u200c", "\u2060"  # 눈에 보이지 않는 글자
PAGE = 50


def numbered(body: str, order: int) -> str:
    """그 사람이 몇 번째로 보낸 것인지 보이지 않게 붙인다. 같은 말을 두 번 해도 가려낼 수 있다."""
    return body + MARK + f"{order:b}".replace("0", ZERO).replace("1", ONE)


def strip(body: str) -> str:
    """사람이 읽는 글자만."""
    return body.partition(MARK)[0]


def mark_of(message: dict) -> tuple[str, int] | None:
    """(보낸 사람, 번호). 사람이 직접 쓴 메시지에는 번호가 없다."""
    body, mark, bits = (message["body"] or "").rpartition(MARK)
    if not mark or not message["sender"]:
        return None
    return message["sender"]["handle"], int(bits.replace(ZERO, "0").replace(ONE, "1"), 2)


@dataclass
class Sent:
    who: str
    request_id: str
    order: int  # 그 사람이 보낸 순서
    seen: int  # 보낼 때 이 사람이 본 가장 큰 순번
    seq: int = 0
    reply_to: int | None = None  # 답장한 메시지의 번호(id)


@dataclass
class Result:
    room_id: int
    people: int
    stored: int = 0
    acked: int = 0
    retried: int = 0
    reconnects: int = 0
    swapped: int = 0
    pushes: int = 0
    recovered: int = 0
    vanished: int = 0
    late: int = 0  # 실시간으로 오지 않아 다시 불러와서 받은 것
    errors: Counter = field(default_factory=Counter)
    refused: Counter = field(default_factory=Counter)
    extras: Counter = field(default_factory=Counter)  # 공감, 답장, 스티커, 사진, 다시 초대한 수

    @property
    def ok(self) -> bool:
        return not self.errors and self.stored > 0


class Talker:
    """대화방에 들어온 한 사람. name은 핸들, call(방법, 주소, 본문)은 (상태, 내용)을 준다.

    options()는 연결할 때마다 부르는 websockets 설정이다.
    """

    def __init__(self, name: str, room_id: int, call, ws_url: str, cookie: str, options=dict):
        self.name, self.room_id, self.call = name, room_id, call
        self.url, self.cookie, self.options = f"{ws_url}/api/ws/rooms/{room_id}", cookie, options
        self.screen: dict[int, dict] = {}  # 화면에 보이는 것 (seq -> 메시지)
        self.arrivals: list[int] = []  # 실시간으로 도착한 순서
        self.sent: list[Sent] = []
        self.refused: Counter = Counter()
        self.refused_ids: set[str] = set()
        self.reconnects = self.recovered = self.retried = 0
        self.lock, self.socket, self.reader = threading.Lock(), None, None
        self.start_seq = 0
        self.unsure: list[tuple[int, dict]] = []  # 보낸 것 모두. resend가 화면과 비교한다

    @property
    def last(self) -> int:
        with self.lock:
            return max(self.screen, default=self.start_seq)

    def sees(self, mark: tuple[str, int]) -> bool:
        with self.lock:
            return any(mark_of(m) == mark for m in self.screen.values())

    def find(self, mark: tuple[str, int]) -> dict | None:
        with self.lock:
            return next((m for m in self.screen.values() if mark_of(m) == mark), None)

    def open(self) -> None:
        self.socket = connect(
            self.url,
            additional_headers={"Cookie": self.cookie},
            open_timeout=15,
            legacy=True,
            **self.options(),
        )
        first = json.loads(self.socket.recv(timeout=15))
        if first["type"] != "ready":
            raise ConnectionError(f"톡방 연결 실패: {first}")
        self.reader = threading.Thread(target=self.read, args=(self.socket,), daemon=True)
        self.reader.start()
        self.recover()

    def recover(self) -> None:
        """연결이 없던 동안의 메시지를 받는다. 화면처럼 이미 있는 순번은 버린다."""
        after = self.start_seq
        while True:
            status, page = self.call(
                "GET", f"/api/rooms/{self.room_id}/messages?after_seq={after}&limit={PAGE}", None
            )
            if status != 200:
                raise ConnectionError(f"대화 불러오기 실패 {status}")
            for item in page["items"]:
                self.show(item, live=False)
            if not page["has_more"]:
                return
            after = page["items"][-1]["seq"]

    def show(self, message: dict, live: bool) -> None:
        with self.lock:
            if live:
                self.arrivals.append(message["seq"])
            elif message["seq"] not in self.screen and self.reconnects:
                self.recovered += 1
            self.screen.setdefault(message["seq"], message)

    def read(self, socket) -> None:
        try:
            for raw in socket:
                data = json.loads(raw)
                if data["type"] == "message":
                    self.show(data, live=True)
                elif data["type"] == "error":
                    self.refused[data["code"]] += 1
                    self.refused_ids.add(data["client_request_id"])
        except (ConnectionClosed, OSError):
            pass

    def drop(self) -> None:
        """지하철처럼 갑자기 끊긴다."""
        self.reconnects += 1
        self.socket.close()
        self.reader.join(5)

    def request(self, body: str, reply_to: int | None = None) -> tuple[Sent, dict]:
        note = Sent(self.name, str(uuid.uuid4()), len(self.sent), self.last, reply_to=reply_to)
        self.sent.append(note)
        body = numbered(body, note.order + 1)
        message = {"type": "send", "client_request_id": note.request_id, "body": body}
        if reply_to:
            message["reply_to_id"] = reply_to
        self.unsure.append((note.order + 1, message))
        return note, message

    def resend(self) -> None:
        """아직 화면에 뜨지 않은 내 메시지를 같은 요청 번호로 다시 보낸다. 이미 저장됐으면 서버가 버린다.

        서버가 거절한 것은 화면에 오류로 떴으므로 다시 보내지 않는다. 나중에 보내면 순서가 바뀐다.
        """
        with self.lock:
            shown = {mark_of(m) for m in self.screen.values()}
        for order, message in self.unsure:
            if (self.name, order) not in shown and message[
                "client_request_id"
            ] not in self.refused_ids:
                self.retried += 1
                self.push(message)

    def push(self, message: dict) -> None:
        self.socket.send(json.dumps(message))

    def sticker(self, symbol: str) -> str:
        """화면은 기호만 있는 메시지를 스티커로 그린다. 그래서 보이지 않는 번호를 붙이지 않는다."""
        request_id = str(uuid.uuid4())
        self.push({"type": "send", "client_request_id": request_id, "body": symbol})
        return request_id

    def react(self, message: dict, kind: str) -> bool:
        path = f"/api/rooms/{self.room_id}/messages/{message['id']}/reaction"
        status, answer = self.call("PUT", path, {"reaction": kind})
        return status == 200 and answer["my_reaction"] == kind

    def photo(self, file: Path) -> str | None:
        """사진 한 장을 올린다. 올라갔으면 요청 번호를 준다."""
        request_id, edge = str(uuid.uuid4()), uuid.uuid4().hex
        kind = "png" if file.suffix == ".png" else "jpeg"
        parts = (
            f'--{edge}\r\nContent-Disposition: form-data; name="client_request_id"\r\n\r\n{request_id}\r\n'
            f'--{edge}\r\nContent-Disposition: form-data; name="file"; filename="photo{file.suffix}"\r\n'
            f"Content-Type: image/{kind}\r\n\r\n"
        )
        body = parts.encode() + file.read_bytes() + f"\r\n--{edge}--\r\n".encode()
        status, _ = self.call(
            "POST",
            f"/api/rooms/{self.room_id}/messages/attachment",
            (f"multipart/form-data; boundary={edge}", body),
        )
        return request_id if status == 201 else None

    def leave(self) -> None:
        if self.socket:
            self.socket.close()


def all_messages(talker: Talker) -> list[dict]:
    out, after = [], talker.start_seq
    while True:
        status, page = talker.call(
            "GET", f"/api/rooms/{talker.room_id}/messages?after_seq={after}&limit={PAGE}", None
        )
        if status != 200:
            raise ConnectionError(f"대화 불러오기 실패 {status}")
        out += page["items"]
        if not page["has_more"]:
            return out
        after = page["items"][-1]["seq"]


def join(talkers: list[Talker]) -> None:
    """모두 같은 순번 뒤부터 본다."""
    for talker in talkers:
        status, room = talker.call("GET", f"/api/rooms/{talker.room_id}", None)
        if status != 200:
            raise ConnectionError(f"톡방을 열 수 없음 {status}")
        talker.start_seq = room["last_seq"]
    start = max(talker.start_seq for talker in talkers)
    for talker in talkers:
        talker.start_seq = start
        talker.open()


def finish(
    talkers: list[Talker], result: Result, broken: int, poll: bool, extras: list[str] = ()
) -> Result:
    """extras는 번호를 붙이지 않고 보낸 것(스티커, 사진)의 요청 번호."""
    settle(talkers, result)
    if poll:  # 화면은 15초마다 다시 불러온다. 참여자가 두 서버에 나뉘면 이때 받는다
        for talker in talkers:
            before = len(talker.screen)
            talker.recover()
            result.late += len(talker.screen) - before
    if broken:
        result.errors["broken"] += broken
    check(talkers, result, extras)
    for talker in talkers:
        try:
            talker.push({"type": "read", "seq": talker.last})
        except Exception:
            pass
        talker.leave()
    return result


def converse(
    talkers: list[Talker],
    messages: int,
    rng: random.Random,
    pace=lambda rng: rng.uniform(0.4, 0.8),
    burst: int = 1,
    drop: float = 0.0,
    retry: float = 0.0,
    resend: bool = False,
    sleep=time.sleep,
    poll: bool = False,
) -> Result:
    """모두가 동시에 messages개씩 보낸다. burst개는 답을 기다리지 않고 이어서 보낸다."""
    result = Result(talkers[0].room_id, len(talkers))
    join(talkers)
    broken: list[str] = []

    def speak(talker: Talker, seed: float) -> None:
        mine = random.Random(seed)
        left = messages
        try:
            while left:
                bodies = [mine.choice(LINES) for _ in range(min(burst, left))]
                left -= len(bodies)
                for body in bodies:
                    _, message = talker.request(body)
                    talker.push(message)
                    if mine.random() < retry:  # 답을 못 받은 줄 알고 같은 요청을 다시 보낸다
                        talker.retried += 1
                        talker.push(message)
                if mine.random() < drop:
                    talker.drop()
                    sleep(mine.uniform(0.2, 1.0))
                    talker.open()
                    if resend:
                        talker.resend()
                sleep(pace(mine))
            talker.push({"type": "read", "seq": talker.last})
        except Exception as error:  # 한 사람의 문제로 나머지 대화를 멈추지 않는다
            broken.append(f"{talker.name}: {type(error).__name__}")

    threads = [
        threading.Thread(target=speak, args=(talker, rng.random()), daemon=True)
        for talker in talkers
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return finish(talkers, result, len(broken), poll)


REACTIONS = {
    True: ("ㅋㅋㅋ", "ㅋㅋㅋㅋ", "ㅎㅎ", "ㅇㅇ", "ㅋㅋ"),
    False: ("ㅎㅎ", "ㅋㅋㅋ", "넵", "ㅎㅎㅎ", "ㅋㅋ"),
}
# 아래는 화면의 views/chat/message.js와 같은 값이다. 앞의 것을 더 자주 쓴다.
FEELINGS = {"heart": 5, "laugh": 4, "like": 3, "wow": 2, "sad": 1, "angry": 1}
STICKERS = {"👍": 4, "❤️": 4, "😂": 3, "❓": 3, "👏": 2, "😮": 1, "🎉": 1}


def pick(rng: random.Random, weights: dict[str, int]) -> str:
    return rng.choices(list(weights), list(weights.values()))[0]


def perform(
    talkers: list[Talker],
    scripts: list[list[tuple[int, str]]],
    rng: random.Random,
    pace=lambda rng: rng.uniform(0.4, 0.8),
    drop: float = 0.0,
    sleep=time.sleep,
    typing=lambda rng, text, again: 0.0,
    casual: bool | None = True,
    habits: dict | None = None,
    photos: list[Path] = (),
    feelings: dict[str, int] = FEELINGS,
) -> Result:
    """대본대로 주고받는다. 앞사람의 말이 화면에 뜬 뒤에 읽고 답한다. 끝나면 한두 명이 거의 동시에 짧게 반응할 때가 있다.

    habits가 있으면 그 비율로 앞사람의 말에 공감(react)하거나 답장(reply)하고, 짧은 반응을 스티커(sticker)로
    보내고, 대화 끝에 사진(photo)을 올린다.
    """
    result = Result(talkers[0].room_id, len(talkers))
    join(talkers)
    broken = 0
    habits, unmarked = habits or {}, []

    def often(what: str) -> bool:
        return what in habits and rng.random() < habits[what]

    def say(talker: Talker, text: str, reply_to: int | None = None) -> tuple[str, int]:
        note, message = talker.request(text, reply_to)
        talker.push(message)
        if rng.random() < drop:
            talker.drop()
            sleep(rng.uniform(0.2, 1.0))
            talker.open()
            talker.resend()
        return talker.name, note.order + 1

    def wait_for(talker: Talker, mark: tuple[str, int] | None) -> None:
        """다른 서버에 붙어 있으면 실시간으로 오지 않는다. 화면의 주기 조회처럼 다시 불러온다."""
        limit = time.monotonic() + ANSWER_SECONDS
        while mark and not talker.sees(mark):
            if time.monotonic() > limit:
                talker.recover()
                return
            time.sleep(0.1)

    for script in scripts:
        before, last = None, None
        for who, text in script:
            try:
                wait_for(talkers[who], before)
                heard = reply_to = None
                if who != last:
                    talkers[who].push({"type": "read", "seq": talkers[who].last})
                    sleep(pace(rng))
                    heard = before and talkers[who].find(before)
                if heard and often("react"):
                    done = talkers[who].react(heard, pick(rng, feelings))
                    result.extras["react"] += done
                    result.errors["reaction"] += not done
                if heard and often("reply"):
                    reply_to = heard["id"]
                    result.extras["reply"] += 1
                sleep(typing(rng, text, who == last))
                before, last = say(talkers[who], text, reply_to), who
            except Exception:  # 한 사람의 문제로 나머지 대화를 멈추지 않는다
                broken += 1
        others = [n for n in range(len(talkers)) if n != last]
        count = min(len(others), rng.choices((0, 1, 2, 3), (4, 3, 2, 1))[0])
        for who in rng.sample(others, count):
            try:
                if often("sticker"):
                    unmarked.append(talkers[who].sticker(pick(rng, STICKERS)))
                    result.extras["sticker"] += 1
                else:
                    say(talkers[who], rng.choice(REACTIONS[bool(casual)]))
            except Exception:
                broken += 1
    if photos and often("photo"):
        try:
            sent = rng.choice(talkers).photo(rng.choice(photos))
            result.extras["photo"] += bool(sent)
            result.errors["photo"] += not sent
            unmarked += [sent] if sent else []
        except Exception:
            broken += 1
    return finish(talkers, result, broken, True, unmarked)


def settle(talkers: list[Talker], result: Result) -> None:
    """늦게 도착하는 것을 기다린다. 한동안 늘지 않으면 끝낸다."""
    limit, before, still = time.monotonic() + ANSWER_SECONDS, -1, 0
    while time.monotonic() < limit and still < 4:
        now = sum(len(talker.arrivals) for talker in talkers)
        still = still + 1 if now == before else 0
        before = now
        time.sleep(0.25)


def check(talkers: list[Talker], result: Result, extras: list[str] = ()) -> None:
    views = [all_messages(talker) for talker in talkers]
    stored = views[0]
    refused_ids = set().union(*(talker.refused_ids for talker in talkers))
    if extras:
        found = {m["client_request_id"] for m in stored}
        result.errors["sticker"] += len(set(extras) - found - refused_ids)
    seqs = [m["seq"] for m in stored]
    first = talkers[0].start_seq + 1
    result.stored = len(stored)
    result.errors["gap"] += sum(
        a != b for a, b in zip(seqs, range(first, first + len(seqs)), strict=True)
    )
    marks = Counter(mark for m in stored if (mark := mark_of(m)))
    result.errors["duplicate"] += sum(n - 1 for n in marks.values())
    result.errors["duplicate"] += len(stored) - len({m["id"] for m in stored})
    place = {mark_of(m): m for m in stored}
    for talker in talkers:
        refused = sum(talker.refused.values())
        result.refused += talker.refused
        before, missing = 0, 0
        for note in talker.sent:
            message = place.get((talker.name, note.order + 1))
            if message is None:
                missing += 1
                continue
            result.acked += 1
            note.seq = message["seq"]
            if note.reply_to:
                result.errors["reply"] += (message.get("reply_to") or {}).get("id") != note.reply_to
            result.errors["sender_order"] += note.seq <= before
            result.errors["cause"] += note.seq <= note.seen
            before = note.seq
        # 요청 제한처럼 서버가 거절했다고 알린 것은 유실이 아니다.
        result.vanished += max(0, missing - refused)
        result.errors["lost"] += len(set(talker.screen) - {m["seq"] for m in stored})
        result.retried += talker.retried
        result.reconnects += talker.reconnects
        result.pushes += len(talker.arrivals)
        highest = 0
        for seq in talker.arrivals:
            result.swapped += seq < highest
            highest = max(highest, seq)
        # 화면: 끊긴 사이의 것은 다시 붙을 때 받는다. 마지막까지 합친 것이 저장된 것과 같아야 한다.
        shown = [(seq, talker.screen[seq]["body"]) for seq in sorted(talker.screen)]
        result.errors["screen"] += shown != [(m["seq"], m["body"]) for m in stored]
        result.recovered += talker.recovered
    result.errors["time_order"] += sum(
        a["created_at"] > b["created_at"] for a, b in zip(stored, stored[1:], strict=False)
    )
    key = lambda view: [(m["seq"], m["id"], m["body"]) for m in view]  # noqa: E731
    result.errors["view"] += sum(key(view) != key(stored) for view in views)
    result.errors = +result.errors
