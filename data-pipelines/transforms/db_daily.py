"""글, 태그, 첨부, 좋아요, 북마크, 팔로우의 하루 사본을 MariaDB에서 뜨는 Spark 배치다(요청서 1).

- raw/db_*: DB에서 읽은 그대로. 제목과 본문은 저장하지 않고 글자 수만 센다.
- clean/*: 데이터 사전의 이름으로 바꾼 것. 광고 글과 글에 붙지 않은 첨부도 있다.
- 폴더의 날짜는 마감한 날(어제)이고, 실제로 읽은 시각은 captured_at이다.
- 지난 값은 되살릴 수 없다. 그래서 날짜를 받지 않고, 다 뜬 사본은 바꾸지 않는다.
"""

import os
from argparse import ArgumentParser
from datetime import date

from ad_mart import session, typed, utc
from daily import recorded, show, utcnow, yesterday
from lake import CLEAN, RAW_ROOT, Lake
from lake_daily import save_checks
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine

JOB = "db_daily"

# 이름 → (열과 타입, 조회). MariaDB의 LENGTH는 바이트라 CHAR_LENGTH로 센다.
COPIES = {
    "db_posts": (
        "id BIGINT, author_id BIGINT, status STRING, version INT, like_count INT, "
        "comment_count INT, title_length INT, content_length INT, created_at TIMESTAMP, "
        "updated_at TIMESTAMP, deleted_at TIMESTAMP",
        "SELECT id, author_id, status, version, like_count, comment_count, "
        "CHAR_LENGTH(title) AS title_length, CHAR_LENGTH(content) AS content_length, "
        "created_at, updated_at, deleted_at FROM tmi.posts",
    ),
    "db_post_hashtags": (
        "post_id BIGINT, hashtag_id BIGINT, name STRING, position INT",
        "SELECT p.post_id, p.hashtag_id, h.name, p.position "
        "FROM tmi.post_hashtags p JOIN tmi.hashtags h ON h.id = p.hashtag_id",
    ),
    "db_media_assets": (
        "id BIGINT, post_id BIGINT, kind STRING, storage_key STRING, duration_ms INT, "
        "status STRING, sort_order INT",
        "SELECT id, post_id, kind, storage_key, duration_ms, status, sort_order "
        "FROM tmi.media_assets",
    ),
    "db_post_likes": (
        "user_id BIGINT, post_id BIGINT, created_at TIMESTAMP",
        "SELECT user_id, post_id, created_at FROM tmi.post_likes",
    ),
    "db_bookmarks": (
        "user_id BIGINT, post_id BIGINT, created_at TIMESTAMP",
        "SELECT user_id, post_id, created_at FROM tmi.bookmarks",
    ),
    "db_follows": (
        "follower_id BIGINT, followee_id BIGINT, created_at TIMESTAMP",
        "SELECT follower_id, followee_id, created_at FROM tmi.follows",
    ),
}
# 사본마다 겹치지 않아야 할 열. 표 목록(contracts/lake/tables.json)의 key와 같다.
KEYS = {
    "db_posts": "id",
    "db_post_hashtags": "post_id, hashtag_id",
    "db_media_assets": "id",
    "db_post_likes": "user_id, post_id",
    "db_bookmarks": "user_id, post_id",
    "db_follows": "follower_id, followee_id",
}
POSTS = f"{CLEAN}/posts"
HASHTAGS = f"{CLEAN}/post_hashtags"
MEDIA = f"{CLEAN}/post_media"
LIKES = f"{CLEAN}/post_likes"
BOOKMARKS = f"{CLEAN}/bookmarks"
FOLLOWS = f"{CLEAN}/follows"
# clean의 표 → (사본, 열)
TABLES = {
    POSTS: (
        "db_posts",
        "id AS post_id, author_id, status AS post_status, version AS content_version, "
        "like_count, comment_count, title_length, content_length, "
        "created_at AS post_created_at, updated_at AS post_updated_at, "
        "deleted_at AS post_deleted_at, captured_at",
    ),
    HASHTAGS: (
        "db_post_hashtags",
        "post_id, hashtag_id, name AS tag_name, position AS tag_position, captured_at",
    ),
    MEDIA: (
        "db_media_assets",
        "id AS media_id, post_id, kind AS media_kind, status AS media_status, sort_order, "
        "duration_ms, storage_key, captured_at",
    ),
    LIKES: ("db_post_likes", "user_id, post_id, created_at, captured_at"),
    BOOKMARKS: ("db_bookmarks", "user_id, post_id, created_at, captured_at"),
    FOLLOWS: (
        "db_follows",
        "follower_id AS user_id, followee_id AS target_user_id, created_at, captured_at",
    ),
}


