"""#460. 합성 글만 사용하는 검색 분석기 비교. 별도 시험 노드가 있어야 실측한다."""

import json
import os
from contextlib import contextmanager
from datetime import datetime
from math import ceil
from pathlib import Path
from time import perf_counter
from uuid import uuid4

import httpx2
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from tmi_sns.modules.accounts.models import User
from tmi_sns.modules.posts.models import Post
from tmi_sns.modules.search import service

V2 = Path(__file__).resolve().parents[4] / "infra/elasticsearch/mappings/posts-v2.json"
URL = "http://127.0.0.1:19260/"
MODES = ("bigram", "nori", "combined")
# 색인 시점에는 모두 공개된 상태다. 91~94번에는 검색 직전 변경 사항을 적용한다.
DOCS = {
    1: ("자전거도로 안내", "주말 나들이"),
    2: ("자전거 도로 정비", "출퇴근"),
    3: ("동네 도서관", "책 추천"),
    4: ("모임 후기", "TMI 카페에서 만났다"),
    5: ("길고양이", "집사 일기"),
    6: ("고양", "양이 많다"),  # 제목과 본문이 합쳐져 '고양이'에 걸리면 안 된다.
    7: ("가을 소풍", "공원 산책"),
    8: ("주말나들이", "기차 여행"),
    91: ("길고양이", "차단"),
    92: ("길고양이", "숨김"),
    93: ("길고양이", "삭제"),
    94: ("길고양이", "수정"),
}
# (사용자가 찾으려는 글, 지금 API의 연속 부분 일치 계약). 한 글자는 SQL만 검증한다.
CASES = {
    "자전거 도로": ({1, 2}, {2}),
    "자전거도로": ({1, 2}, {1}),
    "주말 나들이": ({1, 8}, {1}),
    "도서관에서": ({3}, set()),
    "도서관": ({3}, {3}),
    "거도": ({1}, {1}),
    "고양이": ({5}, {5}),
    "TMI 카페": ({4}, {4}),
    "공원산책": ({7}, set()),
    "빙하": (set(), set()),
    "고": ({5, 6}, {5, 6}),
}


@pytest.fixture
def sample(engine, auth_client, other_client):
    assert auth_client.put("/api/users/tester2/block").is_success
    with Session(engine) as db:
        viewer = db.scalar(select(User).where(User.handle == "tester1"))
        other = db.scalar(select(User).where(User.handle == "tester2"))
        documents = seed_documents(db, viewer, other)
        db.commit()
        yield db, viewer, documents


def seed_documents(db, viewer, other):
    documents = {}
    for pid, (title, content) in DOCS.items():
        author = other if pid == 91 else viewer
        documents[pid] = dict(
            post_id=pid,
            title=title,
            content=content,
            author_id=author.id,
            status="active",
            created_at="2026-01-01T00:00:00Z",
        )
        db.add(
            Post(
                id=pid,
                title="바뀐 제목" if pid == 94 else title,
                content=content,
                author_id=author.id,
                created_at=datetime(2026, 1, 1),
                status={92: "hidden", 93: "deleted"}.get(pid, "active"),
            )
        )
    return documents


def mapping(mode):
    body = json.loads(V2.read_text(encoding="utf-8"))
    if mode == "bigram":
        return body
    analysis = body["settings"]["analysis"]
    analysis["tokenizer"]["ko"] = {"type": "nori_tokenizer", "decompound_mode": "discard"}
    analysis["analyzer"]["ko"] = {
        "type": "custom",
        "tokenizer": "ko",
        "filter": ["nori_part_of_speech", "lowercase"],
    }
    for field in ("title", "content"):
        spec = body["mappings"]["properties"][field]
        if mode == "combined":
            spec["fields"] = {"ko": {**spec, "analyzer": "ko"}}
        else:
            spec["analyzer"] = "ko"
    return body


def require_lab(client):
    info = client.get("/").raise_for_status().json()
    if (
        info.get("cluster_name") != "tmi-lab-460"
        or info["version"]["number"] not in {"8.17.10", "9.6.0"}
        or client.head("/tmi-posts").status_code != 404
    ):
        raise RuntimeError("운영 별칭이 없는 시험 전용 ES 8.17.10 또는 9.6.0이 필요합니다.")
    print("ES", info["version"]["number"])
    nodes = client.get("/_nodes/plugins").raise_for_status().json()["nodes"]
    if len(nodes) != 1 or not any(
        p["name"] == "analysis-nori" for p in next(iter(nodes.values()))["plugins"]
    ):
        raise RuntimeError("analysis-nori를 설치한 단일 노드가 필요합니다.")


