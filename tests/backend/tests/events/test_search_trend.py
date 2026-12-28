"""검색 트렌드로 글감 찾기 (#319, data-pipelines/ingestion/trends/search_trend.py)."""

import io
import json
import re
import sys
from datetime import date, timedelta
from pathlib import Path
from urllib.error import HTTPError, URLError

import pytest

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "data-pipelines/ingestion/trends"))
import search_trend as trend  # noqa: E402

LAST = date(2026, 12, 23)
RUN = trend.Topic("운동", "러닝", ["러닝", "달리기"])


def days(before: float, recent: float, skip: int = 0) -> dict[date, float]:
    values = [before] * 7 + [recent] * 7
    return {LAST - timedelta(days=13 - n): v for n, v in enumerate(values) if n >= skip}


@pytest.fixture
def calls(monkeypatch):
    """네이버 대신 정해 둔 답을 차례로 준다."""
    sent, answers = [], []

    def fake(request, timeout):
        sent.append(request)
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return io.BytesIO(json.dumps(answer).encode())

    monkeypatch.setattr(trend, "urlopen", fake)
    monkeypatch.setattr(trend.time, "sleep", lambda _: None)
    fake.sent, fake.answers = sent, answers
    return fake


def failed(code: int) -> HTTPError:
    return HTTPError(trend.URL, code, "", {}, None)


def test_keywords_match_persona_interests():
    topics = trend.load_topics(ROOT / "data-pipelines/ingestion/trends/keywords.json")
    source = (ROOT / "simulation/personas/generate.py").read_text(encoding="utf-8")
    block = source.split("INTEREST_KO = {")[1].split("}")[0]
    assert {t.interest for t in topics} == set(re.findall(r': "(.+?)"', block))


@pytest.mark.parametrize(
    ("group", "message"), [({"가": []}, "1~20개"), ({"가": ["ㄱ"] * 21}, "1~20개")]
)
def test_wrong_keywords_are_refused(tmp_path, group, message):
    path = tmp_path / "k.json"
    path.write_text(json.dumps({"운동": group}), encoding="utf-8")
    with pytest.raises(SystemExit, match=message):
        trend.load_topics(path)


def test_growth_compares_two_weeks():
    assert trend.growth(days(10, 15), LAST) == 1.5
    assert trend.growth(days(10, 15, skip=2), LAST) == pytest.approx(2.1)  # 12일
    assert trend.growth(days(10, 15, skip=3), LAST) is None  # 11일
    assert trend.growth({}, LAST) is None


def test_pick_orders_and_limits_one_interest():
    def topic(interest, name):
        return trend.Topic(interest, name, [name])

    found = [
        (topic("운동", "가"), 1.5),
        (topic("운동", "나"), 1.9),
        (topic("운동", "다"), 1.7),
        (topic("여행", "라"), 1.3),
        (topic("여행", "마"), 1.29),
        (topic("여행", "바"), None),
    ]
    assert [r.topic for r in trend.pick(found)] == ["나", "다", "라"]


def test_request_asks_one_topic_for_two_weeks(calls):
    calls.answers.append({"results": [{"data": [{"period": "2026-12-23", "ratio": 100}]}]})
    assert trend.ask(RUN, LAST, {"X-Key": "k"}) == {LAST: 100}
    [request] = calls.sent
    body = json.loads(request.data)
    assert (body["startDate"], body["endDate"]) == ("2026-12-10", "2026-12-23")
    assert body["keywordGroups"] == [{"groupName": "러닝", "keywords": ["러닝", "달리기"]}]


def test_server_errors_are_retried_then_reported(calls):
    calls.answers += [failed(500), URLError("x"), {"results": [{"data": []}]}]
    assert trend.ask(RUN, LAST, {}) == {}
    calls.answers += [failed(500)] * 3
    with pytest.raises(SystemExit, match="500"):
        trend.ask(RUN, LAST, {})
    calls.answers += [URLError("x")] * 3
    with pytest.raises(SystemExit, match="연결하지 못했습니다"):
        trend.ask(RUN, LAST, {})


@pytest.mark.parametrize(("code", "message"), [(401, "인증"), (429, "한도"), (400, "400")])
def test_other_errors_stop_at_once(calls, code, message):
    calls.answers += [failed(code)]
    with pytest.raises(SystemExit, match=message):
        trend.ask(RUN, LAST, {})
    assert len(calls.sent) == 1


def test_run_writes_picks_without_raw_values(calls, monkeypatch, tmp_path, capsys):
    keywords, out = tmp_path / "k.json", tmp_path / "out.json"
    keywords.write_text(json.dumps({"운동": {"러닝": ["러닝"], "수영": ["수영"]}}), "utf-8")
    monkeypatch.setenv("NAVER_API_KEY_ID", "id-secret")
    monkeypatch.setenv("NAVER_API_KEY", "key-secret")
    monkeypatch.setattr(sys, "argv", ["x", "--keywords", str(keywords), "--out", str(out)])

    def answer(before, recent):
        last = trend.datetime.now(trend.UTC) + trend.KST - timedelta(days=1)
        rows = [
            {"period": str((last - timedelta(days=13 - n)).date()), "ratio": v}
            for n, v in enumerate([before] * 7 + [recent] * 7)
        ]
        return {"results": [{"data": rows}]}

    calls.answers += [answer(40, 76), answer(50, 50)]
    trend.main()
    saved = json.loads(out.read_text(encoding="utf-8"))
    assert saved["picks"] == [
        {"interest": "운동", "topic": "러닝", "words": ["러닝"], "growth": 1.9}
    ]
    assert "ratio" not in out.read_text(encoding="utf-8")
    assert "secret" not in capsys.readouterr().out


def test_missing_key_is_explained(monkeypatch):
    monkeypatch.delenv("NAVER_API_KEY_ID", raising=False)
    monkeypatch.setattr(sys, "argv", ["x"])
    with pytest.raises(SystemExit, match="NAVER_API_KEY_ID"):
        trend.main()
