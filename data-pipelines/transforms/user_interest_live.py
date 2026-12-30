"""회원의 지금 관심도를 만든다(#429). Spark Structured Streaming으로 항상 켜 둔다.

- 바탕은 feed_daily가 만든 골드 mart/user_interest_daily(28일 관심)다.
- 골드에 아직 없는 날의 행동만 Kafka에서 읽어 더한다. 그래서 같은 행동을 두 번 세지 않는다.
- 결과는 tmi_admin.user_interest_scores에 쓴다. 이 표는 이 작업만 쓴다.
- 최근 7일에 본 글(post)도 함께 둔다. 추천 피드가 이미 본 글을 뒤로 보낼 때 쓴다.
- 세는 규칙은 feed_daily와 같다. 그쪽 규칙을 바꾸면 여기도 바꾼다(test_user_interest_live.py).
- 다시 켜면 읽은 위치를 버리고 골드 다음 날의 0시부터 새로 읽는다. 그래서 같은 값이 된다.
"""

import os
from collections import defaultdict
from collections.abc import Iterable
from datetime import date, datetime, timedelta
from typing import NamedTuple

from ad_mart import session
from daily import FAKE_IDS, fake, utcnow
from feed_daily import (
    FACT,
    INTEREST,
    INTERESTED_MS,
    LIKE_POINT,
    MINE_SQL,
    REACT_MINUTES,
    SOURCE_TAG,
    STRONG_POINT,
    WATCHED_POINT,
    latest,
    saved_at,
)
from lake import Lake
from lake_daily import days_between
from post_surge import TOPIC, kafka_options
from sqlalchemy import bindparam, create_engine, text
from sqlalchemy.engine import Engine

GROUP = "tmi-spark-interest"
CHECKPOINT = "user-interest-live"
TOPICS = f"{TOPIC},tmi.comments.changed.v1"
KST = timedelta(hours=9)
REACT = timedelta(minutes=REACT_MINUTES)
KEPT = 20  # 회원마다 태그와 글쓴이를 각각 이만큼만 둔다.
MIN_SEEN = 3  # 이보다 적게 본 태그와 글쓴이는 저장하지 않는다.
SEEN_DAYS = 7  # 본 글은 이만큼 기억한다. 추천의 인기 글 기간과 같다.
# 이벤트 → (종류, 한 것인지 취소한 것인지)
ACTS = {
    "like.added": ("like", True),
    "like.removed": ("like", False),
    "bookmark.added": ("bookmark", True),
    "bookmark.removed": ("bookmark", False),
    "comment.created": ("comment", True),
    "comment.deleted": ("comment", False),
    "follow.created": ("follow", True),
    "follow.removed": ("follow", False),
    "post.not_interested": ("hide", True),
    "post.interest_restored": ("hide", False),
}

COLUMNS = (
    "user_id", "interest_type", "interest_id",
    "impression_count", "interested_count", "score", "computed_at",
)
SAVE = text(
    f"INSERT INTO tmi_admin.user_interest_scores ({', '.join(COLUMNS)}) "
    f"VALUES ({', '.join(':' + name for name in COLUMNS)})"
)
CHECK = text("SELECT 1 FROM tmi_admin.user_interest_scores LIMIT 1")
CLEAR = text("DELETE FROM tmi_admin.user_interest_scores")
REMOVE = text(
    "DELETE FROM tmi_admin.user_interest_scores WHERE user_id IN :ids AND interest_type <> 'post'"
).bindparams(bindparam("ids", expanding=True))
REMOVE_POSTS = text(
    "DELETE FROM tmi_admin.user_interest_scores "
    "WHERE user_id = :user AND interest_type = 'post' AND interest_id IN :ids"
).bindparams(bindparam("ids", expanding=True))
LEFT = text("SELECT id FROM tmi.users WHERE status = 'withdrawn'")
POSTS = text(
    "SELECT id, author_id FROM tmi.posts WHERE id IN :ids AND status <> 'ad'"
).bindparams(bindparam("ids", expanding=True))
TAGS = text(
    "SELECT p.post_id, p.hashtag_id FROM tmi.post_hashtags p "
    "JOIN tmi.hashtags h ON h.id = p.hashtag_id WHERE p.post_id IN :ids AND h.name <> :source"
).bindparams(bindparam("ids", expanding=True))

