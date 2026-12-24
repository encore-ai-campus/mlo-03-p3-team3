---
name: api-developer
description: "PRO_3 FastAPI 라우터, Pydantic 스키마, SQLAlchemy 모델과 Vue API 호출부를 함께 변경하고 검증할 때 사용한다."
---

# api-developer

1. services/<서비스>/backend/tmi_<서비스>/main.py에서 라우터 등록을 추적하고 해당 백엔드 패키지의 modules/<기능>/의 router.py, schemas.py, service.py, models.py 중 관련 파일만 수정한다. 세션은 해당 백엔드 패키지의 db/session.py의 get_db를 사용한다.
2. git grep -n -F 로 기존 URL, 함수 이름과 호출자를 찾는다. frontend/src/api, 연결된 화면, tests/backend/tests, docs와 열린 PR에 미치는 영향을 정리한다. URL과 JS 모듈 import 경로를 구분한다.
3. 경로 변경 시 POST와 하위 PATCH·DELETE, 기존 클라이언트 지원 여부, /api/health 보존을 확인한다. DB 변경은 team-db-migration 절차를 병행한다.
4. 저장소 루트에서 python scripts/verify.py backend를 실행한다. 새 테스트는 tests/backend/tests/<모듈>/에 둔다. 테스트 conftest.py의 SQLite fixture와 의존성 대체를 사용한다. 성공, 404, 422, DB 미설정 503, 권한과 기능 플래그를 해당하는 범위에서 점검한다.
5. OpenAPI 경로와 실제 응답을 비교한다. Vue 연동이 바뀌면 frontend에서 npm run build를 실행한다. 구·신 경로, 영향받는 화면, 테스트 수와 남은 호환성 위험을 보고한다.
