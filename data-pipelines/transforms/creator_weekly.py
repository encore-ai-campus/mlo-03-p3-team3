"""제재 기록의 일별 사본과 작성자 주간 성장 지표를 만드는 Spark 배치다(요청서 6).

- raw/db_moderation_actions: 조치 한 건이 한 행. 폴더의 날짜는 조치한 날(한국 시간)이다.
- 조치는 추가만 되고 고치지 않는다(되돌리기도 새 행). 그래서 지난 날도 같은 값으로 다시 뜰 수
  있고, 다 뜬 날은 바꾸지 않는다. 광고 거래(ad_mart의 db_ad_transactions)와 같은 방식이다.
- 사유 문장, 운영자, 멱등 키는 읽지 않는다. 실행 방법은 CREATOR_WEEKLY.md에 있다.
- 월요일에는 mart.fact_creator_week에 전전 주를 확정하고 직전 주를 잠정으로 쓴다.
- 검증한 주는 creator_weekly_serving이 tmi_admin.creator_weekly에 주 단위로 바꿔 넣는다.
- --preview-week-end는 손으로만 쓰는 옵션이다. 그 날까지 7일을 그 날이 든 주의 잠정 게시본 하나로 쓴다.
"""

import os
from argparse import ArgumentParser
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal, localcontext

import creator_weekly_serving as serving
from ad_mart import session, typed
from creator_publication import (
    FACT,
    METRIC_VERSION,
    contents,
    digest,
    partition_version,
    prior_weeks,
    publication,
    publish,
    published_weeks,
    read_published,
)
from daily import bounds, fake, recorded, show, yesterday
from lake import CLEAN, KEEP_DAYS, MART, RAW, RAW_ROOT, Lake
from lake_daily import CHECKS, LATE_DAYS, save_checks, status_of
from mart import acts, received, received_rows
from silver import CRITICAL as DAILY_CRITICAL
from sqlalchemy import bindparam, create_engine, text
from sqlalchemy.engine import Engine

JOB = "creator_weekly"
PREVIEW_JOB = "creator_weekly_preview"  # 정기 실행 이력과 섞지 않는다
DAYS = 7  # 한 주. 멈췄던 날도 이 안이면 다음 실행이 채운다.
ACTIONS = f"{RAW_ROOT}/db_moderation_actions"
CLEAN_EVENTS = f"{CLEAN}/events"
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
    "bookmarks": (
        "reactions",
        "is_added AND reaction_type = 'bookmark'",
        "user_id",
        "NULL",
    ),
    "comments": (
        "comment_changes",
        "event_type = 'comment.created'",
        "author_id",
        "NULL",
    ),
}
# 빼는 이유. 앞의 것부터 하나만 붙는다. DQ-CR03은 unknown_author의 비율이다.
REASONS = f"""CASE
 WHEN author_id IS NULL THEN 'unknown_author'
 WHEN user_id IS NULL THEN 'guest'
 WHEN act = 'exposures' AND NOT coalesce(surface IN {FEEDS}, false) THEN 'not_feed'
 WHEN post_status = 'ad' THEN 'ad_post'
 WHEN NOT is_member THEN 'operator'
 WHEN NOT actor_is_member THEN 'non_member_actor'
 WHEN user_id = author_id THEN 'self'
END"""
UNMATCHED_LIMIT = 0.01  # DQ-CR03 경고 기준(설계 4.1)
COUNTS = (
    "post_count hidden_post_count received_exposure_count received_view_count viewer_count "
    "received_like_count received_bookmark_count received_comment_count received_follow_count "
    "sanction_count"
).split()
DAILY_CHECK_RESULTS = text(
    "SELECT runs.id, runs.partition_dt, runs.check_id, runs.status, runs.run_at "
    "FROM tmi_admin.dq_check_runs AS runs "
    "JOIN (SELECT MAX(id) AS id FROM tmi_admin.dq_check_runs "
    "WHERE partition_dt IN :days AND check_id IN :checks "
    "GROUP BY partition_dt, check_id) AS latest ON latest.id = runs.id "
).bindparams(bindparam("days", expanding=True), bindparam("checks", expanding=True))
RECEIVE_RUN = text(
    "SELECT id, status, started_at, ended_at FROM tmi_admin.pipeline_runs "
    "WHERE job = 'lake_daily' AND partition_dt = :day ORDER BY id DESC LIMIT 1"
)
FOLLOWER_SAMPLE = 20
SOURCE_TABLES = {table for table, *_ in SEEN.values()} | {
    "post_changes",
    "relations",
    "searches",
}


