"""추천 글 반응과 취소를 로컬 API와 DB에서 대조한다."""

from collections import Counter
from unittest.mock import Mock

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from tests.events.test_live_simulator import go, live, scenario, visit, world  # noqa: F401
from tmi_sns.modules.posts.models import Bookmark, HiddenPost, PostLike, Repost


@pytest.mark.parametrize("read,undo", [(0, 0), (1, 0), (1, 1)])
def test_reactions_in_db(world, engine, monkeypatch, read, undo):  # noqa: F811
    monkeypatch.setattr(scenario, "READ_DISLIKE", read)
    monkeypatch.setattr(scenario, "UNDO_DISLIKE", undo)
    monkeypatch.setattr(scenario, "UNDO_TOUCH", undo)
    monkeypatch.setattr(scenario, "LEAVE_TAB", 0)
    monkeypatch.setattr(scenario, "REPOST", 1)
    monkeypatch.setattr(scenario.Visitor, "dwell", lambda *_: 5000)
    visits = []
    for n, kind in enumerate(list(scenario.HABITS)[:3]):
        habit = scenario.HABITS[kind]._replace(skip=0, detail=int(n == 2), like=int(n == 1))
        monkeypatch.setitem(scenario.HABITS, kind, habit)
        monkeypatch.setitem(scenario.BOOKMARK, kind, 1)
        visits.append(visit(n, n, type=kind, views=2, queries=[]))
    _, folder, _ = go(monkeypatch, world, visits)
    assert not live.rows(folder, "errors.csv")
    counts = Counter(r[1] for r in live.rows(folder, "touches.csv"))
    with Session(engine) as db:
        for name, table, total in [
            ("dislike", HiddenPost, 2 * read),
            ("like", PostLike, 2),
            ("bookmark", Bookmark, 2),
            # 좋아요를 취소한 글은 다시 건드리지 않는다.
            ("repost", Repost, 2 * (1 - undo)),
        ]:
            assert counts[name] == total
            assert counts["un" + name] == total * undo
            assert db.scalar(select(func.count()).select_from(table)) == total * (1 - undo)
    if undo:
        report = live.report(folder)
        for label in ("관심 없음 되돌리기", "좋아요 취소", "저장 취소"):
            assert f"{label} 2개" in report


def reader(monkeypatch, **changes):
    for key in ("READ_DISLIKE", "UNDO_DISLIKE", "UNDO_TOUCH", "DISLIKE"):
        monkeypatch.setattr(scenario, key, 1)
    client = Mock()
    client.call.return_value = (204, None)
    data = visit(1, type="TALKER", can=["not_interested"]) | changes
    user = scenario.Visitor(data, client, scenario.VirtualClock(0), Mock())
    user.habit = user.habit._replace(skip=0, detail=0, like=0)
    user.dwell = Mock(return_value=5000)
    return user


@pytest.mark.parametrize("tab", ["latest", "following"])
def test_other_tabs(monkeypatch, tab):
    user = reader(monkeypatch, tab=tab)
    user.look({"id": 1, "title": "글"}, 1, "navigate")
    user.client.call.assert_not_called()


@pytest.mark.parametrize("flag", ["is_mine", "liked_by_me", "bookmarked_by_me"])
def test_existing_reactions(monkeypatch, flag):
    user = reader(monkeypatch)
    user.look({"id": 1, "title": "글", flag: True}, 1, "navigate")
    user.client.call.assert_not_called()


@pytest.mark.parametrize("skip", [0, 1])
def test_old_server(monkeypatch, skip):
    user = reader(monkeypatch, can=[])
    user.habit = user.habit._replace(skip=skip)
    user.look({"id": 1, "title": "글"}, 1, "navigate")
    user.client.call.assert_not_called()


@pytest.mark.parametrize("last", [4999, 5000])
def test_last_exposure(monkeypatch, last):
    user = reader(monkeypatch)
    monkeypatch.setattr(scenario, "LEAVE_TAB", 1)
    user.dwell.side_effect = [7000, last]
    user.wait = Mock()
    post = {"id": 1, "title": "글"}
    user.look(post, 1, "scroll")
    if last < 5000:
        user.client.call.assert_not_called()
        return
    user.dislike(post, "again")
    assert not user.touch("like", post)
    put, delete = user.client.call.call_args_list
    assert put.args[3] == {"impression_id": user.waiting[-1]["payload"]["impression_id"]}
    assert delete.args == ("undislike", "DELETE", "/api/posts/1/hide")
    assert 2000 <= user.wait.call_args.args[0] <= 8000


def test_zero_rates_match_original_visit(monkeypatch):
    user = reader(monkeypatch)
    for key in ("READ_DISLIKE", "UNDO_DISLIKE", "UNDO_TOUCH"):
        monkeypatch.setattr(scenario, key, 0)
    del user.dwell
    user.habit = user.habit._replace(like=0.5)
    for i in range(5):
        user.look({"id": i, "title": "test"}, i, "navigate")
    # 변경 전 같은 방문의 노출 시간, 좋아요와 바로 다음 난수
    assert [e["payload"]["visible_ms"] for e in user.waiting] == [1956, 3694, 500, 3714, 1096]
    assert user.touched == {("like", i) for i in (1, 2, 4)}
    assert user.rng.random() == 0.5959122219468125


@pytest.mark.parametrize(
    "post,asked",
    [({"reposted_by_me": False}, 1), ({}, 0), ({"reposted_by_me": False, "is_mine": True}, 0)],
)
def test_reposts_only_others_posts_on_a_server_that_knows_it(monkeypatch, post, asked):
    monkeypatch.setattr(scenario, "REPOST", 1)
    user = reader(monkeypatch)
    user.repost({"id": 1, "title": "글"} | post, "00000000-0000-4000-8000-000000000001")
    puts = [c.args[2] for c in user.client.call.call_args_list if c.args[1] == "PUT"]
    assert puts == ["/api/posts/1/repost"] * asked
