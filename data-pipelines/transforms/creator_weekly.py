"""작성자 주간 성장 지표의 Spark 배치다(요청서 6). 지금은 제재 기록의 하루 사본만 뜬다.

- raw/db_moderation_actions: 조치 한 건이 한 행. 폴더의 날짜는 조치한 날(한국 시간)이다.
- 조치는 추가만 되고 고치지 않는다(되돌리기도 새 행). 그래서 지난 날도 같은 값으로 다시 뜰 수
  있고, 다 뜬 날은 바꾸지 않는다. 광고 거래(ad_mart의 db_ad_transactions)와 같은 방식이다.
- 사유 문장, 운영자, 멱등 키는 읽지 않는다. 실행 방법은 CREATOR_WEEKLY.md에 있다.
- week()는 한 주의 활동을 작성자에게 붙여 작성자별 수와 품질 기록을 준다(Phase 3). 아무 표에도
  쓰지 않는다. 주간 팩트(mart.fact_creator_week)로 쓰는 것은 Phase 4다.
"""

import os
from argparse import ArgumentParser
from datetime import date, timedelta

from ad_mart import session, typed
from daily import bounds, fake, recorded, show, yesterday
from lake import CLEAN, RAW_ROOT, Lake
from mart import acts, received, received_rows
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine

JOB = "creator_weekly"
DAYS = 7  # 한 주. 멈췄던 날도 이 안이면 다음 실행이 채운다.
ACTIONS = f"{RAW_ROOT}/db_moderation_actions"
COPY = (
    "id BIGINT, action_type STRING, target_type STRING, target_id BIGINT, created_at TIMESTAMP",
    "SELECT id, action_type, target_type, target_id, created_at FROM tmi_admin.moderation_actions "
    "WHERE created_at >= :start AND created_at < :end",
)


POSTS = f"{CLEAN}/posts"
FOLLOWS = f"{CLEAN}/follows"
USERS = f"{CLEAN}/users"  # 요청서 5가 만듦. 운영자를 거르려면 꼭 있어야 한다
COMMENT_DAYS = 180  # 제재 받은 댓글의 작성자를 찾는 기간. clean 보존 기간과 같다.
FEEDS = ("home_recommended", "home_latest", "home_following")  # 받은 노출로 세는 곳
SANCTIONS = ("warn", "hide", "suspend")
TARGETS = ("user", "post", "comment")
# 작성자에게 붙일 활동: 이름(acts()와 같음) → (clean의 표, 조건, 한 회원, 노출한 곳)
SEEN = {
    "exposures": ("post_exposures", "true", "user_id", "surface"),
    "views": ("post_views", "true", "user_id", "CAST(NULL AS STRING)"),
    "videos": ("video_watches", "true", "user_id", "surface"),
    "likes": ("reactions", "is_added AND reaction_type = 'like'", "user_id", "NULL"),
    "bookmarks": ("reactions", "is_added AND reaction_type = 'bookmark'", "user_id", "NULL"),
    "comments": ("comment_changes", "event_type = 'comment.created'", "author_id", "NULL"),
}
# 빼는 이유. 앞의 것부터 하나만 붙는다. DQ-CR03은 unknown_author의 비율이다.
REASONS = f"""CASE
 WHEN author_id IS NULL THEN 'unknown_author'
 WHEN user_id IS NULL THEN 'guest'
 WHEN act = 'exposures' AND NOT coalesce(surface IN {FEEDS}, false) THEN 'not_feed'
 WHEN post_status = 'ad' THEN 'ad_post'
 WHEN NOT is_member THEN 'operator'
 WHEN user_id = author_id THEN 'self'
END"""
UNMATCHED_LIMIT = 0.01  # DQ-CR03 경고 기준(설계 4.1)
COUNTS = (
    "post_count hidden_post_count received_exposure_count received_view_count viewer_count "
    "received_like_count received_bookmark_count received_comment_count received_follow_count "
    "sanction_count"
).split()


def week_days(monday: date) -> list[date]:
    return [monday + timedelta(days=n) for n in range(7)]


def saved_days(lake: Lake, table: str) -> list[date]:
    """다 쓴 날을 오래된 것부터."""
    found = lake.fs.globStatus(lake.hadoop.Path(lake.path(table) + "/dt=*/_SUCCESS")) or []
    return sorted(date.fromisoformat(item.getPath().getParent().getName()[3:]) for item in found)