def week_days(monday: date) -> list[date]:
    return [monday + timedelta(days=n) for n in range(7)]


def preview_days(end: date) -> list[date]:
    """--preview-week-end의 7일. 게시 키는 마지막 날이 든 달력 주의 월요일(preview_key)이다."""
    return [end - timedelta(days=n) for n in range(6, -1, -1)]


def preview_key(end: date) -> date:
    return end - timedelta(days=end.weekday())


def window(monday: date, preview_end: date | None) -> list[date]:
    """읽을 7일. 정기 실행은 월~일, 미리 보기는 마감일까지 7일이다."""
    if preview_end is None:
        return week_days(monday)
    if monday != preview_key(preview_end):
        raise ValueError(f"미리 보기 마감일 {preview_end}은 {monday} 주에 없습니다.")
    return preview_days(preview_end)


def saved_days(lake: Lake, table: str) -> list[date]:
    """다 쓴 날을 오래된 것부터."""
    found = lake.fs.globStatus(lake.hadoop.Path(lake.path(table) + "/dt=*/_SUCCESS")) or []
    return sorted(date.fromisoformat(item.getPath().getParent().getName()[3:]) for item in found)


def missing(lake: Lake, monday: date, preview_end: date | None = None) -> list[str]:
    """이 주를 셀 수 없게 하는 빈 원천. 회원 사본이 없으면 운영자를 거를 수 없어 멈춘다.

    미리 보기는 일요일 대신 마감일의 글·팔로우·회원 사본을 요구한다. 필수 7일은 같다.
    """
    days = window(monday, preview_end)
    sunday = days[-1]
    gaps = [
        f"{CLEAN}/{table} {day}"
        for table in sorted(SOURCE_TABLES)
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
        "user_id AS author_id",
        "true AS is_member",
        "is_virtual",
        suspended(found, sunday),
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


def with_actor_membership(frame, lake: Lake, sunday: date, actor: str):
    actor_members = members(lake, sunday).selectExpr(
        f"author_id AS {actor}", "true AS member_actor"
    )
    return (
        frame.join(actor_members, actor, "left")
        .selectExpr("*", "coalesce(member_actor, false) AS actor_is_member")
        .drop("member_actor")
    )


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
                f"'{name}' AS act",
                f"{user} AS user_id",
                "post_id",
                f"{surface} AS surface",
            )
        )
    rows = parts[0]
    for part in parts[1:]:
        rows = rows.unionByName(part)
    return (
        with_actor_membership(rows, lake, days[-1], "user_id")
        .join(posts, "post_id", "left")
        .withColumn("reason", F.expr(REASONS))
    )


def follows(lake: Lake, day: date):
    """팔로우 사본의 받은 회원을 author_id로 읽는다.

    #429에서 followee_id를 target_user_id로 바꿨다. 그 전에 뜬 사본은 옛 이름이다.
    """
    found = lake.read(FOLLOWS, [day])
    author = "target_user_id" if "target_user_id" in found.columns else "followee_id"
    return found.selectExpr(f"{author} AS author_id", "created_at")


def followers(lake: Lake, sunday: date):
    """그 주 일요일 24:00(한국 시간)에 있던 팔로우 수. 그날 사본이 없으면 None."""
    if not lake.has(FOLLOWS, sunday):
        return None
    end = bounds(sunday)[1].replace(tzinfo=None)
    return (
        follows(lake, sunday).where(f"created_at < TIMESTAMP '{end}'").groupBy("author_id").count()
    )


def comment_history(last: date) -> list[date]:
    return [last - timedelta(days=n) for n in range(COMMENT_DAYS - 1, -1, -1)]


