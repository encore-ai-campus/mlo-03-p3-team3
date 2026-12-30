"""§4.6 검색 순위와 공개된 세 단어의 같은 기준 점유율을 검증한다."""

from datetime import datetime, timedelta

import pytest

from tests.helpers import set_user
from tmi_admin.modules.analytics import search_rank_source as source

RANK = "/api/admin/keywords"
INTEREST = RANK + "/interest"
PARAMS = {"from": "2026-12-29T07:00Z", "to": "2026-12-29T08:00Z"}
AT = datetime(2026, 12, 29, 7)
HOUR = timedelta(hours=1)


def sample(offset, key, word, count, people, pending=False):
    return dict(
        bucket_start=AT + offset * HOUR,
        keyword_id=key,
        word=word,
        searches=count,
        unique_searchers=people,
        is_provisional=pending,
        computed_at=AT + HOUR,
    )


@pytest.fixture
def data(engine, monkeypatch):
    set_user(engine, "tester1", role="analyst")
    rows = [
        sample(-1, 0, None, 0, 0),
        sample(0, 0, None, 0, 0),
        sample(-1, 1, "축구", 200, 123),
        sample(0, 1, "축구", 300, 180),
        sample(-1, 2, "야간버스", 20, 15),
        sample(0, 2, "야간버스", 120, 85),
        sample(0, 3, "첫눈", 80, 63),
        sample(-1, 4, "기타", 780, 230),
        sample(0, 4, "기타", 1500, 517),
    ]
    monkeypatch.setattr(
        source, "read", lambda db, start, end: [r for r in rows if start <= r["bucket_start"] < end]
    )
    return rows


def test_reference_numbers_and_normalized_interest(staff_client, data):
    report = staff_client.get(RANK, params=PARAMS).json()
    assert report["ranking_state"] == "final"
    assert [row["word"] for row in report["items"]] == ["기타", "축구", "야간버스", "첫눈"]
    _, football, bus, snow = report["items"]
    assert football["volume"] == 300 and football["growth"] == 50
    assert bus["growth"] == 500 and bus["rising"]
    assert snow["comparison_state"] == "new" and snow["growth"] is None
    result = staff_client.get(INTEREST, params=PARAMS | {"keyword_id": [1, 2, 3]})
    assert result.status_code == 200, result.text
    points = result.json()["points"]
    assert [[v["share"] for v in point["values"]] for point in points] == [[20, 2, 0], [15, 6, 4]]
    assert [[v["index"] for v in point["values"]] for point in points] == [
        [100, 10, 0],
        [75, 30, 20],
    ]
    # 선택을 바꾸면 같은 시점도 새 최대치로 다시 정규화한다.
    points = staff_client.get(INTEREST, params=PARAMS | {"keyword_id": [2]}).json()["points"]
    assert points[1]["values"][0]["index"] == 100


def test_tie_breaks_and_sample_protection(staff_client, data):
    data.extend(
        [
            sample(-1, 5, "가", 9, 5),
            sample(0, 5, "가", 80, 80),
            sample(-1, 6, "나", 21, 4),
            sample(0, 6, "나", 80, 80),
            sample(0, 7, "숨김", 200, 4),
        ]
    )
    rows = staff_client.get(RANK, params=PARAMS).json()["items"]
    assert [r["word"] for r in rows[-3:]] == ["가", "나", "첫눈"]
    assert rows[-3]["comparison_state"] == "insufficient" and not rows[-3]["rising"]
    assert rows[-2]["comparison_state"] == "protected" and rows[-2]["before"] is None
    assert rows[-2]["growth"] is None
    result = staff_client.get(INTEREST, params=PARAMS | {"keyword_id": 6}).json()
    assert result["points"][0]["values"][0] == {"state": "protected", "share": None, "index": None}
    assert staff_client.get(INTEREST, params=PARAMS | {"keyword_id": 7}).status_code == 404


