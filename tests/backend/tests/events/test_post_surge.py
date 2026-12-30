"""최근 5분 관심 급증 게시물 (#261, transforms/post_surge.py). Spark 없이 판단과 저장만 본다."""

import re
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine, event, text

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "data-pipelines/transforms"))
import post_surge as surge  # noqa: E402

END = datetime(2026, 12, 24, 12, 0)
SQL = (ROOT / "database/migrations/020_post_surge_5m.sql").read_text(encoding="utf-8")


def row(post_id: int, interested: int, end: datetime = END) -> dict:
    counts = {"exposures": 100, "viewers": 100, "interested": interested, "skipped": 0}
    return {"window_end": end, "post_id": post_id} | counts


def hour(post_id: int, interested: int) -> list[dict]:
    """직전 1시간 동안 5분마다 같은 수."""
    return [row(post_id, interested, END - n * surge.WINDOW) for n in range(1, 13)]


@pytest.fixture
def db(tmp_path):
    engine = create_engine("sqlite://")
    path = (tmp_path / "analytics.db").as_posix()

    @event.listens_for(engine, "connect")
    def attach(connection, _record):
        connection.execute(f"ATTACH DATABASE '{path}' AS tmi_admin")

    with engine.begin() as connection:
        columns = ", ".join(surge.COLUMNS)
        connection.execute(
            text(
                f"CREATE TABLE tmi_admin.post_surge_5m ({columns}, "
                "PRIMARY KEY (window_end, post_id))"
            )
        )
    yield engine
    engine.dispose()


def found(engine) -> dict:
    with engine.connect() as connection:
        rows = connection.execute(text("SELECT * FROM tmi_admin.post_surge_5m")).mappings()
        return {(surge.as_time(r["window_end"]), r["post_id"]): dict(r) for r in rows}


def test_columns_match_the_migration_and_install_sql():
    table = SQL[SQL.index("(\n") : SQL.index("PRIMARY KEY")]
    assert tuple(re.findall(r"^    `(\w+)`", table, re.M)) == surge.COLUMNS
    install = (ROOT / "database/schema/install.sql").read_text(encoding="utf-8")
    assert f"CREATE TABLE `post_surge_5m` {table}" in install


@pytest.mark.parametrize(
    ("interested", "usual", "expected"),
    [
        (9, 2, False),  # 관심 회원이 모자람
        (10, 2, True),
        (12, 3.3, False),  # 3배는 넘지만 우연일 수 있음
        (13, 3.3, True),
        (89, 30, False),
        (90, 30, True),
    ],
)
def test_surge_needs_enough_people_and_a_real_jump(interested, usual, expected):
    assert surge.surged(interested, usual) is expected


def test_only_a_sudden_jump_is_marked(db):
    surge.save(db, hour(1, 60) + hour(2, 5), END)
    assert surge.save(db, [row(1, 60), row(2, 60), row(3, 9)], END) == 1
    rows = found(db)
    assert [(p, rows[END, p]["usual"], rows[END, p]["is_surge"]) for p in (1, 2, 3)] == [
        (1, 60, 0),
        (2, 5, 1),
        (3, 2, 0),
    ]


def test_history_in_the_same_batch_counts(db):
    """멈췄다가 켜지면 지난 1시간과 지금이 한 번에 들어온다."""
    surge.save(db, [*hour(1, 60), row(1, 60)], END)
    assert not found(db)[END, 1]["is_surge"]


def test_recount_replaces_the_window_and_old_rows_expire(db):
    old = END - surge.KEEP - timedelta(minutes=1)
    surge.save(db, [row(1, 20), row(1, 20, old)], old)
    surge.save(db, [row(1, 25)], END)
    assert {key: r["interested"] for key, r in found(db).items()} == {(END, 1): 25}
    surge.save(db, [], END)
    assert len(found(db)) == 1


def test_kafka_login_is_escaped_and_uses_one_group(tmp_path):
    ca = tmp_path / "ca.pem"
    ca.write_text("-----BEGIN CERTIFICATE-----", "ascii")
    options = surge.kafka_options(
        {
            "KAFKA_BOOTSTRAP_SERVERS": "kafka:9093",
            "KAFKA_SECURITY_PROTOCOL": "SASL_SSL",
            "KAFKA_USERNAME": "reader",
            "KAFKA_PASSWORD": 'a"b\\c',
            "KAFKA_CA_FILE": str(ca),
        }
    )
    assert options["kafka.sasl.jaas.config"].endswith(r'password="a\"b\\c";')
    assert options["kafka.group.id"] == surge.GROUP
    # 워커에는 이 파일이 없다. 경로가 아니라 내용이 가야 한다.
    assert options["kafka.ssl.truststore.certificates"] == ca.read_text("ascii")
    plain = surge.kafka_options({"KAFKA_BOOTSTRAP_SERVERS": "kafka:9092"})
    assert not [name for name in plain if "sasl" in name or "ssl" in name]


def test_kafka_without_login_needs_no_certificate(tmp_path):
    """계정과 인증서를 없앤 Kafka. 빈 값이나 이제 없는 파일의 경로가 남아 있어도 접속한다."""
    env = {"KAFKA_BOOTSTRAP_SERVERS": "kafka:9093", "KAFKA_SECURITY_PROTOCOL": "PLAINTEXT"}
    empty = dict.fromkeys(("KAFKA_SASL_MECHANISM", "KAFKA_USERNAME", "KAFKA_PASSWORD"), "")
    for ca in ("", str(tmp_path / "gone.pem")):
        options = surge.kafka_options(env | empty | {"KAFKA_CA_FILE": ca})
        assert options["kafka.security.protocol"] == "PLAINTEXT"
        assert not [name for name in options if "sasl" in name or "ssl" in name]


def test_service_and_installer_find_what_they_need():
    """설치하는 작업과 서비스 파일이 있고, 설치 스크립트가 기다리는 말을 작업이 출력한다."""
    systemd = ROOT / "infra/systemd"
    install = (ROOT / "infra/jenkins/install_spark.sh").read_text(encoding="utf-8")
    places = re.findall(r"unit=(\S+) streams=\((.*?)\) batches=\((.*?)\)", install)
    assert len(places) == 1
    assert "spark_install.py" in install
    assert 'b"ready" in logs.splitlines()' in (systemd / "spark_install.py").read_text("utf-8")

    def needs(unit: str, name: str) -> str:
        """작업이 os.environ에서 꺼내는 폴더를 서비스가 정해 준다."""
        service = (systemd / unit).read_text(encoding="utf-8")
        if "run_batch.sh %i" in service:
            run = ROOT / "data-pipelines/transforms/run_batch.sh"
            service += run.read_text(encoding="utf-8").replace(
                "$here/$job", "data-pipelines/transforms/%i"
            )
        job = (ROOT / f"data-pipelines/transforms/{name}.py").read_text(encoding="utf-8")
        assert "data-pipelines/transforms/%i.py" in service
        assert "KAFKA_" not in re.sub(r"^#.*$", "", service, flags=re.M)  # spark.env에만 둔다.
        for wanted in set(re.findall(r"environ\['?\"?(\w+_DIR)", job)):
            assert f"{wanted}=" in service, (unit, name, wanted)
        return job

    for unit, streams, batches in places:
        assert streams.split()
        for name in streams.split():
            assert 'print("ready", flush=True)' in needs(unit, name)
        for name in batches.split():
            needs("tmi-spark-batch@.service", name)
            assert "OnCalendar=" in (systemd / f"tmi-spark-batch@{name}.timer").read_text("utf-8")