def sanctions(lake: Lake, days: list[date], posts):
    """광고 글과 광고 글의 댓글을 제외한 경고·숨김·정지 제재를 작성자에게 붙인다."""
    from pyspark.sql import functions as F

    comments = (
        lake.read(
            f"{CLEAN}/comment_changes",
            comment_history(days[-1]),
        )
        .groupBy("comment_id")
        .agg(
            F.first("author_id").alias("comment_author"),
            F.first("post_id").alias("comment_post"),
        )
    )
    found = lake.read(ACTIONS, days).where(
        F.col("action_type").isin(*SANCTIONS) & F.col("target_type").isin(*TARGETS)
    )
    return (
        found.join(comments.withColumnRenamed("comment_id", "target_id"), "target_id", "left")
        .withColumn(
            "post_id",
            F.expr(
                "CASE target_type WHEN 'post' THEN target_id WHEN 'comment' THEN comment_post END"
            ),
        )
        .join(
            posts.selectExpr("post_id", "author_id AS post_author", "post_status"),
            "post_id",
            "left",
        )
        .where("NOT coalesce(post_status = 'ad', false)")
        .selectExpr(
            "id",
            "target_type",
            "CASE target_type WHEN 'user' THEN target_id WHEN 'post' THEN post_author "
            "ELSE comment_author END AS author_id",
        )
    )