def copy(spark, lake: Lake, engine: Engine, day: date) -> None:
    """여섯 표를 한 트랜잭션에서 읽는다. 그래야 글과 그 글의 태그, 좋아요가 같은 시점이다."""
    from pyspark.sql import functions as F

    if all(lake.has(f"{RAW_ROOT}/{name}", day) for name in COPIES):
        return
    captured = F.lit(utc(utcnow()))
    with engine.connect() as db:
        for name, (schema, query) in COPIES.items():
            rows = typed(db, schema, query)
            if name == "db_posts" and not rows:
                # 다 뜬 사본은 바꾸지 않으므로 빈 사본을 남기면 그날을 되돌릴 수 없다.
                raise SystemExit("글이 하나도 없습니다. 사본을 만들지 않았습니다.")
            frame = spark.createDataFrame(rows, schema).withColumn("captured_at", captured)
            lake.write(frame, f"{RAW_ROOT}/{name}", day)


def run_day(spark, lake: Lake, engine: Engine, day: date) -> dict[str, int]:
    copy(spark, lake, engine, day)
    copied = {name: lake.read(f"{RAW_ROOT}/{name}", [day]) for name in COPIES}
    sizes = {
        name: frame.selectExpr("count(*) AS n", f"count(DISTINCT {KEYS[name]}) AS keys").first()
        for name, frame in copied.items()
    }
    if save_checks(engine, day, {"DQ-U10": sum(size.n - size["keys"] for size in sizes.values())}):
        raise SystemExit("사본에 겹친 번호가 있어 clean의 표를 만들지 않았습니다.")
    made = {}
    for table, (source, columns) in TABLES.items():
        frame = copied[source].selectExpr(*columns.split(", "))
        # 열 이름이 바뀌기 전에 만든 날은 사본에서 다시 만든다. 섞이면 Hive에 등록할 수 없다.
        if not lake.has(table, day) or lake.read(table, [day]).drop("dt").columns != frame.columns:
            lake.write(frame, table, day)
        made[table] = lake.read(table, [day]).count()
    lost = sum(abs(sizes[source].n - made[table]) for table, (source, _) in TABLES.items())
    if save_checks(engine, day, {"DQ-C10": lost}):
        raise SystemExit("사본과 clean의 행 수가 다릅니다. 이 날의 표를 쓰지 마세요.")
    for table in [*(f"{RAW_ROOT}/{name}" for name in COPIES), *TABLES]:
        if old := lake.prune(table, day):
            print(f"{table}: 보존 기간이 지난 {len(old)}일을 지웠습니다.")
    return made


def main() -> None:
    parser = ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--date",
        type=date.fromisoformat,
        default=yesterday(),
        help="없으면 어제. 지난 날은 이미 뜬 사본으로 clean만 다시 만든다",
    )
    day = parser.parse_args().date
    engine = create_engine(os.environ["ANALYTICS_DATABASE_URL"])
    with recorded(engine, JOB, day) as run:
        spark = session(f"tmi-db-daily {day}")
        lake = Lake(spark, os.environ["LAKE_DIR"])
        copied = all(lake.has(f"{RAW_ROOT}/{name}", day) for name in COPIES)
        if day != yesterday() and not copied:
            raise SystemExit(
                f"{day}의 사본이 없습니다. 지금 DB를 지난 날의 사본으로 남기지 않습니다."
            )
        made = run_day(spark, lake, engine, day)
        run["rows"] = sum(made.values())
        show(day, made)
        spark.stop()


if __name__ == "__main__":
    main()
