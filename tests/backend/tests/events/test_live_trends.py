"""때마다 도는 주제와 한 시간마다 모으는 구글 검색어(simulation/live/trends.py)."""

import importlib
import json
import random
from datetime import UTC, date, datetime, timedelta

import pytest

from tests.events.test_live_simulator import CONFIG, SATURDAY, live

trends = importlib.import_module("trends")


def test_seasons_rise_and_fall():
    def weight(day, name="해돋이"):
        return {topic.name: w for topic, w in trends.seasons(trends.HERE, day)}.get(name, 0)

    assert weight(date(2027, 1, 1)) == 2 > weight(date(2026, 12, 30)) > 0
    assert weight(date(2027, 1, 3)) == weight(date(2026, 12, 20)) == 0
    assert weight(date(2027, 1, 20), "겨울 간식") and not weight(date(2027, 7, 1), "겨울 간식")


def test_google_terms_gather_for_two_days_and_cool_down(tmp_path, monkeypatch):
    now, words = datetime.now(UTC), iter(("캠핑", "보드게임"))

    def google():
        return [trends.google_trends.Mark("google_trending", next(words), SATURDAY, 9000)]

    monkeypatch.setattr(trends.google_trends, "google", google)
    monkeypatch.delenv("NAVER_API_KEY", raising=False)
    trends.refresh(tmp_path, now)
    first = {item.name: item.weight for item in trends.load(tmp_path, now)}
    trends.refresh(tmp_path, now + timedelta(minutes=30))  # 한 시간이 안 됐으면 묻지 않는다
    trends.refresh(tmp_path, now + timedelta(hours=24))
    later = {item.name: item.weight for item in trends.load(tmp_path, now + timedelta(hours=24))}
    (old,) = first
    assert len(later) == 2 and later[old] == pytest.approx(first[old] / 2, abs=0.02)
    end = trends.load(tmp_path, now + timedelta(hours=49))
    assert [item.name for item in end] == [name for name in later if name != old]


def test_a_stronger_trend_changes_more_searches():
    def share(weight):
        item = trends.Hot("핸드드립", "CAFE", ("핸드드립",), weight, "google")
        rng = random.Random(1)
        return (
            sum(bool(trends.pick(rng, trends.SEARCH, [item], [item])) for _ in range(4000)) / 4000
        )

    assert share(0.5) < share(2) < share(3.2)


def test_an_addon_on_this_computer_is_used_only_when_written(tmp_path, monkeypatch):
    (tmp_path / "addon.py").write_text(
        "def prepare(visits, personas, config, day):\n"
        "    for visit in visits:\n"
        "        visit['views'] = 5\n",
        encoding="utf-8",
    )
    monkeypatch.delitem(live.sys.modules, "addon", raising=False)
    config = CONFIG | {"days": {"2026-12-26": 5}}
    assert live.addon(config) is None
    plain = live.day_plan(config, SATURDAY)
    more = live.day_plan(config | {"addon": str(tmp_path / "addon.py")}, SATURDAY)
    assert {visit["views"] for visit in more} == {5} != {visit["views"] for visit in plain}
    live.sys.modules.pop("addon", None)


def test_every_season_has_something_to_write():
    book = live.words.Book(live.PHRASES)
    rows = json.loads((trends.HERE / "seasons.json").read_text(encoding="utf-8"))
    for row in rows:
        assert book.has(row["name"], True) and book.has(row["name"], False), row["name"]
    assert book.pick(random.Random(1), "post", "해돋이", True, hour=22) is None


def mark(term, *about, value=1000):
    return trends.google_trends.Mark("google_trending", term, SATURDAY, value, about)


def test_new_google_terms_are_searched_but_never_written(tmp_path, monkeypatch):
    match = "골든스테이트 대 휴스턴"
    marks = [mark("초과근무", "내년부터 달라지는 제도"), mark(match, "4쿼터 역전승"), mark("캠핑")]
    monkeypatch.setattr(trends.google_trends, "google", lambda: marks)
    monkeypatch.delenv("NAVER_API_KEY", raising=False)
    now = datetime.now(UTC)
    trends.refresh(tmp_path, now)
    found = {item.name: item for item in trends.load(tmp_path, now)}
    assert found["초과근무"].interest == "DAILY"
    assert found[match].words == (match, "골든스테이트", "휴스턴")
    assert "캠핑" not in {item.name for item in found.values() if item.source == "google-world"}
    saved = (tmp_path / "trends.json").read_text(encoding="utf-8")
    assert "역전승" not in saved and "달라지는" not in saved  # 뉴스 제목은 남기지 않는다

    visits = [
        {"id": f"v{n}", "interest": "DAILY", "queries": ["원래 검색"],
         "social": {"post": True, "casual": False, "topic": "원래 소재"}}
        for n in range(200)
    ]  # fmt: skip
    trends.mix(visits, [found["초과근무"]], 1, lambda *_: False)
    assert any(visit["queries"] == ["초과근무"] for visit in visits)
    assert all(visit["social"]["topic"] == "원래 소재" for visit in visits)


@pytest.mark.parametrize(
    ("term", "about"),
    [
        ("승리", ("승리, 새 앨범 발표", "승리, 콘서트 연다")),  # 사람 이름
        ("홍길동", ("새 영화 개봉", "영화 예고편 공개")),
        ("하늘", ("배우 하늘 새 드라마", "드라마 시청률 1위")),
        ("콘서트", ("콘서트장 화재로 대피",)),  # 사건
        ("여행", ("여행사 대표 고소",)),
        ("캐디", ("무슨 일인지 알 수 없는 제목",)),  # 관심사를 모름
    ],
)
def test_people_and_grave_news_are_dropped(term, about):
    assert trends.from_world([mark(term, *about)]) == []


def test_collected_terms_survive_a_new_install(tmp_path):
    now = datetime.now(UTC)
    code, data = tmp_path / "code", tmp_path / "data"
    code.mkdir()
    data.mkdir()
    item = trends.Hot("초과근무", "DAILY", ("초과근무",), 2.0, "google-world")
    trends.write(data / "trends.json", {"made": now.isoformat(), "topics": [item._asdict()]})
    assert trends.load(code, now) == []
    assert [got.name for got in trends.load(code, now, saved=data)] == ["초과근무"]


def test_out_of_season_searches_follow_the_calendar():
    def after(day):
        visit = {"id": "v1", "queries": ["크리스마스", "드로잉 연말", "눈"]}
        trends.in_season([visit], day, 1)
        return visit["queries"]

    assert after(date(2026, 12, 24)) == ["크리스마스", "드로잉 연말", "눈"]
    first, second, third = after(date(2027, 1, 5))
    assert first in trends.NOW and second.startswith("드로잉 ") and "연말" not in second
    assert third == "눈"
