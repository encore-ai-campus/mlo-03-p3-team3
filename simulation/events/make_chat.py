"""가상 회원의 하루 채팅 이벤트를 만든다. 같은 설정이면 항상 같은 파일이 나온다.

    python make_chat.py --messages 100000 --rooms 3000 --date 2026-12-22 --out chat.jsonl

한 줄이 Kafka 메시지 하나이고 형식은 contracts/events/의 message.*와 같다. 회원·대화방·메시지
번호는 90억번대이고 날짜마다 다르다. 본문은 아래 문장을 섞은 것이며 실제 대화가 아니다.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
import time
from collections import Counter
from datetime import UTC, date, datetime
from pathlib import Path

from make_events import FAKE_ID, KST, new_id, stamp

DAY_MS = 86_400_000
PER_DAY = 10_000_000  # 날짜가 다르면 번호가 겹치지 않는다.
MAX_MEMBERS = 20  # 서비스의 대화방 인원 제한(chat/service.py)
# 0시부터 시간별로 대화를 시작하는 정도. 데이터가 쌓이기 전의 가정값이다.
HOURS = (3, 1, 1, 1, 1, 1, 2, 4, 6, 6, 6, 7, 9, 8, 6, 6, 7, 8, 10, 12, 13, 14, 12, 7)
KINDS = {"text": 88, "image": 7, "video": 1, "post_share": 4}
REPLY, EDIT, UNSEND = 0.08, 0.03, 0.02
BURST = 15  # 한 번 대화를 시작하면 주고받는 평균 메시지 수
LINES = (
    "ㅋㅋㅋ", "응", "좋아", "지금 어디야?", "나 방금 도착했어", "점심 뭐 먹을까?", "오늘 저녁 어때?",
    "사진 잘 나왔다", "그 글 봤어?", "이따 다시 얘기하자", "내일 몇 시에 볼까?", "조금 늦을 것 같아",
    "고마워!", "주말에 산책 갈래?", "비 온다니까 우산 챙겨", "고양이가 또 상자에 들어갔어",
    "새로 생긴 카페 가 봤는데 조용하고 좋더라", "생각해 보니 그날은 어려울 것 같아서 다음 주로 옮기면 좋겠어",
)  # fmt: skip


def first_id(day: date) -> int:
    return FAKE_ID + (day - date(2020, 1, 1)).days * PER_DAY


def talk_times(count: int, midnight: int, rng: random.Random) -> list[int]:
    """메시지를 보낸 시각(ms). 몰아서 대화하고, 한 방에서 같은 시각은 없다."""
    times: set[int] = set()
    while len(times) < count:
        hour = rng.choices(range(24), HOURS)[0]
        now = hour * 3_600_000 + rng.randrange(3_600_000)
        for _ in range(min(count - len(times), 1 + int(rng.expovariate(1 / BURST)))):
            now += 500 + int(rng.expovariate(1 / 15_000))
            times.add(midnight + now % DAY_MS)
    return sorted(times)


def sentence(rng: random.Random) -> str:
    many = rng.randrange(5, 25) if rng.random() < 0.02 else rng.choice((1, 1, 1, 2))
    return " ".join(rng.choices(LINES, k=many))


def room_events(room_id: int, members: list[int], times: list[int], rng: random.Random):
    """대화방 하나의 (시각, 이벤트 종류, 내용). message_id는 generate가 채운다."""
    recent: list[tuple[int, int | None]] = []  # 답장할 수 있는 (seq, 취소한 시각)
    for seq, at in enumerate(times, 1):
        kind = rng.choices(list(KINDS), KINDS.values())[0]
        alive = [n for n, gone in recent[-10:] if gone is None or gone > at]
        message = {
            "room_id": room_id,
            "seq": seq,
            "sender_id": rng.choice(members),
            "message_type": kind,
            "body": sentence(rng) if kind == "text" else "",
            "ref_id": None if kind == "text" else FAKE_ID + rng.randrange(1, 100_000),
            "reply_to_id": rng.choice(alive) if alive and rng.random() < REPLY else None,
            "created_at": stamp(at),
        }
        yield at, "message.created", message
        changed, gone = at, None
        if kind == "text" and rng.random() < EDIT:
            changed += rng.randrange(3_000, 120_000)
            message = message | {"body": sentence(rng)}
            yield changed, "message.updated", message
        if rng.random() < UNSEND:
            gone = changed + rng.randrange(2_000, 600_000)
            yield (
                gone,
                "message.deleted",
                message | {"message_type": "deleted", "body": None, "ref_id": None},
            )
        recent.append((seq, gone))


def generate(messages: int, rooms: int, day: date, seed: int) -> list[dict]:
    """일어난 순서대로 준다. event_seq는 그 순서이고, 실제로는 event_outbox.id다."""
    rng = random.Random(f"chat-{seed}-{day}")
    base = first_id(day)
    midnight = int((datetime(day.year, day.month, day.day, tzinfo=UTC) - KST).timestamp() * 1000)
    # 몇몇 방에 대화가 몰린다. 방마다 한 건은 있다.
    weights = [rng.lognormvariate(0, 1.2) for _ in range(rooms)]
    counts = Counter(range(rooms))
    counts.update(rng.choices(range(rooms), weights, k=messages - rooms))
    rows = []
    for n in range(rooms):
        size = 2 if rng.random() < 0.85 else rng.randint(3, MAX_MEMBERS)
        people = rng.sample(range(1, max(rooms, MAX_MEMBERS) + 1), size)
        times = talk_times(counts[n], midnight, rng)
        members = [FAKE_ID + person for person in people]
        for order, row in enumerate(room_events(base + n + 1, members, times, rng)):
            rows.append((row[0], n, order, row[1], row[2]))
    rows.sort(key=lambda row: row[:3])

    ids: dict[tuple[int, int], int] = {}
    events = []
    for number, (at, _, _, kind, message) in enumerate(rows, 1):
        room_id, seq = message["room_id"], message["seq"]
        message_id = ids.setdefault((room_id, seq), base + len(ids) + 1)
        reply = message["reply_to_id"]
        events.append(
            {
                "event_id": new_id(rng),
                "event_seq": base + number,
                "event_type": kind,
                "schema_version": 1,
                "occurred_at": stamp(at),
                "aggregate_type": "message",
                "aggregate_id": message_id,
                "payload": {"message_id": message_id}
                | message
                | {"reply_to_id": reply and ids[room_id, reply]},
            }
        )
    return events


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="가상 회원의 하루 채팅 이벤트 만들기")
    ap.add_argument("--messages", type=int, required=True, help="보낸 메시지 수")
    ap.add_argument("--rooms", type=int, required=True, help="대화방 수")
    ap.add_argument("--date", type=date.fromisoformat, required=True)
    ap.add_argument("--seed", type=int, default=253)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    if not 0 < args.rooms <= args.messages <= PER_DAY // 2:
        raise SystemExit(
            f"대화방은 1개 이상, 메시지는 대화방 수 이상 {PER_DAY // 2:,}건 이하여야 합니다."
        )
    if args.date < date(2020, 1, 1):
        raise SystemExit("날짜는 2020년부터 쓸 수 있습니다.")

    began = time.perf_counter()
    events = generate(args.messages, args.rooms, args.date, args.seed)
    with args.out.open("w", encoding="utf-8", newline="\n") as f:
        for event in events:
            f.write(json.dumps(event, ensure_ascii=False, separators=(",", ":")) + "\n")
    kinds = Counter(event["event_type"] for event in events)
    busiest = Counter(event["payload"]["room_id"] for event in events).most_common(1)[0][1]
    minutes = Counter(event["occurred_at"][:16] for event in events)
    print(", ".join(f"{kind} {count:,}" for kind, count in kinds.most_common()))
    print(f"가장 붐빈 방 {busiest:,}건, 가장 붐빈 1분 {max(minutes.values()):,}건")
    size = args.out.stat().st_size / 1024 / 1024
    print(f"{args.out} {size:.0f}MB ({time.perf_counter() - began:.0f}초)")


if __name__ == "__main__":
    main()
