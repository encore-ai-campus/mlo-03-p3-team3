"""사전 변경 시 같은 공개 후보·오교정 반례로 비교한다. 수동 실행 전용."""

from statistics import median
from time import perf_counter

from tests.search.test_corrections import suggest
from tmi_sns.core.config import settings

CASES = {
    "캠핑욤품": "캠핑용품",
    "벚꽃축재": "벚꽃축제",
    "겨울캠핑": "겨울 캠핑",
    "카페추전": "카페 추천",
    "주말나들이": "주말 나들이",
    "핸드폰": "휴대폰",
    "노트북 컴퓨터": "노트북",
    "캠핑용품": None,
    "눈": None,
    "배": None,
    "핸드폰 케이스": None,
    "주말나": None,
    "강아지와 산책": None,
}


def test_compare_versions(client, seed, monkeypatch):
    monkeypatch.setattr("tmi_sns.modules.search.router.SEARCH_LIMIT", 1000)
    for word in CASES.values():
        if word:
            seed(word)
    outputs = []
    for version in ("v1", "v2", "v1"):
        monkeypatch.setattr(settings, "search_corrections_version", version)
        times = []
        for trial in range(6):
            result = {}
            for term in CASES:
                start = perf_counter()
                res = suggest(client, term)
                elapsed = (perf_counter() - start) * 1000
                assert res.status_code == 200
                if trial:
                    times.append(elapsed)
                words = res.json()["items"]
                result[term] = words[0]["word"] if words else None
        outputs.append(result)
        hits = sum(result[term] == target for term, target in CASES.items())
        wrong = sum(word is not None and CASES[term] != word for term, word in result.items())
        print(f"{version} correct={hits}/{len(CASES)} wrong={wrong} median_ms={median(times):.3f}")
    assert outputs[0] == outputs[2] and outputs[1] == CASES
