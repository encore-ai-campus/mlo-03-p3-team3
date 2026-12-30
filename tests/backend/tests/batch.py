"""배치 시험 도우미. 픽스처(split_db, spark, store)는 conftest.py에 있다."""

import re
from pathlib import Path

from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[3]
INSTALL = (ROOT / "database/schema/install.sql").read_text(encoding="utf-8")


def columns(table: str) -> list[str]:
    """설치 SQL에 있는 표의 열."""
    body = INSTALL[INSTALL.index(f"CREATE TABLE `{table}`") :]
    return re.findall(r"^    `(\w+)`", body[: body.index("PRIMARY KEY")], re.M)


def make(connection, name: str, listed: str = "", key: str = "") -> None:
    """tmi_admin.dq_checks 같은 표를 만든다.

    열을 적지 않으면 설치 SQL의 열을 쓴다. 그래서 코드가 없는 열을 읽거나 쓰면 시험이 실패한다.
    """
    names = columns(name.split(".")[1]) if not listed else [listed]
    if not key:
        names = ["id INTEGER PRIMARY KEY" if column == "id" else column for column in names]
    ending = f", PRIMARY KEY ({key})" if key else ""
    connection.execute(text(f"CREATE TABLE {name} ({', '.join(names)}{ending})"))


def rows(engine, table: str) -> list[dict]:
    with engine.connect() as connection:
        found = connection.execute(text(f"SELECT * FROM tmi_admin.{table}")).mappings()
        return [dict(row) for row in found]
