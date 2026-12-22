"""검색어 목록 불러오기.

운영 DB 게시물에서 뽑은 검색어 파일(QUERIES_FILE, 기본 queries_import.json)이 있으면 그 분류를 쓴다.
이 파일은 수집 데이터에서 나온 단어라 저장소에 넣지 않는다(.gitignore). 형식:

  {"common": [...], "mid": [...], "rare": [...], "tag": [...], "user": [...], "none": [...]}

  - common: 결과가 많은 단어, mid: 중간, rare: 드문 단어, tag: 해시태그, user: 사용자 핸들 일부,
    none: 결과가 없는 문자열

파일이 없으면 페르소나 검색어(plan_day.py)로 같은 분류를 흉내 낸다.
"""

import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "personas"))
from plan_day import COMMON_TERMS, SEARCH_TERMS  # noqa: E402

CATEGORY_WEIGHTS = {"common": 35, "mid": 25, "rare": 15, "tag": 10, "user": 10, "none": 5}
SCOPE_WEIGHTS = {"all": 60, "posts": 25, "users": 10, "tags": 5}
QUERIES_FILE = Path(os.getenv("QUERIES_FILE", HERE / "queries_import.json"))


def load_queries() -> dict[str, list[str]]:
    if QUERIES_FILE.exists():
        return json.loads(QUERIES_FILE.read_text(encoding="utf-8"))
    cluster_terms = [t for terms in SEARCH_TERMS.values() for t in terms]
    return {
        "common": list(COMMON_TERMS),
        "mid": cluster_terms,
        "rare": [f"{a} {b}" for a, b in zip(cluster_terms, reversed(cluster_terms), strict=True)],
        "tag": [t.replace(" ", "") for t in cluster_terms],
        "user": ["load1", "load2", "load3", "load4", "load5"],
        "none": [f"zqxv{n}kj" for n in range(20)],
    }
