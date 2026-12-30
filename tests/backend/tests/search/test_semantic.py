"""#464. 외부 모델과 운영 데이터가 필요 없는 합성 자료 실험."""

import json
from datetime import datetime
from math import ceil, log2
from statistics import mean
from time import perf_counter

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.search.semantic_lab import CARD, Evidence, Index, labels, retrieve
from tmi_sns.modules.accounts.models import User
from tmi_sns.modules.posts.models import Post
from tmi_sns.modules.search import service
from tmi_sns.modules.social.models import Block

# #460의 복합어·부분 일치·한 글자와 #461의 제목·본문 일치에 동의어와 다의어를 더했다.
DOCS = {
    1: ("자전거도로 안내", "주말 나들이"),
    2: ("자전거 도로 정비", "출퇴근"),
    3: ("동네 도서관", "책 추천"),
    4: ("모임 후기", "TMI 카페에서 만났다"),
    5: ("길고양이", "집사 일기"),
    6: ("고양", "양이 많다"),
    7: ("가을 소풍", "공원 산책"),
    8: ("주말나들이", "기차 여행"),
    9: ("혼밥 레시피", "한끼 반찬"),
    10: ("점심", "도시락 요리"),
    11: ("일상", "오늘 점심 이야기"),
    12: ("사과", "늦어서 미안해요"),
    13: ("과일 보관", "냉장 보관"),
}
# 각 질의로 전 문서를 판정했다. 직접 관련 2, 부분 관련 1, 나머지 0. 클릭과 분리한다.
CASES = {
    "자취 요리": {9: 2, 10: 1},
    "혼밥 레시피": {9: 2, 10: 1},
    "자전거 도로": {1: 2, 2: 2},
    "주말 나들이": {1: 2, 8: 2, 7: 1},
    "도서관": {3: 2},
    "거도": {1: 2},
    "TMI 카페": {4: 2},
    "점심": {10: 2, 11: 1},
    "사과": {12: 2},  # 사과문을 읽으려는 의도
    "고": {5: 2, 6: 2},
    "빙하": {},
}
MODES = ("popular", "vector", "combined")


@pytest.fixture
def lab(engine, auth_client, other_client, monkeypatch):
    now = datetime(2026, 12, 1)
    monkeypatch.setattr(service, "utcnow", lambda: now)
    with Session(engine) as db:
        viewer, other = db.scalars(select(User).order_by(User.id)).unique()
        posts = [
            Post(id=pid, title=title, content=body, author_id=viewer.id, created_at=now)
            for pid, (title, body) in DOCS.items()
        ]
        db.add_all(posts)
        db.flush()
        index = Index()
        started = perf_counter()
        for post in posts:
            index.update(post, 1)
        build_ms = (perf_counter() - started) * 1000
        yield db, viewer, other, index, build_ms


def test_search_access_reindex_and_late_replays(lab):
    db, viewer, other, index, _ = lab
    post = db.get(Post, 9)

    def found():
        return 9 in retrieve(db, viewer, "자취 요리", "combined", index)

    assert found()
    post.author_id = other.id
    for source, target in [(viewer, other), (other, viewer)]:
        block = Block(blocker_id=source.id, blocked_id=target.id)
        db.add(block)
        assert not found()
        db.delete(block)
        assert found()
    for status in ("hidden", "ad", "deleted"):
        post.status = status
        assert not found()
    index.update(post, 3)
    assert 9 not in index.documents
    post.status = "active"
    index.update(post, 2)
    assert not found()
    index.update(post, 4)
    assert found()
    post.version += 1
    post.title, post.content = "동네 도서관", "책 추천"
    assert 9 not in retrieve(db, viewer, "혼밥 레시피", "vector", index)
    index.update(post, 5)
    assert not found()
    assert 9 in retrieve(db, viewer, "도서관", "vector", index)


def test_only_masked_public_chunks(lab):
    db, _, _, index, _ = lab
    post = db.get(Post, 9)
    post.title = "문의 sample@example.com @별명"
    post.content = "서울특별시 가상구 예시로 123 010-1234-5678 " + "혼밥 레시피 " * 8
    index.update(post, 2)
    first = index.documents[9]
    assert len(first.vectors) > 1
    for value in ("sample", "별명", "가상구", "010-1234-5678", "혼밥"):
        assert value not in str(first.vectors)
    index.update(post, 2)
    assert index.documents[9] == first
    post.title = ""
    post.content = "혼밥 레시피 " * 8
    post.version += 1
    index.update(post, 3)
    assert index.documents[9].digest != first.digest
    assert index.documents[9].vectors == first.vectors


def test_keyword_order_and_timeout(lab, monkeypatch):
    db, viewer, _, index, _ = lab

    def failed(_query):
        raise TimeoutError

    monkeypatch.setattr(index, "find", failed)
    for q in CASES:
        expected = service.search(db, q, "posts", viewer, 10, None, "popular")[2]["post_ids"]
        assert retrieve(db, viewer, q, "combined", index) == expected


