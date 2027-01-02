"""가상 회원의 기억(simulation/live/memory.py)을 실제 앱에 붙여 확인한다."""

import importlib
import json
import random
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.events.test_live_simulator import (  # noqa: F401
    CONFIG,
    go,
    live,
    scenario,
    visit,
    world,
)
from tests.helpers import signed_up
from tmi_sns.modules.accounts.models import User
from tmi_sns.modules.posts.models import Comment, Post

# 위의 test_live_simulator가 simulation/live를 경로에 넣는다.
memory = importlib.import_module("memory")
words = importlib.import_module("words")

NOON = datetime(2026, 12, 29, 3, tzinfo=UTC)
SOCIAL = {"comments": 0, "post": True, "answer": 1.0, "topic": "라떼", "casual": True}


def story(who: str, thread: int, step: int, content: str = "") -> dict:
    return {
        "id": f"{who}-{thread}-{step}",
        "persona_id": who,
        "thread": thread,
        "step": step,
        "title": f"목도리 {thread}-{step}",
        "content": content or f"{who} 목도리 뜨는 중 {thread}-{step}",
        "tags": ["뜨개질"],
        "comments": {"casual": ["몇 단까지 떴어?"], "polite": ["몇 단까지 뜨셨어요?"]},
    }


@pytest.fixture
def book(tmp_path, monkeypatch):
    """이야기 두 개(세 편, 두 편)가 있는 문장 폴더."""
    folder = tmp_path / "phrases"
    folder.mkdir()
    items = [story("P0", 1, 3), *(story("P0", 1, n) for n in (1, 2))]
    items += [story("P0", 2, n) for n in (1, 2)]
    text = "".join(json.dumps(i, ensure_ascii=False) + "\n" for i in items)
    (folder / "stories.jsonl").write_text(text, encoding="utf-8")
    monkeypatch.setattr(live, "PHRASES", folder)
    monkeypatch.setattr(words, "BOOK", words.Book())
    monkeypatch.setattr(memory, "TELL", 1)
    return folder


def remember(tmp_path, book):
    return memory.Memory(tmp_path / "memory", book)


def test_story_goes_in_order_and_waits_a_day(tmp_path, book):
    own, rng, now, told = remember(tmp_path, book), random.Random(1), NOON, []
    for _ in range(12):
        item = own.next_story("P0", rng, now, 12)
        if item:
            own.wrote("P0", len(told), item, now, item)
            told.append((item["thread"], item["step"], now))
        now += timedelta(hours=7)
        own = remember(tmp_path, book)  # 다시 켜도 이어진다
    for thread, last in ((1, 3), (2, 2)):
        steps = [(step, at) for number, step, at in told if number == thread]
        assert [step for step, _ in steps] == list(range(1, last + 1))
        gaps = [b[1] - a[1] for a, b in zip(steps, steps[1:], strict=False)]
        assert min(gaps) >= memory.GAP
    assert len(own.of("P0")["posts"]) == 5
    assert own.next_story("없는 사람", rng, now, 12) is None


def test_comment_that_fits_a_story_is_said_once(tmp_path, book):
    remember(tmp_path, book)
    content = story("P0", 1, 1)["content"]
    said = [words.BOOK.comment(random.Random(n), True, content) for n in range(5)]
    assert said[0] == "몇 단까지 떴어?" and said.count("몇 단까지 떴어?") == 1


def test_more_comments_made_for_a_story_are_used_too(tmp_path, book):
    item = story("P0", 1, 1)
    more = {"id": item["id"], "casual": ["실은 뭐 샀어?", "목 안 따가워?"], "polite": []}
    more["replies"] = [{"to": "목 안 따가워?", "casual": True, "text": "장갑 끼면 낫더라"}]
    (book / "story-comments.jsonl").write_text(json.dumps(more) + "\n", encoding="utf-8")
    words.BOOK = words.Book(book)
    remember(tmp_path, book)
    said = {words.BOOK.comment(random.Random(n), True, item["content"]) for n in range(3)}
    assert said == {"몇 단까지 떴어?", *more["casual"]}
    # 그 댓글에 맞게 지어 둔 답글은 끝맺음이 달라도 알아보고 한 번만 쓴다
    others = [{"id": 1, "content": "다른 말"}, {"id": 2, "content": "목 안 따가워"}]
    to, text = words.BOOK.answer(random.Random(1), True, item["content"], others, 12)
    assert to["id"] == 2 and text.startswith("장갑 끼면 낫더라")
    assert words.BOOK.answer(random.Random(1), True, item["content"], others, 12) is None


