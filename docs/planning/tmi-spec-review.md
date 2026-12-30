# TMI 기획서 v0.3 검토와 개발 도구 결정

이 문서는 v0.3에서 v0.4로 변경할 때 검토한 대안과 도구 선택 근거를 보존합니다. 현재 기획 범위는 [TMI 기획서 v0.6](tmi-service-spec.md), 검사 방법은 [공통 개발 규칙](../development-guide.md#검사와-ci), 배포 범위는 [Jenkins 배포 가이드](../../infra/jenkins/README.md)를 확인하세요.

검토일 2026-12-18 · 대상 [TMI 서비스 기획서](tmi-service-spec.md) v0.3 → v0.4 · 기준 브랜치 `develop`(main의 12/18 회의록 반영 후)

## 1. v0.3 검토 결과

| 구분 | 내용 | v0.4 처리 |
|---|---|---|
| 회의 결정과 충돌 | 12/18 회의는 ‘비방·욕설 대응은 3차 개발’로 정했는데 M02·M07·U18 기초 탐지·경고가 P0다 | §9 확정 사항에 올림. 회의에서 결정 필요 |
| 기호 충돌 | 역할 기호 A~E와 관제 메뉴 ID A01~A06이 겹쳐 ‘A 담당’이 모호하다 | 역할을 서비스 이름·코드(`account` 등)로 바꿈 |
| API 계약 없음 | v0.2에 있던 경로·공통 규칙이 v0.3에서 빠졌다 | §5.5 추가. 관제·이벤트·이의제기 경로 보완 |
| 표준 경로 | `/api/posts1`은 Jenkins 배포 확인용으로 바꾼 경로 | 코드·테스트·문서를 `/api/posts`로 되돌리고 §5.5·§9에 반영 |
| 아키텍처 표기 | §5.1 주석이 실제 코드(HAProxy `/api` 경유)를 언급하지 않았다 | 현재 상태와 문서 간 차이를 명시 |
| 용어 | ‘MariaDB 사업 DB’ | ‘업무 DB’로 수정 |
| 배포 방식 | I07에 ‘블루/그린 또는 라운드로빈’만 있고 CI·CD 구분이 없다 | §7.2 개발·배포 파이프라인 추가 |
| 일정 위험 | P0에 사용자 SNS 전체 + Kafka→Spark + 관제 + 시스템 관제가 모두 있다. 5명 기준으로 무겁다 | 그대로 두고 §9 ‘P0 범위 확정’에서 결정. 줄일 후보: 검색 관심도 비교, I04 세부, O06, C08 자동 갱신 |
| 열린 PR | PR #5는 오래된 develop 기준이라 병합하면 스킬팩·테스트·문서가 삭제된다 | §9에 재작성 여부 결정으로 올림 |

§4.5 지표 정의와 §4.6 트렌드 규칙은 v0.2 검토에서 계산을 확인한 산식과 같다.

## 2. CI: GitHub Actions를 쓰는가

**결론: 쓴다. CI는 GitHub Actions, CD(무중단 배포)는 Jenkins로 나눈다.**

| 확인 항목 | 결과(2026-12-18) |
|---|---|
| 저장소 워크플로 | 0개(`.github/` 없음) → 이번 변경에서 `ci.yml` 추가 |
| 브랜치 보호·필수 검사 | develop·main 모두 미설정(API 404) |
| Jenkinsfile | 저장소에 없음. Job 정의는 Jenkins 서버(`mlo-03/backend`, `mlo-03/frontend`)에 있음 |
| 배포 트리거 | `develop → main` PR 병합 + `deploy:` 라벨(개발 가이드) |

근거
1. Jenkins는 main 병합 뒤에만 돈다. develop에 들어가는 기능 PR을 검사하는 장치가 지금은 없다.
2. AGENTS.md는 ‘관련 테스트 통과 후 승인 0명으로 develop 머지’를 허용한다. 사람이 승인하지 않는 만큼 GitHub이 직접 확인하는 필수 검사가 필요하다.
3. PR 화면에 결과가 바로 보이고, Jenkins 서버 자원·권한을 PR 검사에 쓰지 않는다.
4. 같은 검사를 Jenkins에서 반복하지 않는다. Jenkins는 빌드 산출물 전송, Blue/Green 전환, 헬스 체크에 집중한다.

남은 작업: 저장소 관리자가 브랜치 보호에서 `backend`·`frontend`·`repo` 작업을 필수 검사로 지정해야 머지 차단이 실제로 동작한다.

## 3. 린트·테스트 도구 검토

| 영역 | 선택 | 고려한 대안 | 선택 이유 |
|---|---|---|---|
| Python 린트·포맷 | **ruff** 0.17.8 (`check` + `format`) | flake8 + black + isort | 도구 하나로 세 가지를 대신하고 빠르다. 설정은 각 백엔드와 `tests/backend/`의 `pyproject.toml` |
| Python 테스트 | **pytest** 9.2.0(기존) | — | 기존 SQLite fixture 유지. 테스트 0건이면 종료 코드 5로 실패해 ‘0건 통과’가 생기지 않는다 |
| Python 타입 검사 | 도입 보류 | mypy, pyright | 코드가 작고 팀 학습 비용이 크다. 모듈이 늘면 재검토 |
| JS·Vue 린트 | **ESLint** 10 + eslint-plugin-vue(`flat/essential`) | `flat/recommended` | recommended는 줄바꿈·속성 배치 같은 서식 경고가 기존 코드에서 28건 나왔다. essential은 오류성 규칙만 켜고 `vue/no-v-html`을 오류로 추가했다 |
| JS 포맷 | 도입 보류 | Prettier | 서식 논쟁을 줄이려면 유용하지만 지금 강제하면 기존 파일 전체가 바뀐다. 팀이 원하면 별도 PR |
| 프론트 테스트 | **Vitest** 5 | Jest | Vite 설정을 그대로 쓴다. 컴포넌트 테스트가 필요해지면 `@vue/test-utils`·`jsdom` 추가 |
| 빌드 | `vite build`(기존) | — | 배포 산출물과 같은 명령 |
| 저장소 | `scripts/verify_team_skills.py`, `git diff --check` | — | 스킬팩 구조와 공백 오류 |

개발 도구는 서비스별 `backend/requirements-dev.txt`에 두고 서버 배포용 `requirements.txt`는 바꾸지 않았다. Jenkins가 설치하는 패키지가 늘지 않는다.

## 4. 팀 스킬팩 8종 점검

`python scripts/verify_team_skills.py` → `PASS: 8 skill headers, bodies, guide entries and 2 licenses`. `C:\PRO_3\team-skill-pack`과 저장소 `.agents/skills`는 줄바꿈(CRLF/LF)만 다르고 내용이 같다.

| 스킬 | 새 구조와의 정합성 | 이번 변경 |
|---|---|---|
| api-developer | 검증이 pytest뿐 | ruff 검사 추가 |
| frontend-design | 검증이 build뿐 | `npm run lint`·`npm test` 추가 |
| team-git-workflow | 로컬 테스트만 언급 | `scripts/verify.py`와 PR의 CI 결과 확인 추가 |
| team-jenkins | Jenkins를 배포 판단 근거로만 사용 | CI(Actions) 결과와 배포(Jenkins) 결과를 구분하도록 추가 |
| team-db-migration | Blue/Green 호환 순서가 이미 있음 | 변경 없음 |
| security-review | 변경 없음 | — |
| repo-architecture | ‘빈 디렉터리만으로 Kafka 운영이라 쓰지 않음’ 규칙이 이번 세분화(빈 디렉터리 추가)와 잘 맞음 | 변경 없음 |
| team-incident | 변경 없음 | — |

서비스별로 주로 쓰는 스킬은 [서비스 분담 §5](../team/service-roles.md#5-서비스별-주요-스킬)에 있다.

## 5. 검증 체크리스트

### 이번 PR에서 확인

- [x] `/api/posts1` → `/api/posts`: 라우터·테스트·Vue 호출부·문서
- [x] 백엔드 ruff check·format, pytest 12건
- [x] 프론트 ESLint 0건, Vitest 2건, `vite build`
- [x] 스킬팩 검증
- [ ] GitHub Actions 첫 실행 결과(PR에서 확인)
- [ ] main 배포 후 Jenkins 두 Job의 SHA·Blue/Green 전환·`/api/health`·`POST /api/posts` 화면 동작 확인

### 팀 결정

- [ ] 비방·욕설 탐지 단계(P0 규칙 기반 vs 3차)
- [ ] P0 범위와 마감일
- [ ] API 접속 구조(HAProxy 경유 vs 직접 접속)와 인증 공유 방식
- [ ] PR #5 처리
- [ ] 브랜치 보호 필수 검사 지정
- [ ] Prettier·타입 검사 도입 여부