def test_skip_vector_when_enough_and_recheck_after_slow_lookup(lab, monkeypatch):
    db, viewer, _, index, _ = lab
    post = db.get(Post, 3)
    post.title = "점심 메뉴"

    def unexpected(_):
        pytest.fail("인기순 세 건이면 벡터를 조회하지 않는다.")

    monkeypatch.setattr(index, "find", unexpected)
    assert len(retrieve(db, viewer, "점심", "combined", index)) == 3

    def timeout_after_change(_):
        db.get(Post, 9).status = "hidden"
        raise TimeoutError

    monkeypatch.setattr(index, "find", timeout_after_change)
    assert not retrieve(db, viewer, "혼밥 레시피", "combined", index)


def test_served_is_not_an_impression_or_an_implicit_negative():
    fact = dict(search_id="s", keyword_id=100, is_final=True, click_count=3)
    served = dict(
        search_id="s",
        result_set_id="r",
        first_position=1,
        post_ids=[3, 1, 2, 5, 8],
        versions=[1] * 5,
    )
    # (검색, 목록, 글, 버전, 순위)별 합성 노출 시각과 (클릭 시각, 보인 시간)들. 단위 ms.
    evidence = {
        ("s", "r", 3, 1, 1): Evidence(100),
        ("s", "r", 1, 1, 2): Evidence(7000),
        ("s", "r", 2, 1, 3): Evidence(200, ((300, 8000), (4000, 8000))),
        ("s", "r", 5, 1, 4): Evidence(200, ((6000, 15000),)),
        ("s", "another", 8, 1, 5): Evidence(100, ((500, 16000),)),
    }
    assert labels(fact, served, evidence) == {
        ("s", 100, 3, 1): 0,
        ("s", 100, 2, 1): 1,
        ("s", 100, 5, 1): 2,
    }
    assert not labels(fact, {}, evidence)
    assert not labels(fact, served | {"versions": [2] * 5}, evidence)
    assert not labels(fact, served, {key: Evidence(0, ((25, None),)) for key in evidence})
    assert not labels(fact, served, {key: Evidence(0, ((600_000, 15_000),)) for key in evidence})
    assert not labels(fact, served, {})
    assert not labels(fact | {"is_final": False}, served, evidence)
    assert not labels(fact | {"click_count": 0}, served, evidence)
    assert not labels(fact, served | {"result_set_id": None}, evidence)
    assert not labels(fact, served | {"versions": [None] * 5}, evidence)
    assert not labels(fact, served | {"search_id": "unrelated"}, evidence)
    assert not labels(fact, served, {key: Evidence(1) for key in evidence})


def metrics(ids, grades):
    def dcg(scores):
        return sum((2**score - 1) / log2(rank + 1) for rank, score in enumerate(scores[:10], 1))

    hits = [rank for rank, pid in enumerate(ids, 1) if pid in grades]
    return (
        dcg([grades.get(pid, 0) for pid in ids]) / dcg(sorted(grades.values(), reverse=True)),
        1 / hits[0] if hits else 0,
        len(hits) / 10,
        len(hits) / len(grades),
    )


def test_compare_semantic(lab):
    db, viewer, _, index, build_ms = lab
    size = len(json.dumps(vars(index), separators=(",", ":")).encode())
    vector_count = sum(len(d.vectors) for d in index.documents.values())
    print(f"documents={len(index.documents)} vectors={vector_count}")
    print(CARD, f"index_bytes={size} build_ms={build_ms:.3f}")
    rows = {mode: {} for mode in MODES}
    elapsed = {mode: [] for mode in MODES}
    for repeat in range(10):  # 예열 1회, 측정 9회. 세 방식의 순서를 회전한다.
        start = repeat % len(MODES)
        for number, q in enumerate(CASES, 1):
            for mode in MODES[start:] + MODES[:start]:
                before = perf_counter()
                ids = retrieve(db, viewer, q, mode, index)
                ms = 1000 * (perf_counter() - before)
                if repeat:
                    elapsed[mode].append(ms)
                    assert ids == rows[mode][q]
                else:
                    assert len(set(ids)) == len(ids) <= 10
                    rows[mode][q] = ids
            if not repeat:
                print(number, *(rows[mode][q] for mode in MODES))

    assert rows["popular"]["자취 요리"] == []
    assert rows["combined"]["자취 요리"][0] == 9
    assert rows["combined"]["고"] == rows["popular"]["고"]
    assert rows["combined"]["사과"] == [12, 13]
    assert rows["combined"]["점심"][:2] == rows["popular"]["점심"]
    assert rows["vector"]["거도"] == []
    assert rows["combined"]["빙하"] == []
    for mode, results in rows.items():
        scores = [metrics(ids, CASES[q]) for q, ids in results.items() if CASES[q]]
        summary = [round(mean(column), 4) for column in zip(*scores, strict=True)]
        times = sorted(elapsed[mode])
        empty = sum(not ids for ids in results.values())
        print(mode, summary, f"empty={empty}", f"p95_ms={times[ceil(0.95 * len(times)) - 1]:.3f}")
