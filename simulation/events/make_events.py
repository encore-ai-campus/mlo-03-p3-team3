"""가상 사용자의 하루 행동 이벤트를 만든다. 같은 설정이면 항상 같은 파일이 나온다.

    python make_events.py --csv personas_v2_10000.csv --users 5000 --date 2026-12-22 --out day.jsonl

한 줄이 Kafka 메시지 하나이고 형식은 contracts/events/와 같다. 실제 데이터와 섞이지 않게
회원·글 번호는 90억번대, session_id는 feed0257로 시작한다.
"""

from __future__ import annotations

import argparse
import json
import math
import random
import sys
import time
import uuid
from collections import Counter, defaultdict
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from statistics import median
from typing import NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "personas"))
import plan_day  # noqa: E402

FAKE_ID = 9_000_000_000
SESSION_PREFIX = "feed0257"
KST = timedelta(hours=9)


class Habit(NamedTuple):
    """활동 유형별 보는 습관. 데이터가 쌓이기 전의 가정값이다."""

    views: int  # 하루에 보는 글 수
    skip: float  # 바로 지나치는 비율
    seconds: float  # 지나치지 않은 글을 보는 시간(중앙값)
    detail: float  # 상세를 여는 비율
    play: float  # 동영상을 재생하는 비율
    finish: float  # 재생한 동영상을 끝까지 보는 비율
    like: float  # 지나치지 않은 글에 좋아요를 누르는 비율


HABITS = {
    "RECORDER": Habit(110, 0.30, 3.0, 0.05, 0.50, 0.30, 0.10),
    "DAILY": Habit(100, 0.30, 3.5, 0.08, 0.45, 0.30, 0.12),
    "WEEKENDER": Habit(70, 0.25, 5.0, 0.08, 0.50, 0.40, 0.08),
    "CURATOR": Habit(90, 0.15, 8.0, 0.15, 0.40, 0.45, 0.05),
    "TALKER": Habit(120, 0.35, 3.0, 0.20, 0.35, 0.20, 0.10),
    "PET_DIARY": Habit(110, 0.25, 4.0, 0.08, 0.60, 0.50, 0.18),
}


class FakePost(NamedTuple):
    id: int
    kind: str
    appeal: float  # 1보다 크면 오래 보게 되는 글
    duration_ms: int


def make_posts(count: int, seed: int) -> list[FakePost]:
    rng = random.Random(f"posts-{seed}")
    return [
        FakePost(
            FAKE_ID + n + 1,
            rng.choices(("text", "image", "video"), (35, 50, 15))[0],
            math.exp(rng.gauss(0, 0.5)),
            rng.randrange(8_000, 60_000),
        )
        for n in range(count)
    ]


def new_id(rng: random.Random) -> str:
    return str(uuid.UUID(int=rng.getrandbits(128), version=4))


def stamp(ms: int) -> str:
    text = datetime.fromtimestamp(ms / 1000, UTC).replace(tzinfo=None)
    return text.isoformat(timespec="milliseconds") + "Z"


def visit_starts(p: dict, day: date, rng: random.Random) -> list[int]:
    """이 사람이 오늘 들어오는 시각들(그날 0시부터 분). 쉬거나 결석하면 비어 있다."""
    active = plan_day.in_cron_dow(p["활동_요일_cron"], day)
    off = plan_day.in_cron_dow(p["쉬는날_요일_cron"], day)
    if not (active or off) or rng.random() < float(p["결석_확률"]):
        return []
    window = plan_day.window(p["활동창"] if active else (p["쉬는날_창"] or p["활동창"]))
    return plan_day.pick_times(rng, window, rng.randint(1, 4), int(p["시각_흔들기_분"]))


