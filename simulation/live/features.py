"""지금 배포된 서비스에 있는 기능만 켠다. 서비스가 공개하는 API 목록(/openapi.json)을 보고 정한다.

아직 배포되지 않은 기능의 행동도 미리 넣어 둘 수 있다. 배포되면 다음 실행부터 스스로 켜진다.
새 행동을 더할 때는 KNOWN에 이름과 알아보는 방법을 적고, 그 행동을 하는 곳에서 이름이 있는지 본다.
config.json의 "off"에 이름을 적으면 배포돼 있어도 하지 않는다.
"""

from __future__ import annotations

from collections.abc import Callable

# 이름: API 목록의 (주소, 형식)을 보고 그 기능이 있는지
KNOWN: dict[str, Callable[[dict, dict], bool]] = {
    # 검색 결과를 누른 것과 탭·정렬을 바꾼 것
    "search_click": lambda paths, shapes: "SearchTracking" in shapes,
    # 추천 글의 관심 없음
    "not_interested": lambda paths, shapes: "/api/posts/{post_id}/hide" in paths,
    # 노출이 시작된 시각. 관심 없음과 같은 날 더했다. 옛 서버는 모르는 값이 든 기록을 버린다
    "started_at": lambda paths, shapes: "/api/posts/{post_id}/hide" in paths,
    # 검색창의 자동완성, 결과가 없을 때의 맞춤법 제안과 다른 검색어
    "autocomplete": lambda paths, shapes: "/api/search/autocomplete" in paths,
    "suggestions": lambda paths, shapes: (
        {"/api/search/corrections", "/api/search/reformulations"} <= paths.keys()
    ),
    # 홈 옆의 내 관심 태그
    "interest_tags": lambda paths, shapes: "/api/me/interest-tags" in paths,
    # 채팅의 물음표 공감
    "question": lambda paths, shapes: "question" in str(shapes.get("ReactionSet")),
}


def find(api: dict | None, off: list[str] = ()) -> list[str]:
    """켤 기능. 목록을 읽지 못했으면 아무것도 켜지 않는다."""
    if unknown := set(off) - KNOWN.keys():
        raise SystemExit(
            f"config.json의 off에 모르는 이름이 있습니다: {', '.join(sorted(unknown))}"
        )
    paths = (api or {}).get("paths") or {}
    shapes = ((api or {}).get("components") or {}).get("schemas") or {}
    return [name for name, has in KNOWN.items() if name not in off and has(paths, shapes)]