GOLD = (
    "user_id", "interest_type", "interest_id",
    "impression_count", "interested_count", "interest_points",
)
# 골드에는 글마다 센 값이 없어 노출 표에서 센다.
POSTS_SQL = f"""
SELECT user_id, 'post' AS interest_type, post_id AS interest_id, count(*) AS impression_count,
       count_if(liked_it) AS interested_count, CAST(sum(points) AS DOUBLE) AS interest_points
FROM ({MINE_SQL}) GROUP BY user_id, post_id
"""
RECENT = (
    "user_id BIGINT, interest_type STRING, interest_id BIGINT, "
    "impression_count BIGINT, interested_count BIGINT, interest_points DOUBLE"
)
# 점수 = 이 태그(글쓴이)의 글 한 번에 준 평균 점수 - 그 회원이 평소 주는 평균 점수.
# 글쓴이는 글마다 한 명이라, 글쓴이 행을 모두 더하면 그 회원이 본 전체가 된다.
SCORE_SQL = f"""
WITH merged AS (
  SELECT user_id, interest_type, interest_id, sum(impression_count) AS impression_count,
         sum(interested_count) AS interested_count, sum(interest_points) AS interest_points
  FROM (SELECT * FROM gold UNION ALL SELECT * FROM recent)
  GROUP BY user_id, interest_type, interest_id
), usual AS (
  SELECT user_id, sum(interest_points) / sum(impression_count) AS rate
  FROM merged WHERE interest_type = 'author' GROUP BY user_id
), scored AS (
  SELECT m.*, CAST(m.interest_points / m.impression_count - u.rate AS DECIMAL(5,4)) AS score
  FROM merged m JOIN usual u ON u.user_id = m.user_id
  WHERE m.impression_count >= {MIN_SEEN} OR m.interest_type = 'post'
), ranked AS (
  SELECT *, row_number() OVER (
           PARTITION BY user_id, interest_type
           ORDER BY abs(score) DESC, impression_count DESC, interest_id) AS turn
  FROM scored WHERE score <> 0 OR interest_type = 'post'
)
SELECT user_id, interest_type, interest_id, impression_count, interested_count, score
FROM ranked WHERE turn <= {KEPT} OR interest_type = 'post'
"""


class Seen(NamedTuple):
    impression_id: str
    start: datetime  # 보이기 시작한 시각(UTC)
    ended: datetime
    post_id: int
    visible_ms: int


class Act(NamedTuple):
    order: tuple[int, datetime, str]  # 순번, 시각, event_id
    kind: str
    item: int  # 같은 것끼리 누르고 취소한 짝이다: 글, 댓글, 팔로우한 회원
    post_id: int | None
    added: bool
    impression_id: str | None

    @property
    def at(self) -> datetime:
        return self.order[1]


def in_kst(at: datetime) -> date:
    return (at + KST).date()


def points(kinds: set[str], visible_ms: int) -> float:
    """노출 한 번의 관심 점수. feed_daily의 INTEREST_SQL과 같다. 0보다 크면 관심이다."""
    if "hide" in kinds:
        return 0
    return min(
        1,
        WATCHED_POINT * (visible_ms >= INTERESTED_MS)
        + LIKE_POINT * ("like" in kinds)
        + STRONG_POINT * bool(kinds & {"bookmark", "comment", "follow"}),
    )


def interested(
    seen: Iterable[Seen], acts: Iterable[Act], opened: dict[str, str], authors: dict[int, int]
) -> list[tuple[Seen, float]]:
    """한 회원의 노출마다 관심 점수를 매긴다. 반응은 30분 안의 노출 하나에만 붙인다."""
    seen = [s for s in seen if s.post_id in authors]
    acts = list(acts)
    kinds: dict[str, set[str]] = defaultdict(set)
    for act in acts:
        if not act.added:
            continue
        # 상세에서 누른 반응이면 그 상세를 연 피드 노출로 바꾼다. 번호가 없으면 시간으로 정한다.
        source = opened.get(act.impression_id, act.impression_id)
        found = [
            s
            for s in seen
            if act.at < s.start + REACT
            and (s.start <= act.at if source is None else s.impression_id == source)
            and (
                authors[s.post_id] == act.item if act.kind == "follow" else s.post_id == act.post_id
            )
        ]
        if not found:
            continue
        shown = max(found, key=lambda s: (s.start, s.impression_id))
        # 30분 안에 취소했으면 하지 않은 것이다. 마지막 상태만 본다.
        last = max(
            (
                other
                for other in acts
                if (other.kind, other.item) == (act.kind, act.item)
                and other.at < shown.start + REACT
            ),
            key=lambda other: other.order,
        )
        if last.added:
            kinds[shown.impression_id].add(act.kind)
    return [(s, points(kinds[s.impression_id], s.visible_ms)) for s in seen]


