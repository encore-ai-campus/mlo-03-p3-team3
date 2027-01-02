import random
import re
import uuid
from collections import Counter
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import event, select, text, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from tests.helpers import signed_up
from tmi_sns.common import event_log
from tmi_sns.core.config import load_settings, settings
from tmi_sns.core.pagination import encode_ids
from tmi_sns.db.base import utcnow
from tmi_sns.modules.accounts.models import User
from tmi_sns.modules.feed import recommend
from tmi_sns.modules.posts.models import Post

DWELL_SQL = Path(__file__).resolve().parents[4] / "database/migrations/017_post_dwell_daily.sql"


def add_posts(engine, handle: str, n: int, days_old: float = 0, likes: int = 0) -> list[int]:
    """글쓰기 제한을 거치지 않고 글을 넣는다."""
    with Session(engine) as session:
        author = session.scalar(select(User.id).where(User.handle == handle))
        when = utcnow() - timedelta(days=days_old)
        rows = [
            Post(
                author_id=author, title=f"글 {i}", content="본문", like_count=likes, created_at=when
            )
            for i in range(n)
        ]
        session.add_all(rows)
        session.commit()
        return [row.id for row in rows]


def read(client, cursor=None, limit=20):
    params = {"tab": "recommended", "limit": limit}
    if cursor:
        params["cursor"] = cursor
    response = client.get("/api/feed", params=params)
    assert response.status_code == 200, response.text
    return response.json()


def all_ids(client) -> list[int]:
    page = read(client)
    ids = [item["id"] for item in page["items"]]
    while page["next_cursor"]:
        page = read(client, page["next_cursor"])
        ids += [item["id"] for item in page["items"]]
    return ids


def test_slots_split_twenty_places():
    assert Counter(recommend.SLOTS) == {"P": 1, "F": 6, "D": 1, "T": 5, "I": 7}


def test_without_interests_the_order_is_the_same_as_before():
    """관심을 모르는 회원과 비회원은 관심 자리가 생기기 전과 똑같은 목록을 받는다."""
    pools = {"P": list(range(1, 41)), "F": list(range(41, 61)), "D": list(range(61, 161))}
    places = "".join(recommend.arrange({k: v[:] for k, v in pools.items()}, 20).values())
    assert places == "PFDPFDPPFDPFDPPFDPFD"


def test_popular_posts_fill_the_interest_places_that_are_left():
    """관심 글이 모자라면 T는 발굴 글로, 인기에서 옮겨 온 I는 인기 글로 채운다."""
    pools = {"P": list(range(1, 41)), "F": list(range(41, 61)), "D": list(range(61, 81))}
    full = recommend.arrange(pools | {"T": list(range(101, 121))}, 20)
    assert len(set(full) & set(range(101, 121))) == 12
    short = recommend.arrange(pools | {"T": [101]}, 20)
    assert Counter(short.values()) == {"P": 7, "F": 6, "D": 7}  # 101은 첫 자리(I)에 놓인다


def test_the_first_post_is_mine_or_popular_when_nothing_is_known():
    pools = {"P": list(range(1, 41)), "F": list(range(41, 61)), "D": list(range(61, 81))}
    mine = recommend.arrange({k: v[:] for k, v in pools.items()} | {"T": [101, 102]}, 20)
    assert next(iter(mine)) == 102
    assert next(iter(recommend.arrange(pools, 20))) == 40


def test_related_posts_come_before_random_and_popular_ones():
    """내 관심 태그의 글이 모자라면 이어진 태그의 글을 먼저 쓴다. 기록에는 발굴로 남는다."""
    pools = {"P": list(range(1, 41)), "F": list(range(41, 61)), "D": list(range(61, 81))}
    order = recommend.arrange(pools | {"T": [101, 102], "R": list(range(111, 131))}, 20)
    assert len(set(order) & {101, 102}) == 2
    assert len(set(order) & set(range(111, 131))) == 10
    assert Counter(order.values()) == {"P": 1, "F": 6, "D": 13}