@contextmanager
def lab_indices(client, documents):
    require_lab(client)
    lines = []
    for pid, source in documents.items():
        lines.extend(
            [json.dumps({"create": {"_id": str(pid)}}), json.dumps(source, ensure_ascii=False)]
        )
    payload = ("\n".join(lines) + "\n").encode()
    created = {}
    try:
        for mode in MODES:
            name = f"tmi-lab-460-{mode}-{uuid4().hex}"
            result = client.put(name, json=mapping(mode)).raise_for_status().json()
            assert result["acknowledged"] and result["index"] == name
            created[mode] = name
            start = perf_counter()
            bulk = (
                client.post(
                    f"{name}/_bulk?refresh=true",
                    content=payload,
                    headers={"Content-Type": "application/x-ndjson"},
                )
                .raise_for_status()
                .json()
            )
            load_ms = (perf_counter() - start) * 1000
            assert not bulk["errors"] and len(bulk["items"]) == len(documents)
            stats = client.get(f"{name}/_stats/docs,store").raise_for_status().json()
            primary = stats["indices"][name]["primaries"]
            assert primary["docs"]["count"] == len(documents)
            print(mode, f"load_ms={load_ms:.2f}", "bytes=", primary["store"]["size_in_bytes"])
        yield created
    finally:
        for name in created.values():
            client.delete(name).raise_for_status()


class Probe:
    """운영 쿼리의 검색 필드만 확장하고 원래 후보와 SQL 검증 결과를 구분한다."""

    def __init__(self, client, name, mode):
        self.client = client
        self.name = name
        self.mode = mode
        self.response = None

    def post(self, path, *, json):
        assert path == "_search" and self.response is None
        if self.mode == "combined":
            clauses = json["query"]["bool"]["filter"][1]["bool"]["should"]
            for clause in clauses.copy():
                [(field, match)] = clause["match_phrase"].items()
                clauses.append({"match_phrase": {f"{field}.ko": match}})
        self.response = self.client.post(f"{self.name}/{path}", json=json)
        return self.response


def test_reference_and_one_character(sample):
    db, viewer, _ = sample
    for term, (_, expected) in CASES.items():
        es = Probe(None, None, "bigram") if len(term) == 1 else None
        result, _, _ = service.search(db, term, "posts", viewer, 20, None, es=es)
        assert [p.id for p in result.items] == sorted(expected, reverse=True)


@pytest.mark.parametrize("cluster,alias", [("other", False), ("tmi-lab-460", True)])
def test_guard_rejects_unsafe_target(cluster, alias):
    def other(request):
        if request.method == "HEAD":
            assert request.url.path == "/tmi-posts"
            return httpx2.Response(200 if alias else 404)
        assert request.method == "GET" and request.url.path == "/"
        return httpx2.Response(200, json={"cluster_name": cluster, "version": {"number": "9.6.0"}})

    with httpx2.Client(base_url=URL, transport=httpx2.MockTransport(other)) as client:
        with pytest.raises(RuntimeError, match="전용"), lab_indices(client, {}):
            pytest.fail("공유 클러스터에 접근했습니다.")


def test_combined_mapping_preserves_original_fields():
    base = mapping("bigram")
    combined = mapping("combined")
    for field in ("title", "content"):
        original = base["mappings"]["properties"][field]
        spec = combined["mappings"]["properties"][field]
        extra = spec.pop("fields")
        assert spec == original
        assert extra == {"ko": {**original, "analyzer": "ko"}}
    assert combined["mappings"] == base["mappings"]


def quality(results):
    tp = sum(len(ids & CASES[term][0]) for term, ids in results.items())
    relevant = sum(len(CASES[term][0]) for term in results)
    returned = sum(map(len, results.values()))
    empty = sum(not ids for ids in results.values())
    return f"precision={tp}/{returned} recall={tp}/{relevant} empty={empty}/{len(results)}"


def p95(samples):
    return round(sorted(samples)[ceil(0.95 * len(samples)) - 1], 2)


@pytest.mark.skipif(os.getenv("TMI_LAB_460") != "1", reason="격리 ES와 Nori 필요")
def test_live_analyzers(sample):
    db, viewer, documents = sample
    with (
        httpx2.Client(base_url=URL, trust_env=False, timeout=30) as client,
        lab_indices(client, documents) as indices,
    ):
        results = {mode: {} for mode in MODES}
        times = {mode: [] for mode in MODES}
        es_times = {mode: [] for mode in MODES}
        for trial in range(11):
            offset = trial % len(MODES)
            for term, (_, expected) in CASES.items():
                if len(term) == 1:
                    continue
                for mode in MODES[offset:] + MODES[:offset]:
                    probe = Probe(client, indices[mode], mode)
                    start = perf_counter()
                    response, _, _ = service.search(db, term, "posts", viewer, 20, None, es=probe)
                    elapsed = (perf_counter() - start) * 1000
                    candidates = {int(x["_id"]) for x in probe.response.json()["hits"]["hits"]}
                    visible = {p.id for p in response.items}
                    assert 91 not in candidates and visible == candidates & expected
                    if mode != "nori":
                        assert visible == expected
                    if trial == 0:
                        results[mode][term] = (candidates, visible)
                        print(mode, term, sorted(candidates), "→", sorted(visible))
                    else:
                        assert results[mode][term] == (candidates, visible)
                        times[mode].append(elapsed)
                        es_times[mode].append(probe.response.elapsed.total_seconds() * 1000)
        for mode, pairs in results.items():
            print(mode, "후보", quality({term: pair[0] for term, pair in pairs.items()}))
            print(mode, "응답", quality({term: pair[1] for term, pair in pairs.items()}))
            print(mode, "ES p95(ms)", p95(es_times[mode]), "서비스 p95(ms)", p95(times[mode]))
        assert results["bigram"]["고양이"] == ({5, 92, 93, 94}, {5})
        assert results["combined"]["도서관에서"] == ({3}, set())