def missing(lake: Lake, monday: date) -> list[str]:
    """이 주를 셀 수 없게 하는 빈 원천. 회원 사본이 없으면 운영자를 거를 수 없어 멈춘다."""
    days, sunday = week_days(monday), monday + timedelta(days=6)
    tables = {table for table, *_ in SEEN.values()} | {"post_changes", "relations", "searches"}
    gaps = [
        f"{CLEAN}/{table} {day}"
        for table in sorted(tables)
        for day in days
        if not lake.has(f"{CLEAN}/{table}", day)
    ]
    gaps += [f"{ACTIONS} {day}" for day in days if not lake.has(ACTIONS, day)]
    if not any(day >= sunday for day in saved_days(lake, POSTS)):
        gaps.append(f"{POSTS} {sunday} 이후")
    if not lake.has(FOLLOWS, sunday):
        gaps.append(f"{FOLLOWS} {sunday}")
    if not lake.has(USERS, sunday):
        gaps.append(f"{USERS} {sunday}")
    return gaps


def authors(lake: Lake, sunday: date):
    """글마다 작성자와 상태(가장 최근 사본), 작성자의 회원 값(members()).

    작성자는 바뀌지 않고 지운 글도 사본에 남으므로 최근 사본 하나면 지난 주도 같게 붙는다.
    """
    posts = lake.read(POSTS, saved_days(lake, POSTS)[-1:]).select(
        "post_id", "author_id", "post_status"
    )
    return with_members(posts, lake, sunday, "author_id")


def members(lake: Lake, sunday: date):
    """회원 사본의 주말 값: author_id, is_member, is_virtual, is_suspended."""
    found = lake.read(USERS, [sunday])
    return found.selectExpr(
        "user_id AS author_id", "true AS is_member", "is_virtual", suspended(found, sunday)
    )


def suspended(found, sunday: date) -> str:
    """일요일 24:00(한국 시간)에 정지 중이었는지. 앱의 판정(정지 상태이고 만료가 없거나 뒤)과 같다.

    정지가 끝나도 status는 'suspended'로 남으므로 만료 시각(suspended_until)이 있어야 판정한다.
    사본에 그 열이 없으면 정지 상태인 회원은 판정할 수 없어 NULL이다.
    """
    end = bounds(sunday)[1].replace(tzinfo=None)
    if "suspended_until" in found.columns:
        valid = f"suspended_until IS NULL OR suspended_until > TIMESTAMP '{end}'"
    else:
        valid = "NULL"
    return f"CASE WHEN status = 'suspended' THEN {valid} ELSE false END AS is_suspended"


def with_members(frame, lake: Lake, sunday: date, on: str):
    """on 열의 회원 값을 붙인다.

    회원 사본에 없는 번호(운영자)는 is_member가 false, 사본이 없으면 NULL이다.
    """
    from pyspark.sql import functions as F

    people = members(lake, sunday).withColumnRenamed("author_id", on)
    joined = frame.join(people, on, "left")
    return joined.withColumn("is_member", F.coalesce("is_member", F.lit(False)))


def linked(lake: Lake, days: list[date], posts):
    """글에 한 활동 하나에 한 행: act, user_id, post_id, author_id, reason.

    셀 것은 reason이 NULL이다.
    """
    from pyspark.sql import functions as F

    parts = []
    for name, (table, condition, user, surface) in SEEN.items():
        found = lake.read(f"{CLEAN}/{table}", days).where(condition)
        session = "session_id" if "session_id" in found.columns else "CAST(NULL AS STRING)"
        parts.append(
            found.where(f"NOT {fake(session, user)}").selectExpr(
                f"'{name}' AS act", f"{user} AS user_id", "post_id", f"{surface} AS surface"
            )
        )
    rows = parts[0]
    for part in parts[1:]:
        rows = rows.unionByName(part)
    return rows.join(posts, "post_id", "left").withColumn("reason", F.expr(REASONS))


def followers(lake: Lake, sunday: date):
    """그 주 일요일 24:00(한국 시간)에 있던 팔로우 수. 그날 사본이 없으면 None."""
    if not lake.has(FOLLOWS, sunday):
        return None
    end = bounds(sunday)[1].replace(tzinfo=None)
    follows = lake.read(FOLLOWS, [sunday])
    # 2026-12-30에 followee_id를 target_user_id로 바꿨다. 그 전에 뜬 사본은 옛 이름이다.
    author = "target_user_id" if "target_user_id" in follows.columns else "followee_id"
    return (
        follows.where(f"created_at < TIMESTAMP '{end}'")
        .groupBy(author)
        .count()
        .withColumnRenamed(author, "author_id")
    )