def test_broken_memory_file_does_not_stop_anyone(tmp_path, book):
    own = remember(tmp_path, book)
    own.wrote("P0", 1, story("P0", 1, 1), NOON, None)
    (tmp_path / "memory/P0.json").write_text("{깨짐", encoding="utf-8")
    assert remember(tmp_path, book).of("P0")["posts"] == []


def test_people_react_more_to_those_they_talked_with(tmp_path, book):
    own = remember(tmp_path, book)
    own.know("sim_1")
    for _ in range(20):
        own.met("P0", "sim_1")
        own.met("P0", "real_member")
    assert own.warmth("P0", "sim_1") == 1 + memory.CLOSER * memory.CLOSEST
    assert own.warmth("P0", "real_member") == own.warmth("P0", None) == 1
    assert "real_member" not in (tmp_path / "memory/P0.json").read_text(encoding="utf-8")


def talking(monkeypatch, world, book, new_client, engine):  # noqa: F811
    """P0이 글을 쓰고, 가상 회원과 실제 회원이 댓글을 단다."""
    config, root = world
    config = config | {"memory": True}
    go(monkeypatch, (config, root), [visit(1, 0, who="P0", social=SOCIAL, queries=[], views=5)])
    quiet = SOCIAL | {"post": False}
    go(monkeypatch, (config, root), [visit(2, 1, who="P1", social=quiet, queries=[], views=5)])
    with Session(engine) as db:
        me, friend = (db.scalar(select(User.id).where(User.handle == f"sim_{n}")) for n in (0, 1))
        post = db.scalar(select(Post).where(Post.author_id == me))
        assert post.content.startswith("P0 목도리")
        db.add(Comment(post_id=post.id, author_id=friend, content="실은 어디서 샀어?"))
        post.comment_count += 1
        db.commit()
        post_id = post.id
    real = signed_up(new_client(), "real_one")
    body = {"content": "실제 회원이 쓴 비밀 이야기"}
    assert real.post(f"/api/posts/{post_id}/comments", json=body).status_code == 201
    return (config, root), post_id


def replies(engine) -> dict[str, str]:
    """원댓글 → 답글"""
    with Session(engine) as db:
        rows = {row.id: row for row in db.scalars(select(Comment))}
        return {rows[r.parent_id].content: r.content for r in rows.values() if r.parent_id}


def test_prepared_answer_is_given_the_next_day(world, engine, new_client, book, monkeypatch):  # noqa: F811
    monkeypatch.setattr(memory, "LATER", 1)
    place, _ = talking(monkeypatch, world, book, new_client, engine)
    quiet = SOCIAL | {"post": False}
    go(monkeypatch, place, [visit(3, 0, who="P0", social=quiet, queries=[], views=5)])
    # 가상 회원의 댓글은 미루고, 실제 회원의 댓글은 평소처럼 답한다.
    assert set(replies(engine)) == {"실제 회원이 쓴 비밀 이야기"}
    kept = (place[1] / "state/memory/P0.json").read_text(encoding="utf-8")
    assert "실은 어디서 샀어?" in kept and "비밀" not in kept and "real_one" not in kept
    [asked] = json.loads(kept)["comments"]
    answers = {str(asked["id"]): "시장 안쪽 실 가게에서 샀어"}
    (book / "answers.json").write_text(json.dumps(answers), encoding="utf-8")
    go(monkeypatch, place, [visit(4, 0, who="P0", social=quiet, queries=[], views=5)])
    assert replies(engine)["실은 어디서 샀어?"] == "시장 안쪽 실 가게에서 샀어"


def test_without_prepared_answer_it_still_answers(world, engine, new_client, book, monkeypatch):  # noqa: F811
    monkeypatch.setattr(memory, "LATER", 1)
    place, _ = talking(monkeypatch, world, book, new_client, engine)
    quiet = SOCIAL | {"post": False}
    go(monkeypatch, place, [visit(3, 0, who="P0", social=quiet, queries=[], views=5)])
    monkeypatch.setattr(memory, "WAIT", timedelta(0))
    go(monkeypatch, place, [visit(4, 0, who="P0", social=quiet, queries=[], views=5)])
    assert "실은 어디서 샀어?" in replies(engine)


def test_memory_is_off_by_default(world, engine, book, monkeypatch):  # noqa: F811
    go(monkeypatch, world, [visit(1, 0, social=SOCIAL, queries=[], views=5)])
    assert memory.MEMORY is None and not (world[1] / "state/memory").exists()
