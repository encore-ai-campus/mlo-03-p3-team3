"""집계가 MongoDB의 user_activities를 읽는 부분 (#256, #259)."""

import json
import sys
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "data-pipelines/transforms"))
import ad_performance  # noqa: E402
import daily  # noqa: E402
import post_dwell  # noqa: E402

DAY = (datetime.now(UTC) + daily.KST).date() - timedelta(days=1)
NOON = daily.bounds(DAY)[0] + timedelta(hours=12)


class Decimal128:
    """bson.Decimal128 대신 쓴다. 정수와 비교하면 다르다고 나오는 것도 같다."""

    def __init__(self, value: int) -> None:
        self.value = Decimal(value)

    def to_decimal(self) -> Decimal:
        return self.value


def stored(event: dict) -> dict:
    """컨슈머(ingestion/mongodb/activity.py)가 남기는 문서."""
    payload = dict(event["payload"])
    user_id = payload.pop("user_id")

    def number(name, value):
        return Decimal128(value) if name.endswith("_id") and type(value) is int else value

    document = {
        "_id": event["event_id"],
        "event_type": event["event_type"],
        "schema_version": 1,
        "user_id": number("user_id", user_id),
        "aggregate_id": Decimal128(event["aggregate_id"]),
        "occurred_at": datetime.fromisoformat(event["occurred_at"]),
        "payload": {name: number(name, value) for name, value in payload.items()},
        "expires_at": NOON + timedelta(days=30),
    }
    # 서버가 만든 이벤트(ad.served)에는 세션이 없다.
    return document | {k: event[k] for k in ("session_id",) if k in event}


class Collection:
    def __init__(self, documents) -> None:
        self.documents = documents

    def find(self, query, fields):
        self.query = query
        keep = {"_id", *fields}
        kinds, time = query["event_type"]["$in"], query["occurred_at"]
        for document in self.documents:
            if document["event_type"] in kinds and time["$gte"] <= document["occurred_at"]:
                if document["occurred_at"] < time["$lt"]:
                    yield {name: value for name, value in document.items() if name in keep}


def example(kind: str, at: datetime = NOON, **payload) -> dict:
    path = ROOT / f"contracts/events/examples/{kind}.v1.json"
    event = json.loads(path.read_text(encoding="utf-8"))
    event["occurred_at"] = at.isoformat(timespec="milliseconds").replace("+00:00", "Z")
    event["payload"] |= payload
    return event


@pytest.mark.parametrize("kind", [*post_dwell.KINDS, *ad_performance.KINDS])
def test_document_becomes_the_original_message(kind):
    event = example(kind)
    back = daily.from_document(stored(event))
    assert back["payload"] == event["payload"]
    assert type(back["payload"]["user_id"]) is type(event["payload"]["user_id"])
    assert datetime.fromisoformat(back["occurred_at"]) == NOON
    for name in ("event_id", "event_type", "session_id"):
        assert back.get(name) == event.get(name)


def test_visitor_without_account_stays_empty():
    event = example("post.exposed", user_id=None)
    assert daily.from_document(stored(event))["payload"]["user_id"] is None


def test_same_result_as_file():
    kinds = post_dwell.KINDS
    first, end = daily.bounds(DAY)
    events = [example("post.exposed", at) for at in (first, NOON, end - timedelta(milliseconds=1))]
    for n, event in enumerate(events):
        event["event_id"] = f"{n}"
    outside = [example("post.exposed", at) for at in (first - timedelta(milliseconds=1), end)]
    collection = Collection([stored(e) for e in [*events, *outside, example("ad.viewed")]])
    found = list(daily.read_mongo(collection, DAY, kinds))
    assert [event["event_id"] for event in found] == ["0", "1", "2"]
    assert post_dwell.collect(found, DAY) == post_dwell.collect(events, DAY)


def test_expired_days_are_refused():
    """원본이 일부 지워진 날을 다시 계산하면 멀쩡한 결과를 줄어든 숫자로 덮어쓴다."""
    now = datetime.now(UTC)
    kept = (now + daily.KST - daily.KEEP).date() + timedelta(days=1)
    assert list(daily.read_mongo(Collection([]), kept, post_dwell.KINDS)) == []
    with pytest.raises(SystemExit, match="지워졌을 수"):
        list(daily.read_mongo(Collection([]), kept - timedelta(days=1), post_dwell.KINDS))


@pytest.mark.parametrize("given", [[], ["--mongo", "--file", "day.jsonl"]])
def test_one_source_is_required(monkeypatch, given):
    monkeypatch.setattr(sys, "argv", ["post_dwell.py", "--date", str(DAY), *given])
    with pytest.raises(SystemExit) as stopped:
        post_dwell.main()
    assert stopped.value.code == 2
