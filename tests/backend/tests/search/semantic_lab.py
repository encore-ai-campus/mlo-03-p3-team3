"""#464 합성 문서 전용. 서비스나 데이터 레이크에 연결하지 않는다."""

import hashlib
import json
import math
from typing import NamedTuple

from tmi_sns.modules.posts.models import Post
from tmi_sns.modules.posts.service import public_posts
from tmi_sns.modules.search import service
from tmi_sns.modules.social.service import blocked_user_ids

CARD = {
    "v": "2026-12-30",
    "source": "synthetic-464-v1",
    "model": "context-count-v1",
    "mask": "vocabulary-only-v1",
    "label": "visible-15s-v1",
    "split": "분할 불가",
    "chunk": 8,
    "overlap": 2,
}
# 판정 점수와 평가 문장을 넣지 않은 합성 예문이다. 함께 쓰인 단어 횟수로 단어를 표현한다.
CONTEXTS = (
    "자취 혼자 한끼 식사",
    "혼밥 혼자 한끼 식사",
    "요리 반찬 한끼 만들기",
    "레시피 반찬 한끼 만들기",
    "도시락 점심 메뉴 반찬",
    "점심 식사 메뉴 도시락",
    "자전거 출퇴근 교통",
    "도로 출퇴근 교통",
    "자전거도로 출퇴근 교통",
    "주말나들이 소풍 여행",
    "나들이 소풍 여행",
    "주말 나들이 여행",
    "공원 소풍 여행",
    "도서관 독서 문화",
    "책 독서 문화",
    "카페 모임 커피",
    "사과 과일 간식",
    "과일 보관 간식",
    "냉장 보관 간식",
)
WORDS = sorted(set(" ".join(CONTEXTS).split()))


def embed(text):
    # 인증 정보·주소·멘션 등을 포함한 임의 문자열은 남기지 않는다. 어휘와 완전 일치만 허용.
    counts = [0] * len(WORDS)
    for token in text.split():
        if token not in WORDS:
            continue
        for sentence in CONTEXTS:
            if token in sentence.split():
                for neighbor in sentence.split():
                    if neighbor != token:
                        counts[WORDS.index(neighbor)] += 1
    length = math.hypot(*counts) or 1
    return tuple(value / length for value in counts)


class Document(NamedTuple):
    version: int
    digest: str
    vectors: list[tuple[float, ...]]


class Index:
    def __init__(self):
        self.sequence = {}
        self.documents = {}

    def update(self, post, event_seq):
        if event_seq <= self.sequence.get(post.id, 0):
            return
        self.sequence[post.id] = event_seq
        self.documents.pop(post.id, None)
        if post.status != "active" or post.deleted_at is not None:
            return
        source = json.dumps([post.title, post.content], ensure_ascii=False)
        digest = hashlib.sha256(source.encode()).hexdigest()
        words = [word for word in (post.title + " " + post.content).split() if word in WORDS]
        width = CARD["chunk"]
        vectors = []
        for i in range(0, len(words), width - CARD["overlap"]):
            vectors.append(embed(" ".join(words[i : i + width])))
            if i + width >= len(words):
                break
        if vectors:
            self.documents[post.id] = Document(post.version, digest, vectors)

    def find(self, query):
        vector = embed(query)
        matches = []
        for pid, doc in self.documents.items():
            score = max(math.sumprod(vector, chunk) for chunk in doc.vectors)
            if score >= 0.35:
                matches.append((score, pid, doc.version))
        return [(pid, version) for _, pid, version in sorted(matches, reverse=True)]


def retrieve(db, viewer, query, mode, index):
    """첫 10건의 번호를 비교한다. 현재 인기순 순서를 유지하고 3건 미만일 때만 채운다."""
    q = service.normalize_query(query)
    blocked = blocked_user_ids(db, viewer.id)
    ids, candidates = [], []
    if mode != "vector":
        stmt = service._posts_stmt(viewer, blocked, q)
        ids = service._popular_ids(db, stmt, viewer, q, blocked, None)[:10]
    if mode == "vector" or (mode == "combined" and len(ids) < 3 and len(q) > 1):
        try:
            candidates = index.find(q)
        except OSError:
            # 시간 초과·연결 실패가 나도 기존 결과에 마지막 공개 범위 확인을 적용한다.
            pass

    # 의미 후보에만 연속 문구 일치를 요구하지 않는다. 두 경로 모두 원본 DB에서 다시 본다.
    blocked = blocked_user_ids(db, viewer.id)
    if ids:
        stmt = service._posts_stmt(viewer, blocked, q)
        allowed = stmt.where(Post.id.in_(ids), Post.deleted_at.is_(None))
        current = set(db.scalars(allowed.with_only_columns(Post.id)))
        ids = [pid for pid in ids if pid in current]
    if candidates:
        allowed = public_posts(viewer, blocked).where(
            Post.id.in_([pid for pid, _ in candidates]), Post.deleted_at.is_(None)
        )
        versions = set(db.execute(allowed.with_only_columns(Post.id, Post.version)))
        ids.extend(pid for pid, v in candidates if (pid, v) in versions and pid not in ids)
    return ids[:10]


class Evidence(NamedTuple):
    shown_ms: int
    clicks: tuple[tuple[int, int | None], ...] = ()


def labels(fact, page, evidence):
    """목록·버전까지 연결한 표본만 채점한다. search.served v1 단독으로는 점수가 없다."""
    ids, versions = page.get("post_ids"), page.get("versions")
    if not (
        ids
        and versions
        and len(set(ids)) == len(ids) == len(versions)
        and fact.get("is_final")
        and fact.get("click_count")
        and fact.get("keyword_id")
        and page.get("search_id")
        and fact.get("search_id") == page["search_id"]
        and page.get("result_set_id")
        and page.get("first_position")
    ):
        return {}
    samples = {}
    for rank, (pid, version) in enumerate(zip(ids, versions, strict=True), page["first_position"]):
        key = (fact["search_id"], page["result_set_id"], pid, version, rank)
        if version and key in evidence:
            samples[rank] = ((fact["search_id"], fact["keyword_id"], pid, version), evidence[key])
    result, clicked = {}, []
    for rank, (pair, seen) in samples.items():
        for at, duration in seen.clicks:
            if 0 <= seen.shown_ms <= at < 600_000 and duration is not None and duration >= 0:
                clicked.append((rank, at))
                result[pair] = max(result.get(pair, 0), 2 if duration >= 15_000 else 1)
    for rank, (pair, seen) in samples.items():
        if not seen.clicks and any(rank < pos and 0 <= seen.shown_ms < at for pos, at in clicked):
            result[pair] = 0
    return result