def test_missing_hour_is_not_zero_and_duplicate_or_hidden_choices_are_denied(
    staff_client, data, engine
):
    data.pop(0)
    rows = staff_client.get(RANK, params=PARAMS).json()["items"]
    assert all(r["comparison_state"] == "missing" and r["before"] is None for r in rows)
    params = PARAMS | {"keyword_id": 1}
    first = staff_client.get(INTEREST, params=params).json()["points"][0]
    assert first["values"][0]["state"] == "missing"
    for selection in [[1, 2, 3, 4], [1, 1], [-1], []]:
        assert (
            staff_client.get(INTEREST, params=PARAMS | {"keyword_id": selection}).status_code == 422
        )
    data[:] = [r for r in data if r["keyword_id"] != 1]
    assert staff_client.get(INTEREST, params=params).status_code == 404
    set_user(engine, "tester1", role="operator")
    assert staff_client.get(INTEREST, params=params).status_code == 403


def test_zero_denominator_and_bucket_outside_selected_period(staff_client, data):
    data[:] = [r for r in data if r["bucket_start"] == AT or r["keyword_id"] == 0]
    data.append(sample(-2, 1, "축구", 9000, 500))
    params = PARAMS | {"keyword_id": 1}
    points = staff_client.get(INTEREST, params=params).json()["points"]
    assert points[0]["values"][0] == {"state": "empty", "share": None, "index": None}
    assert points[1]["values"][0]["index"] == 100
    assert staff_client.get(RANK, params=PARAMS).json()["items"][1]["comparison_state"] == "new"


def test_hourly_schema_and_current_review_gate(staff_client, engine):
    from sqlalchemy import text

    from tmi_admin.modules.analytics.models import SearchRankHourly

    set_user(engine, "tester1", role="analyst")
    with engine.begin() as db:
        db.execute(
            text("""INSERT INTO search_keywords(id,normalized,review_status,first_seen_at)
        VALUES (1,'공개','approved',CURRENT_TIMESTAMP),(2,'미승인','pending',CURRENT_TIMESTAMP),
        (3,'제외','excluded',CURRENT_TIMESTAMP),(4,'０１０-１２３４-５６７８','approved',CURRENT_TIMESTAMP)""")
        )
        records = [
            sample(-1, 0, None, 0, 0),
            sample(0, 0, None, 0, 0, True),
            sample(0, 1, None, 30, 8, True),
            sample(0, 2, None, 120, 60, True),
            sample(0, 3, None, 180, 50, True),
            sample(0, 4, None, 390, 180, True),
        ]
        db.execute(
            SearchRankHourly.__table__.insert(),
            [{k: v for k, v in r.items() if k != "word"} for r in records],
        )
    result = staff_client.get(RANK, params=PARAMS).json()
    assert result["ranking_state"] == "provisional"
    (row,) = result["items"]
    assert (row["word"], row["volume"], row["before"]) == ("공개", 30, 0)
    params = PARAMS | {"keyword_id": 1}
    assert (
        staff_client.get(INTEREST, params=params).json()["points"][-1]["values"][0]["share"] == 100
    )
    with engine.begin() as db:
        db.execute(text("UPDATE search_keywords SET review_status='excluded' WHERE id=1"))
    assert staff_client.get(RANK, params=PARAMS).json()["items"] == []
    assert staff_client.get(INTEREST, params=params).status_code == 404


def test_multi_hour_peak_and_week_ago_period(staff_client, data):
    data.extend(
        [
            sample(-168, 0, None, 0, 0),
            sample(-169, 0, None, 0, 0),
            sample(-168, 1, "축구", 11, 4),
            sample(-169, 1, "축구", 10, 3),
            sample(-168, 2, "야간버스", 10, 5),
        ]
    )
    params = PARAMS | {"from": "2026-12-29T06:00Z", "compare": "week_ago", "granularity": "day"}
    rows = staff_client.get(RANK, params=params).json()["items"]
    assert rows[1]["volume"] == 500 and rows[1]["hourly_peak"] == 180
    assert rows[1]["comparison_state"] == "protected" and rows[1]["before"] is None
    result = staff_client.get(INTEREST, params=params | {"keyword_id": [1, 2]}).json()
    previous, current = result["points"]
    assert previous["label"] == "2026-12-22" and current["label"] == "2026-12-29"
    assert previous["values"][0]["state"] == "protected"
    assert current["values"][0]["share"] == 16.6667
    data[:] = [r for r in data if r["bucket_start"] != AT - HOUR]
    assert staff_client.get(RANK, params=params).json()["ranking_state"] == "missing"