def test_author_multiplier_matches_reference_values():
    values = [round(recommend.author_multiplier(k), 3) for k in range(4)]
    assert values == [1.0, 0.625, 0.438, 0.344]


def test_scroll_has_no_duplicates_and_visits_differ(auth_client, client, engine):
    expected = add_posts(engine, "tester1", 60, likes=3)

    first, second = all_ids(client), all_ids(client)

    assert sorted(first) == sorted(second) == expected
    assert first != second


def test_order_is_kept_while_likes_change(auth_client, client, engine):
    add_posts(engine, "tester1", 40, likes=1)
    page = read(client)
    with Session(engine) as session:
        session.execute(update(Post).values(like_count=Post.id))
        session.commit()

    rest = read(client, page["next_cursor"])
    seen = {item["id"] for item in page["items"]}
    assert len(rest["items"]) == 20 and not seen & {item["id"] for item in rest["items"]}


def test_old_posts_without_likes_get_discovery_slots(auth_client, other_client, client, engine):
    """이관한 글처럼 최신순에서 밀리고 반응이 없는 글도 첫 화면에 나온다."""
    old = set(add_posts(engine, "tester2", 300, days_old=30))
    add_posts(engine, "tester1", 300, likes=5)

    first = [item["id"] for item in read(client)["items"]]

    assert len(old & set(first)) >= 6


def test_excludes_my_blocked_and_hidden_posts(auth_client, other_client, new_client, engine):
    signed_up(new_client(), "tester3")
    add_posts(engine, "tester1", 5, likes=1)
    add_posts(engine, "tester2", 5, likes=1)
    visible = add_posts(engine, "tester3", 5, likes=1)
    with Session(engine) as session:
        session.execute(update(Post).where(Post.id == visible[0]).values(status="hidden"))
        session.commit()
    auth_client.put("/api/users/tester2/block")

    assert sorted(all_ids(auth_client)) == visible[1:]


def test_cursor_cannot_reveal_hidden_posts(auth_client, client, engine):
    shown, hidden = add_posts(engine, "tester1", 2)
    with Session(engine) as session:
        session.execute(update(Post).where(Post.id == hidden).values(status="hidden"))
        session.commit()

    page = read(client, encode_ids([hidden, shown]))
    assert [item["id"] for item in page["items"]] == [shown]


@pytest.mark.parametrize("ids", [["1"], [True], [0], [2**63], list(range(1, 202))])
def test_rejects_bad_cursor(client, ids):
    params = {"tab": "recommended", "cursor": encode_ids(ids)}
    assert client.get("/api/feed", params=params).status_code == 422


def test_empty_service_returns_empty_page(client):
    assert read(client) == {
        "items": [],
        "next_cursor": None,
        "ads": [],
        "feed_request_id": None,
    }


def test_popular_candidates_are_shared_between_requests(auth_client, client, engine):
    add_posts(engine, "tester1", 3, likes=1)
    queries = []
    listener = lambda *args: queries.append(args[2])  # noqa: E731
    event.listen(engine, "before_cursor_execute", listener)
    read(client)
    first = len(queries)
    read(client)
    assert len(queries) - first == first - 1


def test_arrange_uses_overlapping_post_once():
    pools = {"P": [3, 2, 1], "F": [1], "D": [4, 1]}
    assert sorted(recommend.arrange(pools)) == [1, 2, 3, 4]


def test_arrange_names_the_pool_a_post_really_came_from():
    """인기 자리라도 인기 후보가 없으면 발굴 글로 채운다. 기록에는 발굴로 남아야 한다."""
    pools = {"P": [1], "F": [], "D": [3, 2]}
    assert recommend.arrange(pools) == {1: "P", 2: "D", 3: "D"}