class Viewer:
    """한 사람의 하루. 이벤트는 (시각, 메시지) 순서대로 쌓는다."""

    def __init__(self, user_id: int, habit: Habit, posts: list[FakePost], rng: random.Random):
        self.user_id, self.habit, self.posts, self.rng = user_id, habit, posts, rng
        self.device = rng.choices(("mobile", "desktop"), (8, 2))[0]
        self.events: list[tuple[int, dict]] = []
        self.liked: set[int] = set()

    def emit(self, at: int, kind: str, payload: dict) -> None:
        self.events.append(
            (
                at,
                {
                    "event_id": new_id(self.rng),
                    "event_type": kind,
                    "schema_version": 1,
                    "occurred_at": stamp(at),
                    # 화면은 30초마다 모아서 보낸다.
                    "received_at": stamp(at + self.rng.randrange(50, 30_000)),
                    "session_id": self.session,
                    "device": self.device,
                    "aggregate_type": "post",
                    "aggregate_id": payload["post_id"],
                    "payload": payload | {"user_id": self.user_id},
                },
            )
        )

    def pick(self) -> FakePost:
        # 앞쪽 글일수록 많이 보인다(인기 글 쏠림).
        return self.posts[int(len(self.posts) * self.rng.random() ** 2)]

    def expose(
        self, at: int, post: FakePost, impression: str, surface: str, position, ms: int, reason: str
    ) -> None:
        """at에 사라진 노출 하나."""
        self.seen[post.id] += 1
        steady = self.rng.random() < 0.8
        self.emit(
            at,
            "post.exposed",
            {
                "impression_id": impression,
                "post_id": post.id,
                "content_type": post.kind,
                "surface": surface,
                "position": position,
                "nth": self.seen[post.id],
                "visible_ms": ms,
                "max_continuous_ms": ms if steady else int(ms * self.rng.uniform(0.5, 1)),
                "primary_ms": int(ms * self.rng.uniform(0.7, 1)),
                "max_ratio": round(self.rng.uniform(0.5, 1), 2),
                "exit_reason": reason,
            },
        )

    def dwell(self, post: FakePost, scale: float = 1.0) -> int:
        middle = self.habit.seconds * post.appeal * scale * 1000
        return int(min(600_000, max(500, middle * math.exp(self.rng.gauss(0, 0.8)))))

    def visit(self, start: int, count: int) -> None:
        rng, habit = self.rng, self.habit
        self.session = SESSION_PREFIX + new_id(rng)[8:]
        self.seen: Counter[int] = Counter()
        surface = rng.choices(("home_recommended", "home_latest", "home_following"), (6, 2, 2))[0]
        now = start
        for position in range(1, count + 1):
            post, impression = self.pick(), new_id(rng)
            if rng.random() < habit.skip:
                ms = rng.randrange(80, 500)
                now += ms
                self.expose(now, post, impression, surface, position, ms, "scroll")
                continue
            ms = self.dwell(post)
            watched = 0
            if post.kind == "video" and rng.random() < habit.play:
                done = rng.random() < habit.finish
                share = rng.uniform(0.95, 1) if done else rng.betavariate(1.5, 3)
                watched = max(300, int(post.duration_ms * share))
                ms = max(ms, watched + rng.randrange(200, 1500))
            opens = rng.random() < habit.detail
            now += ms
            last = position == count
            reason = "navigate" if opens else "hidden" if last else "scroll"
            self.expose(now, post, impression, surface, position, ms, reason)
            if watched:
                self.watch(now, post, surface, impression, watched)
            if opens:
                now += rng.randrange(100, 600)
                ms = self.dwell(post, 1.5)
                opened = new_id(rng)
                self.emit(now, "post.viewed", {"impression_id": opened, "post_id": post.id})
                now += ms
                self.expose(now, post, opened, "post_detail", None, ms, "navigate")
            if rng.random() < habit.like and post.id not in self.liked:
                self.liked.add(post.id)
                self.like(now, post)
            now += rng.randrange(100, 800)

    def watch(self, at: int, post: FakePost, surface: str, impression: str, watched: int) -> None:
        pauses = self.rng.choices((0, 1, 2), (7, 2, 1))[0]
        self.emit(
            at,
            "video.watched",
            {
                "impression_id": impression,
                "post_id": post.id,
                "surface": surface,
                "duration_ms": post.duration_ms,
                "watched_ms": watched,
                "covered_ms": watched,
                "max_progress_pct": watched * 100 // post.duration_ms,
                "play_count": 1 + pauses,
                "pause_count": pauses,
                "seek_count": 0,
                "replay_count": 0,
                "autoplay": False,
                "completed": watched >= post.duration_ms * 0.95,
            },
        )

    def like(self, at: int, post: FakePost) -> None:
        """좋아요는 서버가 확정하는 이벤트라 세션이 없다. 수집 API로는 보낼 수 없다."""
        self.emit(at, "like.added", {"post_id": post.id})
        message = self.events[-1][1]
        for name in ("received_at", "session_id", "device"):
            del message[name]
        message["event_seq"] = at  # 실제로는 event_outbox.id. 뒤에 일어난 것이 더 크기만 하면 된다.