def week(spark, lake: Lake, monday: date, preview_end: date | None = None):
    """한 주(월~일)의 작성자별 수와 품질 기록. 원천이 비었으면 ValueError.

    가상 회원은 거르지 않고, 운영자와 광고 글, 자기 글에 한 활동은 뺀다. 같은 원천이면 몇 번을
    다시 돌려도 같은 값이다. preview_end가 있으면 그날까지 7일을 monday 키로 세고, 지난주
    팔로우 사본을 읽지 않아 잃은 팔로워는 NULL이다.
    """
    from pyspark.sql import functions as F

    if monday.weekday() != 0:
        # 다른 요일부터 7일을 읽으면 두 달력 주가 섞여 (dt, author_id)가 겹친다.
        raise ValueError(f"주는 월요일부터 셉니다: {monday}")
    if gaps := missing(lake, monday, preview_end):
        raise ValueError("원천이 비었습니다: " + ", ".join(gaps))
    days = window(monday, preview_end)
    sunday = days[-1]  # 미리 보기에서는 마감일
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
        with_actor_membership(with_members(gave, lake, sunday, "user_id"), lake, sunday, "actor_id")
        .withColumn(
            "reason",
            F.expr(
                "CASE WHEN post_status = 'ad' THEN 'ad_post' WHEN NOT is_member THEN 'operator' "
                "WHEN NOT actor_is_member THEN 'non_member_actor' "
                "WHEN is_self THEN 'self' END"
            ),
        )
        .cache()
    )
    counted = gave.where("reason IS NULL OR reason = 'self'")  # 자기 반응은 received()가 뺀다
    if preview_end is not None:
        # 미리 보기 7일은 두 달력 주에 걸친다. 한 키로 묶어 좋아요·북마크 쌍을 한 번만 센다.
        counted = counted.withColumn("dt", F.lit(monday))
    got = (
        received(lake, days, posts, "week", rows=counted)
        .withColumnRenamed("user_id", "author_id")
        .drop("dt")
    )

    changes = lake.read(f"{CLEAN}/post_changes", days)
    created = changes.where("event_type = 'post.created'")
    eligible_posts = posts.where("post_status <> 'ad'").select("post_id", "author_id")
    wrote = (
        created.select("post_id")
        .join(eligible_posts, "post_id")
        .groupBy("author_id")
        .agg(F.count("*").alias("post_count"))
    )
    hidden = (
        changes.where("event_type = 'post.hidden'")
        .select("post_id")
        .distinct()
        .join(eligible_posts, "post_id")
        .groupBy("author_id")
        .agg(F.count("*").alias("hidden_post_count"))
    )
    sanctioned = sanctions(lake, days, posts).cache()
    punished = (
        sanctioned.where("author_id IS NOT NULL")
        .groupBy("author_id")
        .agg(F.count("*").alias("sanction_count"))
    )

    now = followers(lake, sunday)
    before = None if preview_end else followers(lake, sunday - timedelta(days=7))
    base = now.withColumnRenamed("count", "follower_count")
    if before is not None:
        base = base.join(
            before.withColumnRenamed("count", "last_follower_count"),
            "author_id",
            "full",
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
    quality = measure(lake, days, seen, gave, got, sanctioned, created)
    for cached in (posts, seen, gave, sanctioned):
        cached.unpersist()
    return frame, quality


def measure(lake: Lake, days, seen, gave, got, sanctioned, created) -> dict:
    """빼기 전후의 수와 검사 결과. DQ-CR02는 붙이기 전 합이 acts()와 같은지다."""
    from pyspark.sql import functions as F

    reasons = {
        (row.act, row.reason or "kept"): row["count"]
        for row in seen.groupBy("act", "reason").count().collect()
    }
    acts_total = {
        row.act: row["count"]
        for row in (
            acts(lake, days)
            .where(F.col("act").isin(*SEEN, "posts", "follows"))
            .groupBy("act")
            .count()
            .collect()
        )
    }
    kinds = {}
    for act in SEEN:
        found = {reason: n for (name, reason), n in reasons.items() if name == act}
        kinds[act] = {"total": sum(found.values()), **dict(sorted(found.items()))}
    given = {
        (row.kind, row.reason or "kept"): row["count"]
        for row in gave.groupBy("kind", "reason").count().collect()
    }
    pre_exclusion = {kind: found["total"] for kind, found in kinds.items()}
    pre_exclusion["posts"] = created.count()
    pre_exclusion["follows"] = sum(n for (kind, _), n in given.items() if kind == "follow")
    total = sum(kind["total"] for kind in kinds.values())
    unmatched = sum(kind.get("unknown_author", 0) for kind in kinds.values())
    ratio = unmatched / total if total else 0.0
    matched = sanctioned.agg(
        F.count("author_id").alias("matched"), F.count("*").alias("total")
    ).first()
    unique_pairs = got.agg(
        F.sum("received_like_count").alias("like"),
        F.sum("received_bookmark_count").alias("bookmark"),
    ).first()
    return {
        "acts": kinds,
        "received": {
            kind: {reason: n for (name, reason), n in sorted(given.items()) if name == kind}
            for kind in ("like", "bookmark", "comment", "follow")
        },
        "sanctions": {
            "matched": matched.matched,
            "unmatched": matched.total - matched.matched,
        },
        "deduplicated_pairs": {
            kind: given.get((kind, "kept"), 0) - (unique_pairs[kind] or 0)
            for kind in ("like", "bookmark")
        },
        "DQ-CR02": all(count == acts_total.get(kind, 0) for kind, count in pre_exclusion.items()),
        "DQ-CR03": {
            "unmatched": unmatched,
            "total": total,
            "ratio": ratio,
            "passed": ratio <= UNMATCHED_LIMIT,
        },
    }


def decimal_ratio():
    from pyspark.sql import functions as F

    def rounded_ratio(numerator, denominator):
        """정수 원천 합의 비율을 최종 소수점 4자리에서 한 번 반올림한다."""
        if numerator is None or denominator is None or not denominator:
            return None
        with localcontext() as context:
            context.prec = 80
            if Decimal(numerator) > Decimal("999.9999") * Decimal(denominator):
                raise ValueError("반응률이 DECIMAL(7,4) 범위를 벗어났습니다.")
            return (Decimal(numerator) / Decimal(denominator)).quantize(
                Decimal("0.0001"), rounding=ROUND_HALF_UP
            )

    return F.udf(rounded_ratio, "decimal(7,4)")


def growth(lake: Lake, frame, monday: date, final: bool, history: dict, end: date | None = None):
    """게시된 확정 달력 주를 사용한다. 관측 가능한 주의 빠진 작성자는 활동이 0이다.

    end는 회원 사본의 날이다. 정기 실행은 그 주 일요일, 미리 보기는 마감일이다.
    """
    from pyspark.sql import functions as F

    prior = prior_weeks(monday)
    sunday = end or monday + timedelta(days=6)
    joined = lake.read(USERS, [sunday]).selectExpr("user_id AS author_id", "joined_date")
    frame = frame.join(joined, "author_id", "left").withColumn(
        "joined_date",
        F.when(F.col("joined_date") <= F.lit(sunday), F.col("joined_date")).otherwise(
            F.raise_error("관측 주를 확인할 가입일이 올바르지 않습니다.")
        ),
    )

    def to_decimal(column):
        return F.col(column).cast("decimal(18,0)")

    reactions = (
        to_decimal("received_like_count")
        + to_decimal("received_bookmark_count")
        + to_decimal("received_comment_count")
    ).cast("decimal(18,0)")
    exposure = to_decimal("received_exposure_count")
    ready = [day for day in prior if day in history]
    finalized_first_four = all(day in history for day in prior[:4])
    previous = (
        read_published(lake, *(history[day] for day in ready))
        if ready
        else frame.limit(0).withColumn("engagement_up_streak_weeks", F.lit(0))
    )
    if ready:
        previous = previous.join(joined, "author_id").where(
            F.date_add("dt", 6) >= F.col("joined_date")
        )
    last_week = F.col("dt") == F.lit(prior[0])
    last_four = F.col("dt") >= F.lit(prior[3])
    totals = previous.groupBy("author_id").agg(
        F.count(F.when(F.col("post_count") > 0, 1)).alias("active"),
        F.sum(F.when(last_four, reactions)).cast("decimal(18,0)").alias("baseline_reactions"),
        F.sum(F.when(last_four, exposure)).cast("decimal(18,0)").alias("baseline_exposures"),
        F.max(F.when(last_week, reactions)).alias("last_reactions"),
        F.max(F.when(last_week, exposure)).alias("last_exposure"),
        F.max(F.when(last_week, F.col("engagement_up_streak_weeks"))).alias("last_streak"),
    )
    frame = frame.join(totals, "author_id", "left")
    observed_prior = (
        F.size(
            F.filter(
                F.array(*[F.lit(day + timedelta(days=6)) for day in ready]),
                lambda end: end >= F.col("joined_date"),
            )
        )
        if ready
        else F.lit(0)
    )
    baseline_reactions = F.col("baseline_reactions")
    baseline_exposures = F.col("baseline_exposures")
    current = exposure >= 100
    comparable = (
        F.lit(finalized_first_four)
        & (F.col("joined_date") <= F.lit(prior[3] + timedelta(days=6)))
        & current
        & (reactions > 0)
        & (baseline_reactions > 0)
        & (baseline_exposures >= 100)
    )
    improved = (
        current
        & (F.col("last_exposure") >= 100)
        & (reactions * F.col("last_exposure") > F.col("last_reactions") * exposure)
    )
    ratio = decimal_ratio()
    return frame.select(
        "dt",
        "author_id",
        *[name for name in COUNTS if name != "sanction_count"],
        F.when(F.col("sanction_count").between(0, 2_147_483_647), F.col("sanction_count"))
        .otherwise(F.raise_error("제재 수가 INT 범위를 벗어났습니다."))
        .cast("int")
        .alias("sanction_count"),
        "follower_count",
        F.when(F.col("lost_follower_count") >= 0, F.col("lost_follower_count")).alias(
            "lost_follower_count"
        ),
        "is_suspended",
        "is_virtual",
        ratio(F.when(current, reactions), exposure).alias("engagement_rate"),
        ratio(
            F.when(comparable, reactions * baseline_exposures),
            exposure * baseline_reactions,
        ).alias("engagement_change_ratio"),
        F.when(improved, F.col("last_streak") + 1)
        .otherwise(0)
        .cast("int")
        .alias("engagement_up_streak_weeks"),
        (F.coalesce(F.col("active"), F.lit(0)) + (F.col("post_count") > 0).cast("int"))
        .cast("int")
        .alias("active_week_count_8w"),
        (observed_prior + 1).cast("int").alias("history_week_count"),
        F.lit(final).alias("is_final"),
    )


def follower_gap(lake: Lake, frame, sunday: date) -> int:
    """같은 일요일 사본에서 같은 컷오프로 표본의 팔로워 수를 독립 비교한다."""
    from pyspark.sql import functions as F

    sample = frame.select("author_id", "follower_count").orderBy("author_id").take(FOLLOWER_SAMPLE)
    if not sample:
        return 0
    # 시간대가 있는 값이어야 Spark가 실행 기기의 시간대로 읽지 않는다.
    end = bounds(sunday)[1]
    rows = (
        follows(lake, sunday)
        .where(F.col("author_id").isin(*[row.author_id for row in sample]))
        .where(F.col("created_at") < F.lit(end))
        .groupBy("author_id")
        .count()
        .collect()
    )
    counts = {row.author_id: row["count"] for row in rows}
    return sum(row.follower_count != counts.get(row.author_id, 0) for row in sample)


def naive_utc(value) -> datetime:
    """DB의 실행 시각을 naive UTC로 맞춘다. 드라이버나 SQLite가 시간대를 붙여 돌려줄 수 있다."""
    found = datetime.fromisoformat(str(value))
    return found.astimezone(UTC).replace(tzinfo=None) if found.tzinfo else found


def daily_proof(engine: Engine, days: list[date], receive_day: date) -> dict:
    """마지막 수신일의 최근 실행과 해당 주의 중요 검사 결과를 함께 확인한다."""
    required = sorted({*days, receive_day})
    with engine.connect() as db:
        run = db.execute(RECEIVE_RUN, {"day": receive_day}).mappings().first()
        results = (
            db.execute(DAILY_CHECK_RESULTS, {"days": required, "checks": DAILY_CRITICAL})
            .mappings()
            .all()
        )
    if not run or run["status"] != "success" or not run["ended_at"]:
        raise ValueError(f"{receive_day}의 최신 lake_daily 수신 실행이 성공하지 않았습니다.")
    latest = {(str(row["partition_dt"]), row["check_id"]): row for row in results}
    started, ended = (naive_utc(run[name]) for name in ("started_at", "ended_at"))
    if started < bounds(receive_day)[1].replace(tzinfo=None) or ended < started:
        raise ValueError(f"{receive_day} lake_daily 실행 시각이 마감 증빙과 맞지 않습니다.")
    checks = {}
    for day in required:
        for name in DAILY_CRITICAL:
            result = latest.get((day.isoformat(), name))
            if (
                not result
                or result["status"] != "pass"
                or (
                    day == receive_day
                    and not started <= datetime.fromisoformat(str(result["run_at"])) <= ended
                )
            ):
                raise ValueError(f"{day} lake_daily 중요 검사 미통과 또는 미확인: {name}")
            checks[f"{day}/{name}"] = result["id"]
    return {
        "receive_day": receive_day.isoformat(),
        "pipeline_run_id": run["id"],
        "checks": checks,
    }


def weekly_sources(lake: Lake, days: list[date], receive_day: date) -> dict:
    sunday = days[-1]
    sources = {
        (table, day)
        for day in days
        for table in (
            CLEAN_EVENTS,
            ACTIONS,
            *(f"{CLEAN}/{name}" for name in SOURCE_TABLES),
        )
    }
    comments = f"{CLEAN}/comment_changes"
    sources.update((comments, day) for day in comment_history(sunday) if lake.has(comments, day))
    sources.update(((USERS, sunday), (FOLLOWS, sunday), (FOLLOWS, sunday - timedelta(weeks=1))))
    sources.update(((RAW, receive_day), (CLEAN_EVENTS, receive_day)))
    post_days = saved_days(lake, POSTS)
    sources.update((POSTS, day) for day in post_days[-1:])
    return {
        f"{table}/dt={day}": version
        for table, day in sorted(sources)
        if (version := partition_version(lake, table, day)) is not None
    }


def build_week(
    spark, lake: Lake, engine: Engine, monday: date, final: bool, preview_end: date | None = None
) -> int:
    """원천과 품질이 확인된 주만 새 게시본을 연다.

    preview_end가 있으면 그날까지 7일의 잠정 게시본이다. 마감일 사본을 쓰고 이전 확정 주를
    읽지 않아 잃은 팔로워·반응률 변화율은 NULL, 연속 상승은 0, 관측 주는 1이다.
    """
    if monday.weekday() != 0:
        raise ValueError(f"주는 월요일부터 셉니다: {monday}")
    if preview_end is not None and final:
        raise ValueError("미리 보기는 확정으로 게시하지 않습니다.")
    sunday = window(monday, preview_end)[-1]
    if sunday <= yesterday() - timedelta(days=KEEP_DAYS[MART]):
        raise ValueError(f"보존 기간이 지난 주입니다: {monday}")
    previous = publication(lake, monday)
    if previous and previous["is_final"] and not final:
        return 0
    days = window(monday, preview_end)
    receive_day = sunday + timedelta(days=LATE_DAYS) if final else sunday
    if unfinished := [
        str(day) for day in sorted({*days, receive_day}) if not lake.has(CLEAN_EVENTS, day)
    ]:
        raise ValueError("clean/events가 끝나지 않은 날: " + ", ".join(unfinished))
    if not lake.has(RAW, receive_day):
        raise ValueError(f"{receive_day}의 마지막 수신 raw/events가 끝나지 않았습니다.")
    if gaps := missing(lake, monday, preview_end):
        raise ValueError("원천이 비었습니다: " + ", ".join(gaps))
    proof = daily_proof(engine, days, receive_day)
    sources = weekly_sources(lake, days, receive_day)

    def finalized_history():
        if preview_end is not None:
            return {}  # 미리 보기는 지난 확정 주와 비교하지 않는다
        return {
            day: manifest
            for day in prior_weeks(monday)
            if (manifest := publication(lake, day)) and manifest["is_final"]
        }

    history = finalized_history()

    def validate_sources():
        if (
            sources != weekly_sources(lake, days, receive_day)
            or proof != daily_proof(engine, days, receive_day)
            or finalized_history() != history
        ):
            raise ValueError("주간 집계 중에 원천이나 확정 이력이 바뀌었습니다.")

    base, quality = week(spark, lake, monday, preview_end)
    # 숨김·제재는 참고 지표다. 이 기록만으로 작성자 행을 만들지 않는다.
    starters = [name for name in COUNTS if name not in ("hidden_post_count", "sanction_count")]
    base = base.where(
        " OR ".join(f"{name} > 0" for name in starters) + " OR lost_follower_count != 0"
    )
    frame = growth(lake, base, monday, final, history, preview_end).cache()
    try:
        summary = contents(frame, monday, final)
        observed = {
            "DQ-CR01": summary["duplicate_keys"],
            "DQ-CR02": int(not quality["DQ-CR02"]),
            "DQ-CR03": quality["DQ-CR03"]["ratio"],
            "DQ-CR04": follower_gap(lake, frame, sunday),
        }
        checks = [
            {
                "check_id": name,
                "severity": CHECKS[name].severity,
                "status": status_of(name, value),
                "observed": value,
                "expected": CHECKS[name].threshold,
            }
            for name, value in observed.items()
        ]
        if blocked := [
            check["check_id"]
            for check in checks
            if check["severity"] == "critical" and check["status"] != "pass"
        ]:
            raise ValueError(f"작성자 주간 중요 검사 실패: {', '.join(blocked)}")
        versions = {
            "partitions": sources,
            "daily_proof": proof,
            "prior_publications": {
                day.isoformat(): manifest["source_fingerprint"] for day, manifest in history.items()
            },
        }
        if preview_end is not None:
            # 지문에 들어가 정기 게시본과 섞이지 않고, 게시 단계가 7일과 회원 사본의 날을 안다.
            versions["preview_week_end"] = preview_end.isoformat()
        fingerprint = digest([METRIC_VERSION, final, versions, summary["data_fingerprint"]])
        if previous and previous["source_fingerprint"] == fingerprint:
            validate_sources()
            save_checks(
                engine,
                monday,
                {check["check_id"]: check["observed"] for check in previous["checks"]},
            )
            return 0
        info = {
            "metric_version": METRIC_VERSION,
            "cutoff_utc": bounds(sunday)[1].isoformat(),
            "receive_through_utc": bounds(receive_day)[1].isoformat(),
            "source_versions": versions,
            "source_fingerprint": fingerprint,
            "contents": summary,
            "checks": checks,
            "quality_warning": [check for check in checks if check["status"] != "pass"],
            "activity": quality,
            "invalid_follower_balance_count": base.where("lost_follower_count < 0").count(),
        }
        publish(lake, frame, monday, final, previous, info, validate_sources)
        # MariaDB 기존 조회는 게시본의 검사 결과를 반영한다. 완료 정보가 기준이다.
        save_checks(engine, monday, observed)
        return summary["row_count"]
    finally:
        frame.unpersist()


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
    result = {ACTIONS: made[day]}
    # --date는 마감일이다. 마감일이 일요일인 월요일 실행만 두 주를 쓴다.
    if day.weekday() != 6:
        return result
    recent = day - timedelta(days=6)
    first_final = recent - timedelta(weeks=1)
    # 과거 정정은 연속 상승의 끝까지 전파될 수 있다. 기존 게시 주를 오래된 순서로 다시 본다.
    weeks = {first_final, recent} | {week for week in published_weeks(lake) if week > recent}
    for monday in sorted(weeks):
        previous = publication(lake, monday)
        final = monday == first_final or bool(previous and previous["is_final"])
        try:
            result[f"{FACT}/dt={monday}"] = build_week(spark, lake, engine, monday, final)
            # 바뀌지 않은 주도 다시 넘긴다. 같은 번호는 건너뛰고, 지난번에 못 쓴 주는 이번에 쓴다.
            result[f"{serving.TABLE}/{monday}"] = serving.publish_completed(
                engine, lake, publication(lake, monday)
            )
        except ValueError as error:
            raise SystemExit(f"{monday}부터 작성자 주간 게시를 멈췄습니다: {error}") from error
    if old := lake.prune(FACT, yesterday() - timedelta(days=6)):
        print(f"{FACT}: 보존 기간이 지난 {len(old)}주를 지웠습니다.")
    if old := serving.prune_weeks(engine):
        print(f"{serving.TABLE}: 보존 기간이 지난 {old}주를 지웠습니다.")
    return result


def run_preview(spark, lake: Lake, engine: Engine, end: date) -> dict[str, int]:
    """마감일까지 7일을 그 날이 든 주의 잠정 게시본 하나로 Gold와 MariaDB에 쓴다.

    정기 실행과 달리 조치를 뜨거나 지우지 않고 다른 주도 다시 보지 않는다. 그 주에 정기 게시본이
    있으면 덮지 않는다. 같은 원천으로 다시 돌리면 같은 게시 번호를 그대로 둔다.
    """
    monday = preview_key(end)
    previous = publication(lake, monday)
    if previous and "preview_week_end" not in previous["source_versions"]:
        raise SystemExit(f"{monday} 주에 정기 게시본이 있어 미리 보기로 덮지 않습니다.")
    try:
        made = build_week(spark, lake, engine, monday, False, end)
        published = serving.publish_completed(engine, lake, publication(lake, monday))
    except ValueError as error:
        raise SystemExit(f"{monday} 미리 보기 게시를 멈췄습니다: {error}") from error
    return {f"{FACT}/dt={monday}": made, f"{serving.TABLE}/{monday}": published}


def main() -> None:
    parser = ArgumentParser(description=__doc__.splitlines()[0])
    last = yesterday()
    when = parser.add_mutually_exclusive_group()
    when.add_argument(
        "--date",
        type=date.fromisoformat,
        default=last,
        help="마지막으로 뜰 날. 없으면 어제",
    )
    when.add_argument(
        "--preview-week-end",
        type=date.fromisoformat,
        help="손으로만 쓴다. 이 날까지 7일을 이 날이 든 주의 잠정 게시본으로 한 번 쓴다",
    )
    args = parser.parse_args()
    day = args.date
    if args.preview_week_end is not None:
        day = args.preview_week_end
    if day > last:
        raise SystemExit("아직 끝나지 않은 날은 뜨지 않습니다.")
    engine = create_engine(os.environ["ANALYTICS_DATABASE_URL"])
    if args.preview_week_end is not None:
        with recorded(engine, PREVIEW_JOB, day, backfill=True) as run:
            spark = session(f"tmi-creator-weekly preview {day}")
            try:
                made = run_preview(spark, Lake(spark, os.environ["LAKE_DIR"]), engine, day)
                run["rows"] = sum(made.values())
                show(day, made)
            finally:
                spark.stop()
        return
    with recorded(engine, JOB, day, backfill=day != last) as run:
        spark = session(f"tmi-creator-weekly {day}")
        try:
            made = run_day(spark, Lake(spark, os.environ["LAKE_DIR"]), engine, day)
            run["rows"] = sum(made.values())
            show(day, made)
        finally:
            spark.stop()


if __name__ == "__main__":
    main()
