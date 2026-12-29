"""저장소 예제를 변경하지 않고 입력별 허용 문서와 실패 코드를 확인한다."""

import stat
from datetime import datetime

from runtime import KINDS, example, line, logstash, read_lines, source


def cases():
    for kind in KINDS:
        yield example(kind)
    for kind in ("hidden", "deleted"):
        event = example(kind)
        event["event_type"] = "post.captured"
        yield event
    event = example("updated")
    event["payload"].update(title="TMI 겨울 123 | C++ #바다 😃", content="a_%\n🚀")
    event["event_seq"] = 2**63 - 1
    event["aggregate_id"] = event["payload"]["post_id"] = 2**64 - 1
    yield event


def invalid():
    yield '50605|{"secret":"NEVER_LOG",\n', "invalid_json"
    yield line([example("created")], "50605"), "object"
    yield line(None, "50605"), "object"
    for key in ("", "505", "050605"):
        yield line(example("created"), key), "message_key"
    for field, value, code in [
        ("schema_version", 1, "schema_version"),
        ("schema_version", 2.0, "schema_version"),
        ("aggregate_type", "comment", "aggregate_type"),
        ("event_type", "post.unknown", "event_type"),
        ("event_id", "invalid", "event_id"),
        ("aggregate_id", 50, "aggregate_id"),
        ("extra", "NEVER_LOG", "envelope"),
        ("payload", [], "payload"),
    ]:
        event = example("created")
        event[field] = value
        yield line(event, "50605"), code
    for seq in (None, 0, -1, 1.5, True, "1", 2**63):
        event = example("created")
        if seq is None:
            del event["event_seq"]
        else:
            event["event_seq"] = seq
        yield line(event), "event_seq"
    for field, value, code in [
        ("post_id", None, "post_id"),
        ("post_id", 0, "post_id"),
        ("author_id", None, "author_id"),
        ("author_id", 2**64, "author_id"),
        ("created_at", "2026-02-30T10:01:11.000Z", "created_at"),
        ("created_at", "2026-03-02T10:01:11.000", "created_at"),
        ("created_at", "bad", "created_at"),
        ("status", "archived", "status"),
        ("content", 4, "text"),
        ("title", False, "text"),
        ("extra", "NEVER_LOG", "fields"),
        ("tags", [3], "tags"),
        ("version", "3", "version"),
    ]:
        event = example("created")
        if value is None:
            del event["payload"][field]
        else:
            event["payload"][field] = value
        yield line(event), code
    for kind in KINDS[:-1]:
        event = example(kind)
        event["payload"]["status"] = (
            "active" if kind in ("hidden", "deleted") else "deleted"
        )
        yield line(event), "status"
    for kind in ("hidden", "deleted"):
        for field in ("title", "content", "tags"):
            event = example(kind)
            event["payload"][field] = ["NEVER_LOG"] if field == "tags" else "NEVER_LOG"
            yield line(event), "private_text"


def verify(root):
    expected = list(cases())
    bad = list(invalid())
    with logstash(root) as proc:
        proc.stdin.writelines(line(event) for event in expected)
        proc.stdin.writelines(row for row, _ in bad)

    results = read_lines(root / "results.jsonl")
    rejected = root / "failed.jsonl"
    errors = read_lines(rejected)
    assert len(results) == len(expected), (len(results), len(errors))
    for doc, event in zip(results, expected, strict=True):
        assert doc.pop("test_meta") == {
            "id": str(event["aggregate_id"]),
            "seq": event["event_seq"],
            "event_id": event["event_id"],
            "route": "index",
        }
        assert doc == source(event), event["event_type"]
    assert stat.S_IMODE(rejected.stat().st_mode) == 0o600
    for row, (_, code) in zip(errors, bad, strict=True):
        datetime.fromisoformat(row.pop("failed_at"))
        assert row == {
            "topic": "tmi.posts.changed.v1",
            "partition": 3,
            "offset": 123,
            "failure_type": "parse" if code == "invalid_json" else "contract",
            "code": code,
        }, (code, row.get("code"))
    for name in ("failed.jsonl", "results.jsonl", "console"):
        assert "NEVER_LOG" not in (root / name).read_text()
    print(f"PASS examples=6 valid={len(results)} rejected={len(errors)}")
