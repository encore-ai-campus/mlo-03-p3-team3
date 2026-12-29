"""가입해서 쓰는 가상 회원의 번호를 모으는 Spark 배치다. 서비스 DB는 읽기만 한다.

실행기(simulation/live)는 회원 번호를 남기지 않는다. 가상 회원은 이메일이 정해진 주소로 끝나므로
DB에서 그 회원의 번호만 고른다. 이메일은 조건에만 쓰고 가져오거나 저장하지 않는다.
"""

import os
from argparse import ArgumentParser
from datetime import date, timedelta

from ad_mart import session
from daily import recorded, utcnow, yesterday
from lake import CLEAN, KEEP_DAYS, Lake
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

JOB = "virtual_members"
TABLE = f"{CLEAN}/virtual_members"
EMAIL_DOMAIN = "sim.tmi.invalid"  # simulation/live/scenario.py와 같아야 한다.
MEMBERS = text("SELECT id FROM tmi.users WHERE email LIKE :ending ORDER BY id")


def find(engine: Engine) -> list[int]:
    """지금까지 가입한 가상 회원. 탈퇴했거나 더 움직이지 않는 회원도 들어 있다."""
    with engine.connect() as db:
        return list(db.scalars(MEMBERS, {"ending": f"%@{EMAIL_DOMAIN}"}))


def build(spark, lake: Lake, day: date, found: list[int]) -> int:
    """찾은 번호를 앞선 명단에 더해 그날 명단으로 저장한다. 한 번 들어온 번호는 빠지지 않는다."""
    if not found:
        raise SystemExit("가상 회원을 찾지 못해 명단을 바꾸지 않았습니다.")
    members = spark.createDataFrame([(number,) for number in found], "user_id BIGINT")
    before = (day - timedelta(days=back) for back in range(1, KEEP_DAYS[CLEAN]))
    last = next((past for past in before if lake.has(TABLE, past)), None)
    if last:
        members = members.union(lake.read(TABLE, [last]).select("user_id"))
    lake.write(members.distinct().orderBy("user_id"), TABLE, day)
    return lake.read(TABLE, [day]).count()


def main() -> None:
    parser = ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--check", action="store_true", help="저장하지 않고 몇 명인지만 본다. Spark도 켜지 않는다"
    )
    args = parser.parse_args()
    found = find(create_engine(os.environ["VIRTUAL_MEMBERS_DATABASE_URL"]))
    if args.check:
        print(f"가상 회원 {len(found):,}명")
        return
    # DB에는 지금 상태만 있어 지난 날짜로는 만들지 않는다.
    day = yesterday()
    with recorded(create_engine(os.environ["ANALYTICS_DATABASE_URL"]), JOB, day) as run:
        spark = session(f"tmi-virtual-members {day}")
        started, lake = utcnow(), Lake(spark, os.environ["LAKE_DIR"])
        run["rows"] = build(spark, lake, day, found)
        lake.prune(TABLE, day)
        print(f"{day} 가상 회원 {run['rows']:,}명, {(utcnow() - started).seconds}초")
        spark.stop()


if __name__ == "__main__":
    main()
