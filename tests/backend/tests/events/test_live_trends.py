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