class Recent:
    """골드에 아직 없는 날의 행동. 회원별로 메모리에 두고 event_id가 같으면 한 번만 센다."""

    def __init__(self) -> None:
        self.seen: dict[int, dict[str, Seen]] = defaultdict(dict)
        self.acts: dict[int, dict[str, Act]] = defaultdict(dict)
        self.opened: dict[int, dict[str, str]] = defaultdict(dict)  # 상세 → 연 피드 노출

    def add(self, rows: Iterable, after: date) -> dict[int, set[int]]:
        """after보다 뒤의 행동만 담고, 값이 바뀔 수 있는 회원과 그 글을 돌려준다."""
        touched: dict[int, set[int]] = defaultdict(set)
        for row in rows:
            at, user, event = datetime.fromisoformat(row["at"]), row["user_id"], row["event_id"]
            if in_kst(at) <= after:
                continue
            if row["event_type"] == "post.exposed":
                shown = timedelta(milliseconds=row["visible_ms"])
                start = datetime.fromisoformat(row["started"]) if row["started"] else at - shown
                self.seen[user][event] = Seen(
                    row["impression_id"], start, at, row["post_id"], row["visible_ms"]
                )
            elif row["event_type"] == "post.viewed":
                self.opened[user][row["impression_id"]] = row["from_impression_id"]
            else:
                kind, added = ACTS[row["event_type"]]
                item = {"follow": row["target_id"], "comment": row["comment_id"]}.get(
                    kind, row["post_id"]
                )
                self.acts[user][event] = Act(
                    (row["event_seq"] or 0, at, event),
                    kind, item, row["post_id"], added, row["impression_id"],
                )
            posts = touched[user]
            if row["post_id"] is not None:
                posts.add(row["post_id"])
        return touched

    def forget(self, until: date) -> None:
        """새 골드에 들어간 날을 버린다."""
        for user in list(self.seen):
            left = {k: s for k, s in self.seen[user].items() if in_kst(s.ended) > until}
            if left:
                self.seen[user] = left
            else:
                del self.seen[user]
        for user in list(self.acts):
            left = {k: a for k, a in self.acts[user].items() if in_kst(a.at) > until}
            if left:
                self.acts[user] = left
            else:
                del self.acts[user]
        for user in list(self.opened):
            if user not in self.seen:
                del self.opened[user]

    def posts(self, users: Iterable[int]) -> set[int]:
        return {s.post_id for user in users for s in self.seen.get(user, {}).values()}

    def counts(self, users: Iterable[int], authors: dict, tags: dict) -> list[tuple]:
        """골드와 같은 모양: (회원, 종류, 번호, 본 수, 관심 수, 점수)"""
        total: dict[tuple, list] = defaultdict(lambda: [0, 0, 0.0])
        for user in users:
            acts = self.acts.get(user, {}).values()
            seen = self.seen.get(user, {}).values()
            for s, point in interested(seen, acts, self.opened.get(user, {}), authors):
                about = [("author", authors[s.post_id]), ("post", s.post_id)]
                about += [("tag", tag) for tag in tags.get(s.post_id, ())]
                for kind, number in about:
                    count = total[user, kind, number]
                    count[0] += 1
                    count[1] += point > 0
                    count[2] += point
        return [(*key, *count) for key, count in total.items()]


def subjects(engine: Engine, posts: Iterable[int]) -> tuple[dict[int, int], dict[int, list[int]]]:
    """글의 글쓴이와 태그. 이벤트에는 없고, 오늘 쓴 글은 HDFS의 사본에도 아직 없다."""
    ids = sorted(posts)
    authors: dict[int, int] = {}
    tags: dict[int, list[int]] = defaultdict(list)
    with engine.connect() as db:
        for first in range(0, len(ids), 1000):
            some = ids[first : first + 1000]
            authors.update((row.id, row.author_id) for row in db.execute(POSTS, {"ids": some}))
            for row in db.execute(TAGS, {"ids": some, "source": SOURCE_TAG}):
                tags[row.post_id].append(row.hashtag_id)
    return authors, tags


