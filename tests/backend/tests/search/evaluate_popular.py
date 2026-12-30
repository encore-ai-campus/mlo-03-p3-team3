"""동일한 평가 자료로 인기순 첫 페이지의 nDCG@5와 조회 시간 측정 (#461)."""

from datetime import timedelta
from math import log2
from statistics import mean, median
from time import perf_counter

from sqlalchemy import select
from sqlalchemy.orm import Session

from tmi_sns.db.base import utcnow
from tmi_sns.modules.accounts.models import User
from tmi_sns.modules.posts.models import Hashtag, Post, PostHashtag
from tmi_sns.modules.search import service


def dcg(grades):
    return sum((2**grade - 1) / log2(rank + 2) for rank, grade in enumerate(grades[:5]))


def test_compare_popular(engine, auth_client, monkeypatch):
    now = utcnow()
    monkeypatch.setattr(service, "utcnow", lambda: now)
    labels = {}
    # 제목 정확 일치의 최신순 위치를 달리해 후보군 크기에 따른 누락도 평가한다.
    with Session(engine) as db:
        user = db.scalar(select(User.id).where(User.handle == "tester1"))
        for word, exact in [("점심", 25), ("캠핑", 83), ("분리수거", 175)]:
            tag = Hashtag(name=word, display_name=word, review_status="approved")
            db.add(tag)
            grades = labels[word] = {}
            posts = [
                Post(
                    author_id=user,
                    title=word if rank == exact else f"{word} 후기" if rank in (40, 70) else "일상",
                    content=f"어제 {word} 이야기를 들었다",
                    like_count=10000 if rank <= exact // 30 else rank % 9,
                    comment_count=rank % 3,
                    created_at=now - timedelta(hours=rank),
                )
                for rank in range(1, 201)
            ]
            db.add_all(posts)
            db.flush()
            for rank, post in enumerate(posts, 1):
                if rank in (13, 70, 89):
                    db.add(PostHashtag(post_id=post.id, hashtag_id=tag.id))
                grades[post.id] = {exact: 4, 70: 3, 40: 2, 13: 1, 89: 1}.get(rank, 0)
        db.commit()
    for window in (50, 100, 200):
        monkeypatch.setattr(service, "POPULAR_WINDOW", window)
        times, gains = [], []
        for trial in range(8):
            for word, grades in labels.items():
                with Session(engine) as db:
                    start = perf_counter()
                    response, _, _ = service.search(db, word, "posts", None, 10, None, "popular")
                    elapsed = (perf_counter() - start) * 1000
                if trial:
                    times.append(elapsed)
                    actual = [grades[item.id] for item in response.items]
                    gains.append(dcg(actual) / dcg(sorted(grades.values(), reverse=True)))
        print(f"window={window} nDCG@5={mean(gains):.4f} median_ms={median(times):.3f}")