def sanctions(lake: Lake, days: list[date], posts):
    """그 주의 경고·숨김·정지 하나에 한 행: author_id(못 찾으면 NULL), target_type."""
    from pyspark.sql import functions as F

    last = days[-1]
    history = [last - timedelta(days=n) for n in range(COMMENT_DAYS - 1, -1, -1)]
    comments = (
        lake.read(
            f"{CLEAN}/comment_changes",
            [d for d in history if lake.has(f"{CLEAN}/comment_changes", d)],
        )
        .groupBy("comment_id")
        .agg(F.first("author_id").alias("comment_author"))
    )
    found = lake.read(ACTIONS, days).where(
        F.col("action_type").isin(*SANCTIONS) & F.col("target_type").isin(*TARGETS)
    )
    return (
        found.join(
            posts.selectExpr("post_id AS target_id", "author_id AS post_author"),
            "target_id",
            "left",
        )
        .join(comments.withColumnRenamed("comment_id", "target_id"), "target_id", "left")
        .selectExpr(
            "id",
            "target_type",
            "CASE target_type WHEN 'user' THEN target_id WHEN 'post' THEN post_author "
            "ELSE comment_author END AS author_id",
        )
    )


def week(spark, lake: Lake, monday: date):
    """한 주(월~일)의 작성자별 수와 품질 기록. 원천이 비었으면 ValueError.

    가상 회원은 거르지 않고, 운영자와 광고 글, 자기 글에 한 활동은 뺀다. 같은 원천이면 몇 번을
    다시 돌려도 같은 값이다.
    """
    from pyspark.sql import functions as F

    if monday.weekday() != 0:
        # 다른 요일부터 7일을 읽으면 두 달력 주가 섞여 (dt, author_id)가 겹친다.
        raise ValueError(f"주는 월요일부터 셉니다: {monday}")
    if gaps := missing(lake, monday):
        raise ValueError("원천이 비었습니다: " + ", ".join(gaps))
    days, sunday = week_days(monday), monday + timedelta(days=6)
    posts = authors(lake, sunday).cache()

    seen = linked(lake, days, posts).cache()
    kept = seen.where("reason IS NULL")
    exposure = (
        kept.where("act IN ('exposures', 'views')")
        .groupBy("author_id")
        .agg(
            F.count(F.when(F.col("act") == "exposures", 1)).alias("received_exposure_count"),
            F.count(F.when(F.col("act") == "views", 1)).alias("received_view_count"),
            F.countDistinct("user_id").alias("viewer_count"),
        )
    )

    # 받은 좋아요·북마크·댓글·새 팔로워는 요청서 5와 같은 함수로 센다(설계 8장).
    gave = received_rows(lake, days, posts).join(
        posts.select("post_id", "post_status"), "post_id", "left"
    )
    gave = (
        with_members(gave, lake, sunday, "user_id")
        .withColumn(
            "reason",
            F.expr(
                "CASE WHEN post_status = 'ad' THEN 'ad_post' WHEN NOT is_member THEN 'operator' "
                "WHEN is_self THEN 'self' END"
            ),
        )
        .cache()
    )
    counted = gave.where("reason IS NULL OR reason = 'self'")  # 자기 반응은 received()가 뺀다
    got = (
        received(lake, days, posts, "week", rows=counted)
        .withColumnRenamed("user_id", "author_id")
        .drop("dt")
    )

    changes = lake.read(f"{CLEAN}/post_changes", days)
    wrote = (
        changes.where("event_type = 'post.created'")
        .groupBy("author_id")
        .agg(F.count("*").alias("post_count"))
    )
    hidden = (
        changes.where("event_type = 'post.hidden'")
        .select("post_id")
        .distinct()
        .join(posts.select("post_id", "author_id"), "post_id")
        .groupBy("author_id")
        .agg(F.count("*").alias("hidden_post_count"))
    )
    sanctioned = sanctions(lake, days, posts).cache()
    punished = (
        sanctioned.where("author_id IS NOT NULL")
        .groupBy("author_id")
        .agg(F.count("*").alias("sanction_count"))
    )

    now, before = followers(lake, sunday), followers(lake, sunday - timedelta(days=7))
    base = now.withColumnRenamed("count", "follower_count")
    if before is not None:
        base = base.join(
            before.withColumnRenamed("count", "last_follower_count"), "author_id", "full"
        )
    else:
        base = base.withColumn("last_follower_count", F.lit(None).cast("bigint"))

    frame = wrote
    for part in (hidden, exposure, got, punished, base):
        frame = frame.join(part, "author_id", "full")
    frame = with_members(frame, lake, sunday, "author_id").fillna(0, subset=COUNTS)
    frame = frame.where("is_member")  # 운영자와 DB에 없는 번호는 뺀다
    previous = "coalesce(last_follower_count, 0)" if before is not None else "CAST(NULL AS BIGINT)"
    frame = (
        frame.withColumn("follower_count", F.coalesce("follower_count", F.lit(0)))
        .withColumn(
            "lost_follower_count",
            F.expr(f"{previous} + received_follow_count - follower_count"),
        )
        .withColumn("dt", F.lit(monday))
        .select(
            "dt",
            "author_id",
            *COUNTS,
            "follower_count",
            "lost_follower_count",
            "is_suspended",
            "is_virtual",
        )
    )
    # 이번 주에 아무 일도 없던 작성자는 뺀다(CRG-D1). 팔로워만 있는 회원도 빠진다.
    frame = frame.where(
        " OR ".join(f"{name} > 0" for name in COUNTS) + " OR lost_follower_count != 0"
    )
    quality = measure(spark, lake, days, seen, gave, sanctioned)
    for cached in (posts, seen, gave, sanctioned):
        cached.unpersist()
    return frame, quality