def test_one_tag_does_not_fill_the_list_or_come_in_a_row():
    pools = {"P": list(range(1, 101)), "F": [], "D": list(range(101, 201))}
    tags = {post: {1} for post in range(21, 101)}  # 인기 글의 앞쪽 80개가 모두 같은 태그다.
    marked = [post in tags for post in recommend.arrange(pools, 60, tags)]
    assert all(sum(marked[at : at + 20]) <= recommend.SAME_TAG_LIMIT for at in range(41))
    assert not any(a and b for a, b in zip(marked, marked[1:], strict=False))
    assert sum(marked) >= 10


def test_posts_of_one_tag_still_come_when_nothing_else_is_left():
    pools = {"P": list(range(1, 31)), "F": [], "D": []}
    order = recommend.arrange(pools, 30, {post: {1} for post in range(1, 31)})
    assert sorted(order) == list(range(1, 31))


def test_new_posts_of_my_tags_are_recorded_as_discovery():
    order = recommend.arrange({"P": [1, 2], "F": [], "D": [3], "T": [4]}, 4)
    assert order[4] == "D"


# ---- 내보낸 기록 (feed.served) ----


@pytest.fixture
def sent(monkeypatch) -> list[dict]:
    messages = []
    publish = event_log.publish

    def spy(message, key=None):
        if message["event_type"] == "feed.served":
            messages.append(message | {"key": key})
        return publish(message, key)

    monkeypatch.setattr(event_log, "publish", spy)
    return messages


def test_every_page_records_what_was_shown_and_why(
    auth_client, other_client, engine, sent, monkeypatch
):
    monkeypatch.setattr(settings, "feed_interest_percent", 0)
    liked = set(add_posts(engine, "tester2", 5, likes=5))
    add_posts(engine, "tester2", 60, days_old=30)

    first = read(auth_client)
    second = read(auth_client, first["next_cursor"])

    assert len(sent) == 2
    with Session(engine) as session:
        me = session.scalar(select(User.id).where(User.handle == "tester1"))
    pages = [message["payload"] for message in sent]
    for message, page, start in zip(sent, (first, second), (1, 21), strict=True):
        payload = message["payload"]
        assert message["key"] == message["aggregate_id"] == payload["user_id"] == me
        assert payload["post_ids"] == [item["id"] for item in page["items"]]
        assert payload["first_position"] == start
        assert payload["feed_request_id"] == page["feed_request_id"]
        assert payload["ranker_version"] == "slots-3/dwell-0"
    # 이어 받은 쪽도 같은 목록이다. 새로 들어오면 번호가 바뀐다.
    assert pages[0]["feed_request_id"] == pages[1]["feed_request_id"]
    assert read(auth_client)["feed_request_id"] != pages[0]["feed_request_id"]
    why = dict(zip(pages[0]["post_ids"], pages[0]["candidate_sources"], strict=True))
    assert {why[post_id] for post_id in liked & why.keys()} <= {"popular", "discovery"}
    assert {why[post_id] for post_id in why.keys() - liked} == {"discovery"}


def test_followed_authors_and_guests_are_recorded(auth_client, other_client, client, engine, sent):
    add_posts(engine, "tester2", 3, days_old=30)
    auth_client.put("/api/users/tester2/follow")

    read(auth_client)
    read(client)

    member, guest = (message["payload"] for message in sent)
    assert "following" in member["candidate_sources"]
    assert guest["user_id"] is None and "following" not in guest["candidate_sources"]
    assert sent[1]["key"] is None and sent[1]["aggregate_id"] == 0


def test_posts_hidden_between_pages_leave_no_gap(auth_client, client, engine, sent):
    ids = add_posts(engine, "tester1", 40, likes=1)
    first = read(client)
    rest = set(ids) - {item["id"] for item in first["items"]}
    with Session(engine) as session:
        gone = sorted(rest)[:3]
        session.execute(update(Post).where(Post.id.in_(gone)).values(status="hidden"))
        session.commit()

    second = read(client, first["next_cursor"])

    payload = sent[1]["payload"]
    assert payload["post_ids"] == [item["id"] for item in second["items"]]
    assert len(payload["post_ids"]) == len(payload["candidate_sources"]) == 17