def test_missing_schema_only_and_read_errors_are_distinct(staff_client, engine, monkeypatch):
    from sqlalchemy.exc import OperationalError

    set_user(engine, "tester1", role="analyst")
    assert source.missing_table(
        OperationalError("", {}, Exception(1146, "tmi_admin.search_rank_hourly"))
    )
    assert not source.missing_table(
        OperationalError("", {}, Exception(1146, "tmi.search_keywords"))
    )

    def denied(*args):
        raise OperationalError("", {}, Exception(1142, "search_rank_hourly"))

    monkeypatch.setattr(source, "read", denied)
    assert staff_client.get(RANK, params=PARAMS).status_code == 503
    assert staff_client.get(INTEREST, params=PARAMS | {"keyword_id": 1}).status_code == 503


def test_marker_missing_excludes_all_uncommitted_terms(staff_client, engine):
    from sqlalchemy import text
    from sqlalchemy.orm import Session

    from tmi_admin.modules.analytics.models import SearchRankHourly

    set_user(engine, "tester1", role="analyst")
    with Session(engine) as db:
        db.execute(
            text(
                "INSERT INTO search_keywords(id,normalized,review_status,first_seen_at) "
                "VALUES(1,'승인','approved',CURRENT_TIMESTAMP)"
            )
        )
        db.add(
            SearchRankHourly(
                bucket_start=AT,
                keyword_id=1,
                searches=30,
                unique_searchers=20,
                computed_at=AT + HOUR,
                is_provisional=True,
            )
        )
        db.commit()
        assert source.initialized(db)
        assert source.read(db, AT, AT + HOUR) == []
    report = staff_client.get(RANK, params=PARAMS).json()
    assert report["ranking_state"] == "missing" and not report["items"]


@pytest.mark.parametrize("field", ["computed_at", "is_provisional"])
def test_mixed_hour_blocks_comparisons_until_recovered(staff_client, engine, field):
    import csv
    from io import StringIO

    from sqlalchemy import text, update

    from tmi_admin.modules.analytics.models import SearchRankHourly as Rank

    set_user(engine, "tester1", role="analyst")
    rows = []
    for offset in (-1, 0):
        rows.extend(
            [
                sample(offset, 0, None, 0, 0),
                sample(offset, 1, None, 30, 8),
                sample(offset, 2, None, 12, 7),
            ]
        )
    with engine.begin() as db:
        db.execute(
            text(
                "INSERT INTO search_keywords(id,normalized,review_status,first_seen_at) "
                "VALUES(1,'공개','approved',CURRENT_TIMESTAMP),(2,'제외','excluded',CURRENT_TIMESTAMP)"
            )
        )
        db.execute(
            Rank.__table__.insert(), [{k: v for k, v in r.items() if k != "word"} for r in rows]
        )
    change = update(Rank).where(Rank.keyword_id == 2, Rank.bucket_start == AT - HOUR)
    with engine.begin() as db:
        db.execute(change.values({field: AT if field == "computed_at" else True}))
    report = staff_client.get(RANK, params=PARAMS).json()
    assert report["comparison_period_state"] == "missing"
    assert report["items"][0]["comparison_state"] == "missing"
    assert report["items"][0]["before"] is None
    points = staff_client.get(INTEREST, params=PARAMS | {"keyword_id": 1}).json()["points"]
    assert points[0]["values"][0]["state"] == "missing"

    def exported():
        response = staff_client.get(
            "/api/admin/stats/search/export", params=PARAMS | {"format": "csv"}
        )
        return next(csv.DictReader(StringIO(response.content.decode("utf-8-sig"))))

    record = exported()
    assert record["비교 기간"] == "" and record["비교 기간 순위 집계"] == "미집계"
    with engine.begin() as db:
        db.execute(change.values({field: AT + HOUR if field == "computed_at" else False}))
    assert exported()["비교 기간"] == "30"
    assert staff_client.get(RANK, params=PARAMS).json()["comparison_period_state"] == "final"
