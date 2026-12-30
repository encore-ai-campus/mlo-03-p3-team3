# TMI 백엔드 API 명세서 초안: 공통 규칙 (v0.3)

세 앱의 API를 호출할 때는 실행 중인 앱의 FastAPI 문서에서 요청 필드와 응답 형식을 확인하세요. 이 문서는 서비스가 공유하는 표기와 설계 결정, 미구현 계약을 설명합니다.

## 서비스별 OpenAPI

[로컬 Compose](../../infra/local/README.md)의 기본 포트를 사용합니다. 브라우저에서 `/docs`를 열거나 도구에서 `/openapi.json`을 읽으세요. 앱을 개별 실행할 때는 서비스 README에 나온 포트로 바꾸세요.

| 앱 | 주요 경로 | FastAPI 문서 | OpenAPI JSON |
| --- | --- | --- | --- |
| [SNS](../../services/sns/README.md) | `/api/feed`, `/api/posts`, `/api/rooms` 등 | [18000/docs](http://localhost:18000/docs) | [SNS 스키마](http://localhost:18000/openapi.json) |
| [관리자](../../services/admin/README.md) | `/api/admin/*`의 관제, 통계, 광고 관리 | [18001/docs](http://localhost:18001/docs) | [관리자 스키마](http://localhost:18001/openapi.json) |
| [광고주](../../services/advertiser/README.md) | `/api/advertiser/*`의 본인 캠페인, 성과, 청구 | [18002/docs](http://localhost:18002/docs) | [광고주 스키마](http://localhost:18002/openapi.json) |

예를 들어 광고주는 캠페인 심사를 요청하고 관리자는 별도 앱에서 심사합니다. 호출할 앱에서 로그인하고 해당 앱의 세션을 사용하세요. 역할별 접근 범위와 상태 전이는 각 서비스의 라우터와 처리 로직을 함께 확인하세요.

## 설계 범위와 변경 이력

아래의 버전과 우선순위는 설계 당시 기준입니다. 실제 지원 여부는 위 앱별 명세를 따르세요.

> 상태: **초안**. 기획서 §5.5의 경로 제안을 요청·응답 단위로 구체화했습니다. 구현이 끝난 엔드포인트는 FastAPI `/docs`(OpenAPI)를 계약 원본으로 보고, 이 문서는 아직 구현하지 않은 계약과 화면 연결을 맡습니다.
> 근거: [기능 기획서 v0.6](../planning/tmi-service-spec.md) §3·§4·§5.5–5.8, [팀 가이드라인 §2](../team/guideline.md#2-api-계약-규칙), [확정 ERD v0.2](erd.md).
> 스택: FastAPI 0.168 · SQLAlchemy 2.1 · PyMySQL → MariaDB(InnoDB, utf8mb4).
>
> v0.2: 채용 공고 기반 추가 요구사항([근거](../planning/job-market-requirements.md))에 따라 광고, 실험, 트렌드 분석, 데이터 품질·지표 정의를 추가했습니다(v0.3에서 사용자·관리자 문서로 나뉨). 피드·검색 응답에 `ads`, 통계 응답에 `metric_version`·`quality_warning`이 붙습니다.
>
> v0.3: 엔드포인트를 [사용자 서비스 API](api-spec-user.md)와 [관리자 API](api-spec-admin.md) 두 문서로 나눴습니다. 이 문서에는 두 문서가 같이 따르는 표기·공통 규칙·공통 스키마와 결정 사항만 남겼습니다. §0–§2 번호는 그대로라서 다른 문서의 `API §1.4` 같은 참조는 바뀌지 않습니다.

## 문서 구성

| 문서 | 범위 | 맡는 사람(2026-12-18 팀 분담) |
|---|---|---|
| 이 문서(공통 규칙) | 표기, 인증·커서·오류·멱등성·빈도 제한, 공통 스키마, 결정 사항 | 모두 |
| [사용자 서비스 API](api-spec-user.md) | 계정·관계, 콘텐츠, 탐색·소통, 행동 이벤트 수집, 신고·이의제기, 광고 노출·실험 배정(P1), 트렌드 공개 조회, 헬스 체크 | 사용자 서비스 백엔드가 구현, 사용자 서비스 프론트가 호출 |
| [관리자 API](api-spec-admin.md) | `/api/admin/*` 전체: 통계, 운영(신고·탐지·조치·감사), 광고 관리, 실험 관리, 트렌드 분석, 데이터 품질 | 관리자 사이트 프론트·백엔드(후순위, W5 이후) |
| [확정 ERD v0.2](erd.md) | 테이블·제약·마이그레이션 | DB |

## 0. 표기

| 표기 | 뜻 |
|---|---|
| 인증 `-` | 로그인 없이 호출 가능 |
| 인증 `회원` | 로그인 필요(`Depends(get_current_user)`). 정지 회원은 읽기만 허용하고, 쓰기는 403 `ACCOUNT_SUSPENDED` |
| 인증 `운영자`·`분석가`·`광고관리자`·`관리자` | `Depends(require_role(...))`. 상위 역할이 하위 권한을 자동으로 갖지 않으므로 엔드포인트마다 허용 역할을 적습니다 |
| 상태 `구현` | develop에 있는 코드 |
| 상태 `P0`·`P1`·`P2` | 기획서 우선순위 |

## 1. 공통 규칙

### 1.1 기본

- 기본 경로는 `/api`입니다. 프론트엔드는 `/api`로 시작하는 상대 경로를 씁니다(AGENTS.md).
- 본문은 `application/json; charset=utf-8`이고, 필드 이름은 snake_case입니다.
- 시각은 ISO 8601 UTC(`2026-12-18T05:00:00Z`)입니다.
- ID는 정수입니다. 사용자는 경로에서 `handle`로 식별합니다.
- 응답 헤더 `X-Request-ID`: 영문·숫자·점·밑줄·하이픈으로 구성된 1~36자 값만 그대로 사용합니다. 누락되거나 형식이 다르면 서버가 새 값을 만듭니다. 이 값은 Loki 로그와 감사 로그(`admin_audit_logs.request_id`)를 잇는 데 씁니다.

### 1.2 인증 (제안, 결정 사항 Q-1)

- 로그인에 성공하면 서버가 무작위 토큰을 만들어 `Set-Cookie: tmi_session=<token>; HttpOnly; Secure; SameSite=Lax; Path=/api`로 내려 줍니다. DB(`user_sessions`)에는 SHA-256 해시만 저장합니다.
- DB 세션을 고른 이유: FastAPI 2대가 같은 MariaDB를 보므로 어느 서버로 가도 같은 결과가 나옵니다. 또 정지(R03)·로그아웃·비밀번호 변경 즉시 세션을 끊을 수 있습니다. JWT는 만료 전에 회수하기 어렵습니다.
- 상태를 바꾸는 요청(POST·PUT·PATCH·DELETE)은 `Origin` 헤더를 허용 목록과 비교합니다. 브라우저가 FastAPI에 직접 접속하는 구조(README)로 정하면 CORS와 쿠키 도메인 설정도 함께 정해야 합니다(Q-2).
- 세션 만료는 마지막 사용 후 14일(제안)입니다. 만료되면 401 `SESSION_EXPIRED`를 보냅니다.

### 1.3 목록·커서

```json
{ "items": [ ... ], "next_cursor": "eyJjIjoiMjAyNi0xMi0xOFQwNTowMDowMFoiLCJpIjoxMjN9" }
```

- 쿼리: `limit`(기본 20, 최대 50), `cursor`(앞 응답의 `next_cursor`).
- 커서는 서버가 만든 불투명 문자열입니다(base64url `{created_at, id}`). 정렬은 `(created_at DESC, id DESC)`입니다. 마지막 페이지에서는 `next_cursor: null`을 줍니다.
- 커서가 잘못되면 422 `INVALID_CURSOR`를 보냅니다.

### 1.4 오류

```json
{ "detail": "이미 사용 중인 핸들입니다.", "code": "HANDLE_TAKEN" }
```

| 코드 | 쓰는 경우 | 대표 `code` |
|---|---|---|
| 401 | 로그인 필요, 세션 만료 | `AUTH_REQUIRED`, `SESSION_EXPIRED`, `INVALID_CREDENTIALS` |
| 403 | 권한 없음, 정지 회원의 쓰기 | `FORBIDDEN`, `ACCOUNT_SUSPENDED` |
| 404 | 대상 없음, 볼 수 없는 대상(차단·숨김) | `NOT_FOUND` |
| 409 | 중복, 상태 충돌 | `EMAIL_TAKEN`, `HANDLE_TAKEN`, `DUPLICATE_REPORT`, `INVALID_STATE` |
| 422 | 입력 검증 실패. FastAPI 기본 형식(`detail` 배열)을 유지합니다 | `VALIDATION_ERROR` |
| 429 | 빈도 제한 초과. `Retry-After` 헤더를 붙입니다 | `RATE_LIMITED` |
| 503 | DB 등 의존 서비스 사용 불가(현재 코드 관례) | `SERVICE_UNAVAILABLE` |

스택 트레이스·SQL·내부 ID 조합은 응답에 넣지 않습니다.

### 1.5 멱등성

- 관계 켜기·끄기(좋아요·팔로우·차단·북마크)는 PUT·DELETE로 합니다. 같은 요청을 반복해도 결과가 같고, 이미 그 상태면 204를 보냅니다.
- 생성 요청 중 재시도로 중복될 수 있는 것(게시물, 채팅 메시지, 운영 조치)은 `Idempotency-Key` 헤더(UUID)를 받습니다. 같은 키가 다시 오면 처음 응답을 그대로 돌려줍니다. 게시물은 이 키를 `post.submit_requested` 이벤트의 `request_id`로도 씁니다(기획서 §4.5 게시 성공률).

### 1.6 빈도 제한 (초기 제안)

| 대상 | 기준 |
|---|---|
| 로그인 실패 | 계정·IP별 10분에 5회 |
| 게시물 작성 | 회원별 1분에 5건 |
| 댓글 작성 | 회원별 1분에 20건 |
| 신고 | 회원별 1시간에 20건 |
| 검색 | 회원·IP별 1분에 60회 |

빈도 제한은 남용을 막는 장치입니다. 이상 행동 탐지(N01–N07)와는 따로 동작합니다. FastAPI 2대가 같은 카운터를 보려면 저장소가 필요합니다(Q-3).

## 2. 공통 스키마

```jsonc
// UserSummary: 목록·작성자 표시용
{ "handle": "tmi_kim", "nickname": "김티엠아이", "avatar_url": "/media/a/12.webp" }

// PostSummary: 피드·검색·태그 목록
{
  "id": 101, "title": "오늘 점심", "excerpt": "본문 앞 120자…",
  "author": { /* UserSummary */ },
  "tags": ["점심", "맛집"], "thumbnail_url": null, "background_color": "#e8eeff",
  "like_count": 3, "comment_count": 1, "liked_by_me": false, "is_edited": false,
  "created_at": "2026-12-18T03:00:00Z", "updated_at": "2026-12-18T03:00:00Z"
}

// PostDetail = PostSummary − excerpt − thumbnail_url
//            + content, media[], bookmarked_by_me, is_mine, moderation_notice
// is_edited: 작성자 수정이 저장된 경우 true. 댓글·좋아요와 숨김·복원은 제외.
// moderation_notice: 작성자에게만, 숨김 상태일 때만
{ "action_id": 55, "action_type": "hide", "reason": "욕설·비방", "appealable": true }
```

## 3. 서비스별 담당 범위

개발 단위(기능 ID)와 마이그레이션 순서는 [SNS 백엔드 기능 분할](sns-backend-features.md)에 있습니다.

| 서비스 | 사용자 서비스 API | 관리자 API | 백엔드 모듈(`services/<서비스>/backend/tmi_<서비스>/modules/`) |
|---|---|---|---|
| 계정·관계 | §1 | §2 회원 검색·역할 변경 | accounts·social |
| 콘텐츠 | §2 | - | posts·media |
| 탐색·소통 | §3, §6 광고 서빙, §7 배정 적용, §8 공개 토픽 | - | feed·search·notifications·chat·ads(서빙) |
| 데이터·통계 | §4, §6.3 광고 이벤트 | §1, §3.4 광고 리포트, §4 실험 결과, §5 키워드·갭·리포트, §6 | events·analytics·experiments·trends |
| 안전·운영 | §5 | §2, §3 광고 관리·소재 심사, §5 토픽 심사 | moderation·admin·ads(관리) |

## 4. 결정이 필요한 사항
| ID | 질문 | 제안 |
|---|---|---|
| Q-1 | 인증 방식 | DB 세션 + HttpOnly 쿠키(§1.2) |
| Q-2 | 브라우저 → FastAPI 직접 접속인지, HAProxy `/api` 같은 출처인지 | 같은 출처면 CORS가 필요 없고 쿠키도 간단합니다. 기획서 §5.1의 미결 사항과 함께 정합니다 |
| Q-3 | 서버 2대가 공유하는 상태(빈도 제한 카운터, WebSocket 전달) | Redis 도입 또는 MariaDB 테이블. 채팅(P1) 전에 정합니다 |
| Q-4 | 프로필 수정 경로 | `PATCH /api/me/profile`로 바꾸고 기획서 §5.5도 맞춥니다 |
| Q-5 | 가입 직후 자동 로그인 | 자동 로그인(세션 발급) |
| Q-6 | 작성 전 미리 경고 | P0은 저장 뒤 `warnings`, P1에서 `POST /api/moderation/precheck` 검토 |
| Q-7 | 삭제·숨김 댓글 표시 | 자리 표시(“삭제된 댓글입니다”) |
| Q-8 | 행동 이벤트 유실 허용 범위 | 재전송 없이 유실률을 지표로 관제 |
| Q-9 | 영구 정지 | 관리자 승인 조치로만, 감사 필수 |
| Q-10 | 광고 모듈 소유 | 서빙(`ads/serving`)은 탐색·소통, 관리(`ads/admin`)는 안전·운영으로 나누고 모델은 공유합니다 |
| Q-11 | `impression_token` 서명 키 교체 | 키 ID(`v1.`)를 토큰 앞에 붙여 두 키를 겹쳐 쓰는 기간을 둡니다. 키는 Jenkins 자격 증명·환경 변수로만 전달합니다 |
| Q-12 | 실험 노출 기록 위치 | 서버가 배정을 적용하는 화면(피드 정렬)은 서버가, 프론트 화면 실험은 프론트가 `experiment.exposed`를 보냅니다 |
| Q-13 | 트렌드 공개 API 캐시 | 토픽은 1시간 단위로 바뀌므로 응답 캐시(`Cache-Control: max-age=300`)를 둡니다 |
| Q-14 | AI 지표 질문하기(BA07) 모델·비용 | P2이므로 진행할 때 정합니다. 키는 환경 변수로만 다루고, 호출 수 제한을 둡니다 |
