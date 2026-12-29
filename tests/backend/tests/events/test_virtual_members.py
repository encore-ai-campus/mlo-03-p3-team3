"""가상 회원 명단 (transforms/virtual_members.py). 저장하는 시험은 pyspark가 있을 때만 돈다."""

import re
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine, event, text

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "data-pipelines/transforms"))
import virtual_members as job  # noqa: E402
from lake import Lake  # noqa: E402

DAY = date(2026, 12, 29)


@pytest.fixture
def users(tmp_path):
    engine = create_engine("sqlite://")

    @event.listens_for(engine, "connect")
    def attach(connection, _record):
        connection.execute(f"ATTACH DATABASE '{(tmp_path / 'tmi.db').as_posix()}' AS tmi")

    with engine.begin() as db:
        db.execute(text("CREATE TABLE tmi.users (id INTEGER, email TEXT, status TEXT)"))
        db.execute(
            text("INSERT INTO tmi.users VALUES (:id, :email, :status)"),
            [
                {"id": 3, "email": "b@sim.tmi.invalid", "status": "withdrawn"},
                {"id": 1, "email": "a@sim.tmi.invalid", "status": "active"},
                {"id": 2, "email": "real@example.com", "status": "active"},
                {"id": 4, "email": "a@sim.tmi.invalid.example.com", "status": "active"},
                {"id": 5, "email": "a@notsim.tmi.invalid", "status": "active"},
            ],
        )
    return engine


def test_only_virtual_members_are_found(users):
    assert job.find(users) == [1, 3]


def test_the_address_is_the_one_the_simulator_signs_up_with():
    source = (ROOT / "simulation/live/scenario.py").read_text(encoding="utf-8")
    assert re.search(r'^EMAIL_DOMAIN = "([^"]+)"', source, re.M)[1] == job.EMAIL_DOMAIN


def test_the_service_db_is_only_read_and_emails_stay_there():
    query = str(job.MEMBERS)
    assert query.startswith("SELECT id FROM")
    assert not re.search(r"\b(INSERT|UPDATE|DELETE|REPLACE|ALTER|DROP)\b", query)


def test_check_prints_a_count_without_saving(users, monkeypatch, capsys):
    monkeypatch.setenv("VIRTUAL_MEMBERS_DATABASE_URL", "unused")
    monkeypatch.setattr(job, "create_engine", lambda _url: users)
    monkeypatch.setattr(job, "session", lambda _name: pytest.fail("Spark를 켰다"))
    monkeypatch.setattr(sys, "argv", ["virtual_members.py", "--check"])
    job.main()
    assert capsys.readouterr().out == "가상 회원 2명\n"


def test_an_empty_answer_does_not_replace_the_list():
    with pytest.raises(SystemExit, match="바꾸지 않았습니다"):
        job.build(None, None, DAY, [])


def test_members_stay_on_the_list(tmp_path):
    pytest.importorskip("pyspark")
    spark = job.session("test")
    lake = Lake(spark, tmp_path.as_uri())
    assert job.build(spark, lake, DAY, [3, 1]) == 2
    # 이틀 뒤 DB에서 3번을 찾지 못해도 남고, 새로 가입한 5번이 더해진다.
    later = DAY + timedelta(days=2)
    assert job.build(spark, lake, later, [1, 5]) == 3
    assert job.build(spark, lake, later, [1, 5]) == 3  # 다시 돌려도 같다.
    saved = lake.read(job.TABLE, [later])
    assert [row.user_id for row in saved.orderBy("user_id").collect()] == [1, 3, 5]
    # 회원 일별 배치는 날짜를 가리지 않고 폴더 전체를 읽는다.
    whole = spark.read.parquet(lake.path(job.TABLE)).select("user_id").distinct()
    assert whole.count() == 3