@pytest.mark.parametrize(
    "extra",
    [
        None,  # 이 기능보다 먼저 받은 커서
        {"r": "아무거나"},
        {"r": "x", "v": "slots-1/dwell-0", "n": 1, "s": "PP"},
        {"r": str(uuid.uuid4()), "v": "slots-1/dwell-0", "n": 1, "s": "P"},
        {"r": str(uuid.uuid4()), "v": "slots-1/dwell-0", "n": True, "s": "PP"},
        {"r": str(uuid.uuid4()), "v": "<script>", "n": 1, "s": "PP"},
        {"r": str(uuid.uuid4()), "v": "slots-1/dwell-0", "n": 1, "s": [["P"], ["P"]]},
    ],
)
def test_old_or_changed_cursor_still_reads_but_is_not_recorded(
    auth_client, client, engine, sent, extra
):
    ids = add_posts(engine, "tester1", 2)
    page = read(client, encode_ids(ids, extra))
    assert [item["id"] for item in page["items"]] == ids
    assert page["feed_request_id"] is None and sent == []


def test_other_tabs_are_not_recorded(auth_client, client, engine, sent):
    add_posts(engine, "tester1", 2)
    assert client.get("/api/feed").json()["feed_request_id"] is None
    assert sent == []


def test_feed_survives_when_the_record_cannot_be_saved(auth_client, client, engine, monkeypatch):
    ids = add_posts(engine, "tester1", 2)

    def broken(*args, **kwargs):
        raise OperationalError("INSERT", {}, Exception("down"))

    monkeypatch.setattr(recommend, "log_event", broken)
    assert sorted(item["id"] for item in read(client)["items"]) == ids


def test_shuffle_spreads_authors():
    items = [recommend.Candidate(i, 1 if i <= 10 else i, 1.0) for i in range(1, 31)]
    order = recommend._shuffle(items, random.Random(1))[::-1]
    assert sum(i <= 10 for i in order[:15]) <= 3


@pytest.fixture
def dwell(engine, tmp_path, monkeypatch):
    """SQLite에 분석 DB를 붙이고 하루 집계를 넣는다. 표의 열은 실제 SQL에서 가져온다."""

    def attach(connection, _record) -> None:
        connection.execute(f"ATTACH '{tmp_path / 'analytics.db'}' AS tmi_admin")

    event.listen(engine, "connect", attach)
    engine.dispose()
    columns = re.findall(r"^    `(\w+)`", DWELL_SQL.read_text(encoding="utf-8"), re.M)
    with engine.begin() as db:
        db.execute(text(f"CREATE TABLE tmi_admin.post_dwell_daily ({', '.join(columns)})"))
    monkeypatch.setattr(settings, "feed_dwell_percent", 40)

    def add(post_id, skipped, ratio, exposures=100, viewers=50, days_ago=1) -> None:
        row = {
            "stat_date": (utcnow() - timedelta(days=days_ago)).date().isoformat(),
            "post_id": post_id,
            "exposures": exposures,
            "viewers": viewers,
            "grade_skip": skipped,
            "normalized_p50": ratio,
        }
        names, values = ",".join(row), ",".join(f":{name}" for name in row)
        with engine.begin() as db:
            db.execute(
                text(f"INSERT INTO tmi_admin.post_dwell_daily ({names}) VALUES ({values})"),
                row,
            )

    return add


def test_reads_the_table_the_daily_job_writes():
    """이 시험들은 표를 직접 만든다. 표가 다른 DB로 옮겨지면 여기서 잡는다."""
    job = (DWELL_SQL.parents[2] / "data-pipelines/transforms/post_dwell.py").read_text("utf-8")
    written = re.search(r"DELETE FROM (\S+)", job)[1]
    assert f"FROM {written}\n" in recommend._DWELL.text


def popular(engine) -> dict[int, float]:
    with Session(engine) as session:
        return {item.id: item.score for item in recommend.PopularCache().get(session)}