def save(engine: Engine, touched: dict[int, set[int]] | None, rows: list[dict]) -> int:
    """회원의 태그와 글쓴이는 통째로, 글은 바뀐 것만 바꾼다. touched가 없으면 모두 바꾼다.

    읽는 쪽에는 한 번에 바뀐다.
    """
    now = utcnow()
    with engine.begin() as db:
        left = set(db.scalars(LEFT))
        rows = [row | {"computed_at": now} for row in rows if row["user_id"] not in left]
        if touched is None:
            db.execute(CLEAR)
        else:
            ids = sorted(touched)
            for first in range(0, len(ids), 1000):
                db.execute(REMOVE, {"ids": ids[first : first + 1000]})
            for user in ids:
                if touched[user]:
                    db.execute(REMOVE_POSTS, {"user": user, "ids": sorted(touched[user])})
        for first in range(0, len(rows), 1000):
            db.execute(SAVE, rows[first : first + 1000])
    return len(rows)


# ---- Spark ----


def parse(messages):
    """Kafka 메시지에서 관심에 쓰는 행동만 고른다."""
    from pyspark.sql import functions as F

    schema = (
        "event_id STRING, event_seq BIGINT, event_type STRING, occurred_at TIMESTAMP, "
        "session_id STRING, payload STRUCT<post_id: BIGINT, user_id: BIGINT, author_id: BIGINT, "
        "comment_id: BIGINT, follower_id: BIGINT, followee_id: BIGINT, surface: STRING, "
        "visible_ms: BIGINT, started_at: TIMESTAMP, impression_id: STRING, "
        "from_impression_id: STRING>"
    )
    kind = F.col("e.event_type")
    wanted = (
        (
            (kind == "post.exposed")
            & F.col("e.payload.surface").startswith("home")
            & F.col("e.payload.visible_ms").isNotNull()
        )
        | ((kind == "post.viewed") & F.col("e.payload.from_impression_id").isNotNull())
        | kind.isin(*ACTS)
    )
    # 댓글의 author_id는 댓글을 쓴 회원이다.
    user = F.coalesce("e.payload.user_id", "e.payload.follower_id", "e.payload.author_id")
    # datetime으로 받으면 서버 시간대로 바뀐다. UTC 글자로 받는다.
    clock = "yyyy-MM-dd HH:mm:ss.SSS"
    return (
        messages.select(F.from_json(F.col("value").cast("string"), schema).alias("e"))
        .where(wanted)
        .select(
            "e.event_id",
            "e.event_seq",
            "e.event_type",
            F.date_format("e.occurred_at", clock).alias("at"),
            user.alias("user_id"),
            "e.payload.post_id",
            "e.payload.comment_id",
            F.col("e.payload.followee_id").alias("target_id"),
            "e.payload.visible_ms",
            F.date_format("e.payload.started_at", clock).alias("started"),
            "e.payload.impression_id",
            "e.payload.from_impression_id",
            "e.session_id",
        )
        .where("event_id IS NOT NULL AND at IS NOT NULL AND user_id IS NOT NULL")
        .where(f"user_id < {FAKE_IDS} AND NOT {fake()}")
        .drop("session_id")
    )


