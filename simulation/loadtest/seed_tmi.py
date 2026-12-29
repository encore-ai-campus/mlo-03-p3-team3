"""TMI 검색 부하 테스트용 데이터 적재 (가상 페르소나 기반).

tmi 스키마(install.sql)가 설치된 DB에 사용자·프로필·해시태그·게시물을 넣는다.
게시물 시각은 '사용자가 매년 2배로 는다'는 가정에 맞춰 최근일수록 많게 분포시킨다.

  python seed_tmi.py --users 5000 --posts 820000 --months 6
  python seed_tmi.py --grow-to 3600000          # 기존 게시물을 복제해 규모만 키움
  python seed_tmi.py --cleanup                   # 부하 테스트 데이터만 삭제
"""

import argparse
import csv
import math
import os
import random
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pymysql

HERE = Path(__file__).resolve().parent
PERSONA_DIR = HERE.parent / "personas"
BACKEND_DIR = HERE.parents[1] / "services/sns/backend"
sys.path.insert(0, str(PERSONA_DIR))
from plan_day import COMMON_TERMS, SEARCH_TERMS  # noqa: E402

PERSONA_CSV = os.getenv("PERSONA_CSV", str(PERSONA_DIR / "personas_v2_10000.csv"))
# 부하 테스트 데이터는 ID 1,000,000부터 쓴다. 정리: id >= BASE 행만 지우면 된다.
BASE = 1_000_000
LOAD_PASSWORD = os.environ.get(
    "LOAD_PASSWORD", ""
)  # 부하용 계정 공통 비밀번호. 저장소에 쓰지 않는다.
# 팀 DB(mariadb 192.168.0.206). 접속 정보는 환경변수로만 받는다.
DB = dict(
    host=os.getenv("DB_HOST", "192.168.0.206"),
    user=os.environ["DB_USER"],
    password=os.environ["DB_PASSWORD"],
    database=os.getenv("DB_NAME", "tmi"),
    charset="utf8mb4",
    autocommit=False,
    read_timeout=3600,
)

OPEN = [
    "오늘은",
    "요즘",
    "주말에",
    "퇴근하고",
    "아침부터",
    "오랜만에",
    "드디어",
    "어제",
    "이번 주는",
]
MID = [
    "다녀왔어요",
    "해봤는데 생각보다 좋았다",
    "기록해둔다",
    "너무 행복했음",
    "또 하고 싶다",
    "사진 몇 장 남겨요",
    "다들 어떻게 지내세요?",
    "날씨가 추워서 집콕",
    "소소하게 보낸 하루",
    "계획보다 늦어졌지만 만족",
    "친구랑 같이 했어요",
    "혼자서도 충분히 좋았다",
]
TAIL = ["ㅎㅎ", "😊", "!!", "~", "ㅋㅋ", "🙂", "", "", ""]


def make_text(rng: random.Random, cluster: str) -> tuple[str, str, list[str]]:
    pool = SEARCH_TERMS.get(cluster) or SEARCH_TERMS["DAILY"]
    terms = rng.sample(pool, k=min(len(pool), rng.choice([1, 2, 2, 3])))
    if rng.random() < 0.35:
        terms.append(rng.choice(COMMON_TERMS))
    parts = [rng.choice(OPEN)]
    for t in terms:
        parts.append(f"{t} {rng.choice(MID)}")
    while sum(len(p) for p in parts) < rng.randint(70, 170):
        parts.append(rng.choice(MID))
    content = " ".join(parts) + rng.choice(TAIL)
    title = f"{terms[0]} {rng.choice(['기록', '일상', '후기', '이야기', '메모'])}"
    tags = [t.replace(" ", "") for t in terms[: rng.choice([0, 1, 1, 2])]]
    return title[:100], content[:2000], tags


def created_at(rng: random.Random, now: datetime, months: float) -> datetime:
    """연 2배 성장: 밀도 ∝ 2^t. 역변환 샘플링."""
    span = months / 12
    u = rng.random()
    t = math.log2(2**-span + u * (1 - 2**-span))  # -span..0 (년)
    return now + timedelta(days=t * 365) + timedelta(seconds=rng.randint(0, 59))