def generate(personas: list[dict], users: int, day: date, posts: list[FakePost], seed: int):
    """오늘 들어온 사람이 users명이 될 때까지 한 사람씩 (이름, 이벤트 목록)을 준다."""
    midnight = datetime(day.year, day.month, day.day, tzinfo=UTC) - KST
    zero = int(midnight.timestamp() * 1000)
    found = 0
    for n, p in enumerate(personas, 1):
        if found == users:
            return
        # 사람마다 난수를 따로 써서, 인원을 늘려도 앞사람의 결과는 그대로다.
        rng = random.Random(f"{seed}-{day}-{p['persona_id']}")
        starts = visit_starts(p, day, rng)
        if not starts:
            continue
        found += 1
        habit = HABITS[p["활동_유형"]]
        viewer = Viewer(FAKE_ID + n, habit, posts, rng)
        total = max(len(starts), round(rng.gauss(habit.views, habit.views * 0.35)))
        busy_until = 0
        for k, minute in enumerate(starts):
            count = total // len(starts) + (k < total % len(starts))
            start = max(zero + minute * 60_000 + rng.randrange(60_000), busy_until + 60_000)
            viewer.visit(start, count)
            busy_until = viewer.events[-1][0]
        yield p["활동_유형"], viewer.events
    if found < users:
        raise SystemExit(f"이날 들어온 사람이 {found}명뿐입니다. 더 큰 페르소나 파일을 쓰세요.")


def summary(groups: dict[str, dict]) -> str:
    lines = ["유형          사람   이벤트  건너뜀  체류(중앙값)  완주율  좋아요/사람"]
    for name, g in sorted(groups.items()):
        seen, played = len(g["ms"]), g["played"] or 1
        lines.append(
            f"{name:<12}{g['people']:>6,}{g['events']:>9,}{g['skipped'] / seen:>8.0%}"
            f"{median(g['ms']) / 1000:>11.1f}초{g['finished'] / played:>8.0%}"
            f"{g['likes'] / g['people']:>11.1f}"
        )
    return "\n".join(lines)


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="가상 사용자의 하루 행동 이벤트 만들기")
    ap.add_argument("--csv", default="personas_v2.csv", help="simulation/personas의 파일 이름")
    ap.add_argument("--users", type=int, required=True, help="하루 이용자 수")
    ap.add_argument("--date", type=date.fromisoformat, required=True)
    ap.add_argument("--posts", type=int, default=5000, help="가상 글 수")
    ap.add_argument("--seed", type=int, default=257)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()

    began = time.perf_counter()
    posts = make_posts(args.posts, args.seed)
    rows: list[tuple[int, str]] = []
    groups: dict[str, dict] = defaultdict(
        lambda: Counter(people=0, events=0, skipped=0, played=0, finished=0, likes=0) | {"ms": []}
    )
    for kind, events in generate(plan_day.load(args.csv), args.users, args.date, posts, args.seed):
        g = groups[kind]
        g["people"] += 1
        g["events"] += len(events)
        for at, message in events:
            rows.append((at, json.dumps(message, ensure_ascii=False, separators=(",", ":"))))
            body = message["payload"]
            if message["event_type"] == "post.exposed":
                g["ms"].append(body["visible_ms"])
                g["skipped"] += body["visible_ms"] < 500
            elif message["event_type"] == "video.watched":
                g["played"] += 1
                g["finished"] += body["completed"]
            elif message["event_type"] == "like.added":
                g["likes"] += 1
    rows.sort()
    with args.out.open("w", encoding="utf-8", newline="\n") as f:
        f.writelines(line + "\n" for _, line in rows)
    print(summary(groups))
    size = args.out.stat().st_size / 1024 / 1024
    print(f"{len(rows):,}건, {size:.0f}MB, {time.perf_counter() - began:.0f}초 → {args.out}")


if __name__ == "__main__":
    main()