def measure(spark, lake: Lake, days, seen, gave, sanctioned) -> dict:
    """빼기 전후의 수와 검사 결과. DQ-CR02는 붙이기 전 합이 acts()와 같은지다."""
    from pyspark.sql import functions as F

    reasons = {
        (row.act, row.reason or "kept"): row["count"]
        for row in seen.groupBy("act", "reason").count().collect()
    }
    acts_total = {
        row.act: row["count"]
        for row in acts(lake, days).where(F.col("act").isin(*SEEN)).groupBy("act").count().collect()
    }
    kinds = {}
    for act in SEEN:
        found = {reason: n for (name, reason), n in reasons.items() if name == act}
        kinds[act] = {"total": sum(found.values()), **dict(sorted(found.items()))}
    given = {
        (row.kind, row.reason or "kept"): row["count"]
        for row in gave.groupBy("kind", "reason").count().collect()
    }
    total = sum(kind["total"] for kind in kinds.values())
    unmatched = sum(kind.get("unknown_author", 0) for kind in kinds.values())
    ratio = unmatched / total if total else 0.0
    matched = sanctioned.agg(
        F.count("author_id").alias("matched"), F.count("*").alias("total")
    ).first()
    return {
        "acts": kinds,
        "received": {
            kind: {reason: n for (name, reason), n in sorted(given.items()) if name == kind}
            for kind in ("like", "bookmark", "comment", "follow")
        },
        "sanctions": {"matched": matched.matched, "unmatched": matched.total - matched.matched},
        "DQ-CR02": all(kinds[act]["total"] == acts_total.get(act, 0) for act in SEEN),
        "DQ-CR03": {
            "unmatched": unmatched,
            "total": total,
            "ratio": round(ratio, 6),
            "passed": ratio <= UNMATCHED_LIMIT,
        },
    }


def copy_actions(spark, lake: Lake, engine: Engine, days: list[date]) -> dict[date, int]:
    """아직 없는 날의 조치를 뜬다. 날마다 (사본의 행 수)를 준다."""
    schema, query = COPY
    made = {}
    for day in days:
        if not lake.has(ACTIONS, day):
            start, end = (at.replace(tzinfo=None) for at in bounds(day))
            with engine.connect() as db:
                rows = typed(db, schema, query, {"start": start, "end": end})
            lake.write(spark.createDataFrame(rows, schema), ACTIONS, day)
        made[day] = lake.read(ACTIONS, [day]).count()
    return made


def run_day(spark, lake: Lake, engine: Engine, day: date) -> dict[str, int]:
    days = [day - timedelta(days=n) for n in range(DAYS - 1, -1, -1)]
    made = copy_actions(spark, lake, engine, days)
    if old := lake.prune(ACTIONS, day):
        print(f"{ACTIONS}: 보존 기간이 지난 {len(old)}일을 지웠습니다.")
    return {ACTIONS: made[day]}


def main() -> None:
    parser = ArgumentParser(description=__doc__.splitlines()[0])
    last = yesterday()
    parser.add_argument(
        "--date", type=date.fromisoformat, default=last, help="마지막으로 뜰 날. 없으면 어제"
    )
    day = parser.parse_args().date
    if day > last:
        raise SystemExit("아직 끝나지 않은 날은 뜨지 않습니다.")
    engine = create_engine(os.environ["ANALYTICS_DATABASE_URL"])
    with recorded(engine, JOB, day, backfill=day != last) as run:
        spark = session(f"tmi-creator-weekly {day}")
        made = run_day(spark, Lake(spark, os.environ["LAKE_DIR"]), engine, day)
        run["rows"] = sum(made.values())
        show(day, made)
        spark.stop()


if __name__ == "__main__":
    main()