class Live:
    def __init__(self, spark, lake: Lake, engine: Engine):
        self.spark, self.lake, self.engine = spark, lake, engine
        self.recent = Recent()
        self.day, self.stamp, self.gold, self.posts = None, 0, None, None
        if not self.renew():
            raise SystemExit("골드의 관심 표가 없습니다. feed_daily를 먼저 실행하세요.")

    def renew(self) -> bool:
        """더 새 골드나 다시 만든 골드가 있으면 바꾼다.

        배치가 지금 골드를 다시 쓰는 동안에는 그 전날이 가장 새것으로 보인다. 뒤로는 가지 않는다.
        """
        day = latest(self.lake, INTEREST, in_kst(utcnow()))
        if day is None or (self.day and day < self.day):
            return False
        stamp = saved_at(self.lake, INTEREST, day)
        if (day, stamp) == (self.day, self.stamp):
            return False
        # 배치가 파일을 바꿔도 읽던 값을 쓰도록 메모리에 둔다.
        fresh = self.lake.read(INTEREST, [day])
        if "interest_points" not in fresh.columns:  # 점수 열을 더하기 전에 만든 골드
            fresh = fresh.selectExpr("*", f"interested_count * {WATCHED_POINT} AS interest_points")
        fresh = fresh.withColumn("interest_points", fresh["interest_points"].cast("double"))
        fresh = fresh.select(*GOLD).cache()
        fresh.count()
        posts = self.seen_posts(day)
        if self.gold is not None:
            self.gold.unpersist()
            self.posts.unpersist()
        self.day, self.stamp, self.gold, self.posts = day, stamp, fresh, posts
        return True

    def seen_posts(self, day: date):
        """회원이 최근 7일에 본 글. 골드와 같은 날까지 센다."""
        days = days_between(day - timedelta(days=SEEN_DAYS - 1), day)
        if any(self.lake.has(FACT, past) for past in days):
            self.lake.read(FACT, days).createOrReplaceTempView("recent")
            posts = self.spark.sql(POSTS_SQL).cache()
        else:
            posts = self.spark.createDataFrame([], RECENT)
        posts.count()
        return posts

    def write(self, batch, number: int) -> None:
        touched = self.recent.add(batch.toLocalIterator(), self.day)
        if self.renew():
            self.recent.forget(self.day)
            touched = None
        saved = self.refresh(touched) if touched is None or touched else 0
        who = "all" if touched is None else len(touched)
        print(f"batch {number}: gold {self.day}, members {who}, rows {saved}", flush=True)

    def refresh(self, touched: dict[int, set[int]] | None = None) -> int:
        """골드에 최근 행동을 더해 점수를 다시 낸다. touched가 없으면 모든 회원이다."""
        gold, posts = self.gold, self.posts
        if touched is not None:
            chosen = self.spark.createDataFrame([(user,) for user in touched], "user_id BIGINT")
            gold = gold.join(chosen, "user_id", "left_semi")
            pairs = [(user, post) for user, some in touched.items() for post in some]
            changed = self.spark.createDataFrame(pairs, "user_id BIGINT, interest_id BIGINT")
            posts = posts.join(changed, ["user_id", "interest_id"], "left_semi")
        who = self.recent.seen.keys() if touched is None else touched
        authors, tags = subjects(self.engine, self.recent.posts(who))
        recent = [
            row
            for row in self.recent.counts(who, authors, tags)
            if touched is None or row[1] != "post" or row[2] in touched[row[0]]
        ]
        gold.unionByName(posts).createOrReplaceTempView("gold")
        self.spark.createDataFrame(recent, RECENT).createOrReplaceTempView("recent")
        rows = [row.asDict() for row in self.spark.sql(SCORE_SQL).collect()]
        return save(self.engine, touched, rows)


def start(live: Live, messages, folder: str):
    """읽은 위치는 켜져 있는 동안만 쓴다. 지난번 것이 남아 있으면 지운다."""
    lake = live.lake
    lake.fs.delete(lake.hadoop.Path(folder), True)
    return (
        parse(messages)
        .writeStream.option("checkpointLocation", folder)
        .trigger(processingTime="1 minute")
        .foreachBatch(live.write)
        .start()
    )


def main() -> None:
    engine = create_engine(os.environ["ANALYTICS_DATABASE_URL"], pool_pre_ping=True)
    with engine.connect() as db:  # 새 기록이 올 때까지 DB 접속 문제가 숨지 않게 먼저 본다.
        db.execute(CHECK)
    spark = session("tmi-user-interest-live")
    spark.sparkContext.setLogLevel("WARN")
    live = Live(spark, Lake(spark, os.environ["LAKE_DIR"]), engine)
    # 새 행동이 없어도 골드의 관심은 바로 쓸 수 있어야 한다.
    print(f"gold {live.day}: rows {live.refresh()}", flush=True)

    first = datetime.combine(live.day + timedelta(days=1), datetime.min.time()) - KST
    options = kafka_options(os.environ, GROUP) | {
        "subscribe": TOPICS,
        "startingTimestamp": str(int((first - datetime(1970, 1, 1)).total_seconds() * 1000)),
        "startingOffsetsByTimestampStrategy": "latest",  # 그 뒤의 기록이 없는 파티션
    }
    messages = spark.readStream.format("kafka").options(**options).load()
    query = start(live, messages, f"{os.environ['CHECKPOINT_DIR']}/{CHECKPOINT}")
    ready = False
    while not query.awaitTermination(5):  # 작업이 실패하면 여기서 예외가 난다.
        if not ready and query.status["message"].startswith("Waiting"):
            # 첫 묶음을 읽고 저장까지 했다. 설치 스크립트(install_spark.sh)가 이 줄을 기다린다.
            ready = True
            print("ready", flush=True)


if __name__ == "__main__":
    main()