def test_long_reads_rise_and_skipped_posts_sink(auth_client, engine, dwell):
    ids = add_posts(engine, "tester1", 5, likes=3)
    dwell(ids[0], skipped=80, ratio=0.2)
    dwell(ids[2], skipped=40, ratio=1.0)
    dwell(ids[4], skipped=5, ratio=2.5)

    scores = popular(engine)
    base = scores[ids[1]]  # 값이 없는 글
    ratio = {post_id: round(score / base, 3) for post_id, score in scores.items()}

    # 세 글의 자리는 -2/3, 0, 2/3이고 40%만 반영한다. 값이 없는 글은 그대로 남는다.
    assert ratio == {
        ids[0]: pytest.approx(0.733, abs=0.002),
        ids[1]: 1.0,
        ids[2]: pytest.approx(1.0, abs=0.002),
        ids[3]: pytest.approx(1.0, abs=0.002),
        ids[4]: pytest.approx(1.267, abs=0.002),
    }


def test_days_are_weighted_by_exposures_and_old_days_ignored(auth_client, engine, dwell):
    first, second = add_posts(engine, "tester1", 2, likes=3)
    dwell(first, skipped=0, ratio=3.0, exposures=10, viewers=5)
    dwell(first, skipped=0, ratio=1.0, exposures=90, days_ago=2)  # 평균 1.2
    dwell(second, skipped=0, ratio=1.5)
    dwell(second, skipped=0, ratio=0.1, exposures=9000, days_ago=9)

    scores = popular(engine)
    assert scores[second] > scores[first]


def test_video_uses_skips_only(auth_client, engine, dwell):
    watched, skipped = add_posts(engine, "tester1", 2, likes=3)
    dwell(watched, skipped=5, ratio=None)
    dwell(skipped, skipped=90, ratio=None)

    scores = popular(engine)
    assert scores[watched] / scores[skipped] == pytest.approx(1.2 / 0.8, abs=0.01)


@pytest.mark.parametrize(("exposures", "viewers"), [(49, 49), (5000, 19)])
def test_few_exposures_or_viewers_change_nothing(auth_client, engine, dwell, exposures, viewers):
    """한 사람이 여러 번 봐서 점수를 올리지 못한다."""
    ids = add_posts(engine, "tester1", 2, likes=3)
    dwell(ids[0], skipped=0, ratio=3.0, exposures=exposures, viewers=viewers)
    dwell(ids[1], skipped=60, ratio=0.5)

    scores = popular(engine)
    assert scores[ids[0]] == pytest.approx(scores[ids[1]], rel=0.001)


def test_turned_off_keeps_scores_and_reads_nothing(auth_client, engine, dwell, monkeypatch):
    ids = add_posts(engine, "tester1", 3, likes=3)
    dwell(ids[0], skipped=90, ratio=0.1)
    monkeypatch.setattr(settings, "feed_dwell_percent", 0)
    queries = []
    event.listen(engine, "before_cursor_execute", lambda *args: queries.append(args[2]))

    scores = popular(engine)

    assert max(scores.values()) == pytest.approx(min(scores.values()), rel=0.001)
    assert len(queries) == 1


def test_missing_table_keeps_the_feed(auth_client, client, engine, monkeypatch, caplog):
    ids = add_posts(engine, "tester1", 3, likes=3)
    monkeypatch.setattr(settings, "feed_dwell_percent", 40)

    assert sorted(all_ids(client)) == ids
    assert "체류 시간 집계를 읽지 못해" in caplog.text


@pytest.mark.parametrize(("value", "ok"), [("", True), ("50", True), ("-1", False), ("51", False)])
def test_percent_is_checked_at_start(monkeypatch, value, ok):
    monkeypatch.setenv("FEED_DWELL_PERCENT", value)
    if ok:
        assert load_settings().feed_dwell_percent == int(value or 0)
    else:
        with pytest.raises(RuntimeError, match="FEED_DWELL_PERCENT"):
            load_settings()