def seed(args) -> None:
    rng = random.Random(args.seed)
    rows = list(csv.DictReader(open(PERSONA_CSV, encoding="utf-8-sig")))[: args.users]
    conn = pymysql.connect(**DB)
    cur = conn.cursor()
    now = datetime.now(UTC).replace(tzinfo=None)
    s = time.time()

    if not LOAD_PASSWORD:
        sys.exit("LOAD_PASSWORD 환경변수가 필요합니다.")
    sys.path.insert(0, str(BACKEND_DIR))
    from tmi_sns.core.security import hash_password  # 팀 백엔드와 같은 scrypt 해시

    pw = hash_password(LOAD_PASSWORD)
    cur.executemany(
        "INSERT INTO users (id,email,password_hash,handle,created_at) VALUES (%s,%s,%s,%s,%s)",
        [
            (
                BASE + i + 1,
                f"load{i + 1}@example.test",
                pw,
                f"lt_{i + 1:06d}",
                now - timedelta(days=200),
            )
            for i in range(len(rows))
        ],
    )
    cur.executemany(
        "INSERT INTO profiles (user_id,nickname,bio) VALUES (%s,%s,%s)",
        [
            (BASE + i + 1, (r["닉네임"] or f"user{i}")[:30], (r["기존_자기소개"] or "")[:160])
            for i, r in enumerate(rows)
        ],
    )
    names = sorted(
        {t.replace(" ", "") for ts in SEARCH_TERMS.values() for t in ts} | set(COMMON_TERMS)
    )
    cur.execute("SELECT name, id FROM hashtags")
    tag_id = {n: i for n, i in cur.fetchall()}
    new = [n for n in names if n.lower() not in tag_id]
    cur.executemany(
        "INSERT INTO hashtags (id,name,display_name,review_status) VALUES (%s,%s,%s,'approved')",
        [(BASE + k + 1, n.lower(), n) for k, n in enumerate(new)],
    )
    tag_id.update({n.lower(): BASE + k + 1 for k, n in enumerate(new)})
    conn.commit()
    print(f"users {len(rows)} hashtags {len(names)}", flush=True)

    clusters = [r["관심사_클러스터"] for r in rows]
    batch, tags = [], []
    for pid in range(1, args.posts + 1):
        author = rng.randrange(len(rows))
        title, content, ts = make_text(rng, clusters[author])
        batch.append(
            (BASE + pid, BASE + author + 1, title, content, created_at(rng, now, args.months))
        )
        tags.extend(
            (BASE + pid, tag_id[t.lower()], k) for k, t in enumerate(ts) if t.lower() in tag_id
        )
        if len(batch) == 5000 or pid == args.posts:
            cur.executemany(
                "INSERT INTO posts (id,author_id,title,content,created_at,updated_at)"
                " VALUES (%s,%s,%s,%s,%s,%s)",
                [b + (b[4],) for b in batch],
            )
            cur.executemany(
                "INSERT IGNORE INTO post_hashtags (post_id,hashtag_id,position) VALUES (%s,%s,%s)",
                tags,
            )
            conn.commit()
            batch, tags = [], []
            if pid % 100000 == 0:
                print(f"posts {pid:,} ({time.time() - s:.0f}s)", flush=True)
    cur.execute("ANALYZE TABLE posts, post_hashtags, users, profiles")
    cur.fetchall()
    print(f"done {args.posts:,} posts in {time.time() - s:.0f}s")


def cleanup() -> None:
    """부하 테스트 데이터만 지운다(id >= BASE, 이메일 load*@example.test)."""
    conn = pymysql.connect(**DB)
    cur = conn.cursor()
    for sql in [
        "DELETE FROM post_hashtags WHERE post_id >= %s",
        "DELETE FROM posts WHERE id >= %s",
        "DELETE FROM user_sessions WHERE user_id >= %s",
        "DELETE FROM profiles WHERE user_id >= %s",
        "DELETE FROM users WHERE id >= %s AND email LIKE 'load%%@example.test'",
        "DELETE FROM hashtags WHERE id >= %s",
    ]:
        while cur.execute(sql + " LIMIT 50000", (BASE,)):
            conn.commit()
    conn.commit()
    print("cleanup done")


def grow(target: int) -> None:
    """기존 게시물을 복제해 target 건까지 늘린다(내용 분포 동일, 시각은 더 과거로 이동)."""
    conn = pymysql.connect(**DB)
    cur = conn.cursor()
    s = time.time()
    while True:
        cur.execute("SELECT COUNT(*), MAX(id) FROM posts WHERE id >= %s", (BASE,))
        n, m = cur.fetchone()
        if n >= target:
            break
        take = min(n, target - n)
        cur.execute(
            "INSERT INTO posts (id,author_id,title,content,status,created_at,updated_at) "
            "SELECT id+%s,author_id,title,content,status,created_at - INTERVAL 1 YEAR,updated_at "
            "FROM posts WHERE id >= %s ORDER BY id LIMIT %s",
            (m - BASE + 1, BASE, take),
        )
        conn.commit()
        print(f"posts {n + take:,} ({time.time() - s:.0f}s)", flush=True)
    cur.execute("ANALYZE TABLE posts")
    cur.fetchall()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--users", type=int, default=5000)
    ap.add_argument("--posts", type=int, default=820000)
    ap.add_argument("--months", type=float, default=6)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--grow-to", type=int)
    ap.add_argument("--cleanup", action="store_true")
    a = ap.parse_args()
    cleanup() if a.cleanup else grow(a.grow_to) if a.grow_to else seed(a)
