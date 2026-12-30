# SNS 서비스 백엔드 기능 분할 (v0.2)

> **초기 개발 계획 · 2026년 12월 18일 분담 기준**
>
> 기능 ID와 선행 작업을 추적할 때 사용하세요. 아래의 ‘현재 코드’, 미구현 항목과 착수 일정은 기능을 나눌 당시의 기록입니다. 이후 계정, [게시물 작성](../post-create.md), 피드, 채팅과 관리자 앱이 구현됐습니다. 지금 사용할 수 있는 경로는 [SNS 앱](../../services/sns/backend/tmi_sns/main.py)과 [서비스별 OpenAPI](api-spec.md#서비스별-openapi)에서 확인하세요.

> **DB 설치 기준** — 아래 번호별 SQL은 초기 계획이며 실행 순서로 사용하지 않습니다. 신규 환경에는 [공용 설치 SQL](../../database/schema/README.md)을 사용하고 이미 포함된 테이블을 다시 만들지 않습니다.
>
> 상태: **초안**. 사용자 SNS 기능의 백엔드를 개발 단위(기능 ID)로 나눈 작업 목록입니다. 팀 검토를 거쳐 기능 ID 하나를 GitHub 이슈 하나로 만들어 진행합니다.
> 근거: [확정 ERD v0.2](erd.md), [API 명세서 v0.3: 공통 규칙](api-spec.md)·[사용자 서비스 API](api-spec-user.md), [기능 기획서 v0.6](../planning/tmi-service-spec.md) §3, [서비스 분담](../team/service-roles.md), [팀 가이드라인 §2·§3](../team/guideline.md).
> 스택: FastAPI 0.168 · SQLAlchemy 2.1 · PyMySQL → MariaDB(InnoDB, utf8mb4), 테스트는 SQLite 메모리 + pytest.

## 0. 범위

| 포함 (이 문서) | 다음 문서로 미룸 |
|---|---|
| 계정·인증, 프로필, 팔로우·차단, 게시물·댓글·좋아요·해시태그·이미지, 피드, 검색, 공개 인기 태그·트렌드 토픽 조회, 사용자 쪽 신고·조치 확인·이의제기, P1 북마크·알림·채팅 | 관리자 API(`/api/admin/*`)·관리자 화면(**후순위, W5 이후**), 통계·Spark 집계, 콘텐츠·이상 탐지 규칙, 광고·실험, 데이터 레이크 |

사용자 기능이 이벤트를 남기는 지점(outbox 기록, `POST /api/events`)은 이 문서에 포함합니다. 관리자·데이터 쪽은 그 이벤트를 받아 쓰기만 하면 되도록 계약을 맞춰 둡니다.

**관리자 페이지는 후순위입니다(2026-12-18 결정).** 사용자 서비스 백엔드(W0–W3)를 먼저 끝내고, 관리자 API·화면은 W5 이후에 시작합니다. 그 전까지 숨김·정지 같은 운영 상태는 테스트와 시드 스크립트로 직접 바꿔 사용자 API가 올바르게 반응하는지만 확인합니다(BE-SAFE-05).

## 서비스별 분리 한눈에 보기

사용자 서비스 단계에서 5개 서비스가 맡는 백엔드 기능입니다. 관리자 페이지가 뒤로 밀리면서 안전·운영 서비스의 사용자 단계 업무가 적어져, 공유 저장소와 묶이는 **이미지(BE-MED)를 콘텐츠에서 안전·운영으로** 옮겼습니다.

| 서비스 | 모듈 | 맡는 기능 ID | 사용자 단계 산출물 | 관리자 단계(W5 이후) |
|---|---|---|---|---|
| 계정·관계 | `accounts`, `social`, `common/deps` | BE-CORE-02·05·07, BE-ACC-01–07, BE-SOC-01–08 | 가입·로그인·세션, 프로필, 팔로우·차단, 차단 필터 공용 함수, 인증 의존성 | 회원 관리·역할 변경 API(A01·A02) |
| 콘텐츠 | `posts`, `db/base` | BE-CORE-01·08, BE-POST-01–06, BE-CMT-01–04, BE-LIKE-01, BE-TAG-01–02 | 게시물 CRUD(작성자·상태 이전 포함), 댓글, 좋아요, 해시태그, 공용 Base·테스트 픽스처 | 콘텐츠 탐지 연동(작성 경고 `warnings`) |
| 탐색·소통 | `feed`, `search` | BE-CORE-04, BE-FEED-01–04, BE-SRCH-01–06 | 최신·팔로잉 피드, 새 글 수, 통합 검색·무결과, 인기 태그·트렌드 토픽 조회, 커서 공용 함수 | 검색어 노출 심사 API, 광고 서빙(P1) |
| 데이터·통계 | `events`, `common/outbox` | BE-CORE-06, BE-EVT-01–02 | Outbox 기록 함수, 행동 이벤트 수집 API, Outbox 발행기, 이벤트 계약 스키마(DE01) | 통계 API, Spark 집계, 이상 탐지, 트렌드·광고 측정 |
| 안전·운영 | `moderation`, `media`, `core/errors`, `common/ratelimit` | BE-CORE-03·09, BE-SAFE-01–05, BE-MED-01·02·04 | 오류 형식, 빈도 제한, 신고·내 신고·내 조치·이의제기, 숨김·정지 반영 검증, 이미지 업로드·공유 저장소 | 관리자 페이지 전체(관제 개요, 신고·탐지 대기열, 조치, 감사), Grafana |

P1(W4)은 서비스별로 이어서 맡습니다: 계정·관계 ACC-08·09·NOTI-03, 콘텐츠 BMK-01·POST-07·CORE-10, 탐색·소통 NOTI-01·02·CHAT-01–03·FEED-05, 안전·운영 MED-03.

**기능 ID 규칙**: `BE-<영역>-<번호>`. 영역은 `CORE`(공통 기반), `ACC`(계정), `SOC`(프로필·관계), `POST`(게시물), `CMT`(댓글), `LIKE`, `TAG`, `MED`(미디어), `FEED`, `SRCH`(검색·트렌드), `SAFE`(사용자 쪽 안전), `EVT`(이벤트 수집), `BMK`·`NOTI`·`CHAT`(P1).

## 1. 현재 코드에서 출발점

| 항목 | 현재 | 바꿔야 할 것 |
|---|---|---|
| ORM `Base` | `app/modules/posts/models.py` 안에 선언 | 모든 모듈이 같이 쓰도록 `app/db/base.py`로 옮김(BE-CORE-01) |
| 설정 | `app/core/config.py`에 `getenv` 3개 | 세션·서명 키·기능 플래그를 한곳에서 읽는 설정 객체(BE-CORE-02) |
| 게시물 API | `POST`·`PATCH`·`DELETE /api/posts`, 인증·작성자 없음, DELETE는 물리 삭제, PATCH·DELETE는 테스트 플래그 | 작성자·상태·버전 추가, 삭제는 `status=deleted`, 플래그 제거(BE-POST-01–05) |
| 마이그레이션 | `001_create_posts.sql`만 있음 | §3의 순서로 002부터 추가 |
| 테스트 | `tests/posts/` 2개 파일, `conftest.py`의 `posts_api` 픽스처 | 공용 픽스처: 테스트 DB, 회원 생성, 로그인한 클라이언트(BE-CORE-08) |
| 모듈 폴더 | `accounts`, `social`, `posts`, `media`, `feed`, `search`, `notifications`, `chat`, `moderation`, `admin`, `events`, `analytics` (대부분 `.gitkeep`) | 각 모듈에 `models.py`·`schemas.py`·`service.py`·`router.py` 구성 |

## 2. 모듈 구성 규칙

```text
services/sns/backend/tmi_sns/
├── core/        config.py, errors.py(오류 코드), security.py(해시·토큰), pagination.py(커서)
├── db/          base.py(Base·공통 컬럼 mixin), session.py
├── common/      deps.py(get_current_user·require_role·get_db), outbox.py(이벤트 기록), ratelimit.py
└── modules/<모듈>/
    ├── models.py    SQLAlchemy 모델(ERD 테이블과 1:1)
    ├── schemas.py   Pydantic 요청·응답(API 명세서 §2 공통 스키마)
    ├── service.py   트랜잭션·규칙. 라우터는 HTTP 변환만
    └── router.py    APIRouter(prefix="/api/...")
```

- 라우터는 `main.py`에 모듈별로 등록합니다. 다른 모듈의 테이블은 그 모듈의 `service` 함수로 접근하고, 남의 `models`를 직접 수정하지 않습니다. 단, 읽기 전용 조인(예: 피드에서 `posts` + `users`)은 허용합니다.
- 상태를 바꾸는 서비스 함수는 한 트랜잭션 안에서 업무 테이블 변경과 outbox 기록을 함께 합니다(BE-CORE-06).
- 응답에 비밀번호 해시, 타인 이메일, 내부 플래그를 넣지 않습니다.

## 3. 이전 마이그레이션 계획 (참고용)

번호는 작성 전에 팀 채널에서 예약합니다(가이드라인 §3). 아래는 제안 순서이고, 같은 줄의 테이블은 한 파일로 묶을 수 있습니다.

| 번호 | 파일(제안) | 테이블 | 선행 | 기능 |
|---|---|---|---|---|
| 002 | `002_create_users.sql` | users, profiles, user_sessions, terms_agreements | - | BE-ACC |
| 003 | `003_add_posts_author_status.sql` | posts에 author_id(NULL 허용)·status·version·like_count·comment_count·created_at·updated_at·deleted_at 추가 | 002 | BE-POST-01 |
| 004 | `004_create_follows_blocks.sql` | follows, blocks | 002 | BE-SOC |
| 005 | `005_create_comments_likes.sql` | comments, post_likes | 003 | BE-CMT, BE-LIKE |
| 006 | `006_create_hashtags.sql` | hashtags, post_hashtags | 003 | BE-TAG |
| 007 | `007_create_media_assets.sql` | media_assets, profiles.avatar_media_id FK | 002, 003 | BE-MED |
| 008 | `008_create_event_outbox.sql` | event_outbox | - | BE-CORE-06 |
| 009 | `009_create_search_keywords.sql` | search_keywords | 002 | BE-SRCH |
| 010 | `010_create_reports_appeals.sql` | reports(incident_id는 FK 없이 NULL 허용), moderation_actions, appeals | 002, 003, 005 | BE-SAFE |
| 011 | `011_backfill_posts_author.sql` | 기존 글을 시드 계정 글로 보완 | 003 | BE-POST-01 |
| 012 | `012_posts_author_not_null.sql` | author_id NOT NULL + FK (구버전이 사라진 뒤 별도 PR) | 011 배포 완료 | BE-POST-01 |
| 013 | `013_create_bookmarks_notifications.sql` | bookmarks, notifications, notification_settings | 003 | P1 |
| 014 | `014_create_chat.sql` | chat_rooms, chat_room_members, chat_messages | 002 | P1 |

- `moderation_actions`는 관리자 API가 만들지만, 사용자가 자기 조치를 조회(BE-SAFE-03)하고 이의제기(BE-SAFE-04)하려면 테이블이 먼저 있어야 해서 010에 넣었습니다. `moderation_incidents`·`detection_policies`·`admin_audit_logs`는 관리자 단계에서 만들고, 그때 `reports.incident_id`에 FK를 겁니다.
- 각 파일은 MariaDB 문법으로 쓰고, 테스트는 SQLAlchemy `create_all`로 SQLite에 만듭니다. CHECK·생성 열처럼 SQLite와 다르게 동작하는 부분은 앱 검사 테스트를 따로 둡니다.

## 4. 기능 목록

표기: **P** 우선순위, **선행** 먼저 끝나야 하는 기능 ID, **이벤트** 같은 트랜잭션에서 outbox에 쓰는 이벤트 타입(기획서 §5.2).

### 4.1 공통 기반 (BE-CORE) · 담당: 계정·관계(인증), 콘텐츠(DB 공통), 데이터·통계(outbox)

| ID | 기능 | 내용 | 완료 기준 | P | 선행 |
|---|---|---|---|---|---|
| BE-CORE-01 | 공용 Base·공통 컬럼 | `app/db/base.py`에 `Base`, `TimestampMixin`(created_at·updated_at, UTC `DATETIME(3)`), `SoftDeleteMixin`(status·deleted_at). posts 모델이 새 Base를 쓰도록 이전 | 기존 posts 테스트 통과 | P0 | - |
| BE-CORE-02 | 설정 객체 | `Settings`: DATABASE_URL, SESSION_TTL_DAYS(14), COOKIE_SECURE, ALLOWED_ORIGINS, IMPRESSION_SIGNING_KEY(광고 단계), MEDIA_ROOT, 기능 플래그. 비밀값은 환경 변수로만 | 값이 없으면 시작 시 명확한 오류. `.env.example`에 키 이름만 | P0 | - |
| BE-CORE-03 | 오류 형식 | `AppError(status, code, detail)`와 예외 핸들러 → `{"detail", "code"}`. 422는 FastAPI 기본 형식 유지. DB 연결 실패는 503 `SERVICE_UNAVAILABLE` | 오류 코드 표(API §1.4) 전부에 테스트 1개 이상 | P0 | - |
| BE-CORE-04 | 커서 페이지 | `encode_cursor(created_at, id)`·`decode_cursor`, `limit` 기본 20·최대 50, 잘못된 커서 422 `INVALID_CURSOR`. 응답 `{"items", "next_cursor"}` | 같은 시각 글이 여러 개여도 중복·누락 없음 | P0 | - |
| BE-CORE-05 | 인증 의존성 | `get_current_user`(쿠키 → `user_sessions.token_hash` 조회 → 만료·폐기·탈퇴 검사), `get_optional_user`, `require_role(*roles)`, `require_active`(정지 회원 쓰기 403 `ACCOUNT_SUSPENDED`). 먼저 테스트용 가짜 사용자로 인터페이스를 고정 | 401·403 경로 테스트, 다른 모듈이 import해서 사용 가능 | P0 | CORE-01·02 |
| BE-CORE-06 | Outbox 기록 | `write_event(db, event_type, aggregate_type, aggregate_id, payload)`: UUID `event_id`, `schema_version`, `occurred_at`. 서비스 트랜잭션 안에서만 호출. payload에 이메일·비밀번호·원문 검색어 금지 | 롤백되면 outbox 행도 없음 테스트 | P0 | 008 |
| BE-CORE-07 | 요청 ID·Origin 검사 | `X-Request-ID` 미들웨어(없으면 생성, 응답 헤더로 반환, 로그에 포함). 상태 변경 메서드는 `Origin`을 허용 목록과 비교 | 허용되지 않은 Origin의 POST 403 | P0 | CORE-02 |
| BE-CORE-08 | 테스트 픽스처 | SQLite 메모리 엔진 + 전체 `create_all`, `make_user()`, `login(client, user)`, `auth_client` 픽스처. 기존 `posts_api` 대체 | 모듈별 테스트가 같은 픽스처 사용 | P0 | CORE-01·05 |
| BE-CORE-09 | 빈도 제한 | `rate_limit(key, limit, window)` 의존성. 초기 구현은 프로세스 메모리(서버 2대면 서버별로 셈) → Q-3 결정 후 Redis 또는 DB로 교체. 초과 시 429 + `Retry-After` | 로그인 실패·글쓰기·신고에 적용 | P0(인터페이스), P1(공유 저장소) | CORE-03 |
| BE-CORE-10 | 멱등 키 | `Idempotency-Key` 헤더 처리: (회원, 키) → 처음 응답 저장, 같은 키면 그대로 반환. 저장 위치는 DB 테이블 `idempotency_keys`(24시간 보관, ERD 추가 필요) | 같은 키 두 번 POST → 글 1개 | P1 | CORE-05 |

### 4.2 계정·인증 (BE-ACC) · 모듈 `accounts` · 담당: 계정·관계

| ID | 기능 | API | 테이블 | 핵심 규칙 | 이벤트 | P | 선행 |
|---|---|---|---|---|---|---|---|
| BE-ACC-01 | 회원가입 | `POST /api/auth/signup` | users, profiles, terms_agreements | email 소문자 정규화·중복 409 `EMAIL_TAKEN`, handle `^[a-z0-9_]{3,20}$`·중복 409 `HANDLE_TAKEN`, 비밀번호 8–64자 해시 저장(D-2), terms·privacy 동의 필수. 가입 후 세션 발급(Q-5) | account.created | P0 | CORE-05·06, 002 |
| BE-ACC-02 | 로그인 | `POST /api/auth/login` | users, user_sessions | 계정 없음·비밀번호 틀림 모두 401 `INVALID_CREDENTIALS`. 토큰 32바이트 무작위 → SHA-256 저장, 쿠키 `HttpOnly; Secure; SameSite=Lax; Path=/api`. 탈퇴 401, 정지는 로그인 허용 + `status` 응답. 실패 10분 5회 제한 | auth.login_failed(가명 actor_key) | P0 | ACC-01, CORE-09 |
| BE-ACC-03 | 로그아웃 | `POST /api/auth/logout` | user_sessions | 현재 세션 `revoked_at` 기록, 쿠키 삭제. 이미 로그아웃이어도 204 | - | P0 | ACC-02 |
| BE-ACC-04 | 내 정보 | `GET /api/auth/me` | users, profiles | 본인에게만 email 포함. `last_seen_at` 갱신은 5분에 한 번만(쓰기 부하) | - | P0 | ACC-02 |
| BE-ACC-05 | 비밀번호 변경 | `PATCH /api/me/password` | users, user_sessions | 현재 비밀번호 확인, 현재 세션 외 모두 폐기 | - | P0 | ACC-02 |
| BE-ACC-06 | 탈퇴 | `DELETE /api/me` | users, user_sessions, follows | `status=withdrawn`·`withdrawn_at`, 모든 세션 폐기, 팔로우 관계 삭제. email·handle 익명화는 보존 정책(D-5) 확정 후 | account.withdrawn | P0 | ACC-02, SOC-03 |
| BE-ACC-07 | 세션 만료·정지 반영 | (의존성) | user_sessions, users | 마지막 사용 14일 후 401 `SESSION_EXPIRED`. `suspended_until`이 지나면 자동으로 `active` 취급 | - | P0 | CORE-05 |
| BE-ACC-08 | 비밀번호 재설정 | `POST /api/auth/password-reset` | (재설정 토큰 테이블 추가 필요) | 메일 환경 확보 후. 일회성·만료 링크, 계정 존재 여부를 응답으로 드러내지 않음 | - | P1 | ACC-01 |
| BE-ACC-09 | 개인정보 설정 | `GET·PATCH /api/me/privacy` | users.personalized_ads | 광고 단계에서 컬럼 추가와 함께 | - | P1 | 광고 마이그레이션 |

### 4.3 프로필·관계 (BE-SOC) · 모듈 `social` · 담당: 계정·관계

| ID | 기능 | API | 테이블 | 핵심 규칙 | 이벤트 | P | 선행 |
|---|---|---|---|---|---|---|---|
| BE-SOC-01 | 공개 프로필 | `GET /api/users/{handle}` | users, profiles, follows, posts | 상대가 나를 차단했거나 탈퇴면 404. 글·팔로워·팔로잉 수, `followed_by_me`·`blocked_by_me` | - | P0 | ACC-01 |
| BE-SOC-02 | 프로필 수정 | `PATCH /api/me/profile` | profiles | nickname 1–30자, bio 0–160자, `avatar_media_id`는 본인이 올린 이미지만(BE-MED 이후) | - | P0 | ACC-02 |
| BE-SOC-03 | 팔로우·해제 | `PUT·DELETE /api/users/{handle}/follow` | follows | 자기 자신 422 `SELF_FOLLOW`, 차단 관계 403, 이미 같은 상태면 204. 실제 변경 시에만 이벤트·알림 | follow.created, follow.removed | P0 | SOC-01, 004 |
| BE-SOC-04 | 팔로워·팔로잉 목록 | `GET /api/users/{handle}/followers`, `/following` | follows, users, profiles | 커서 `(created_at, follower_id)`. 차단 관계인 회원은 목록에서 제외 | - | P0 | SOC-03, CORE-04 |
| BE-SOC-05 | 차단·해제 | `PUT·DELETE /api/users/{handle}/block` | blocks, follows | 같은 트랜잭션에서 양방향 팔로우 삭제. 자기 자신 422 | block.created, block.removed | P0 | SOC-03 |
| BE-SOC-06 | 차단 목록 | `GET /api/me/blocks` | blocks, users | 본인만 | - | P0 | SOC-05 |
| BE-SOC-07 | 차단 필터 공용 함수 | (서비스 함수) | blocks | `blocked_user_ids(db, viewer_id)` → 피드·검색·댓글·프로필이 같은 함수 사용. 양방향 차단 집합 반환 | - | P0 | SOC-05 |
| BE-SOC-08 | 작성 글 목록 | `GET /api/users/{handle}/posts` | posts | `status=active`만, 본인이면 `hidden`도 사유와 함께. 내가 차단한 사람이면 빈 목록 | - | P0 | POST-01, SOC-07 |

### 4.4 게시물 (BE-POST) · 모듈 `posts` · 담당: 콘텐츠

| ID | 기능 | API | 테이블 | 핵심 규칙 | 이벤트 | P | 선행 |
|---|---|---|---|---|---|---|---|
| BE-POST-01 | 작성자·상태 이전 | (마이그레이션) | posts | 003 → 011 → 012 순서(Blue/Green). 이전 중 구버전 코드가 쓰는 응답 필드(id·title·content)는 그대로 | - | P0 | ACC-01 |
| BE-POST-02 | 작성 | `POST /api/posts` | posts, post_hashtags, media_assets | 회원·활성만. title 1–100, content 1–2000, tags ≤5, media_ids ≤4(본인·`uploaded`). 한 트랜잭션: 글·태그·미디어 연결·카운터·outbox. 응답 `PostDetail` + 의심 시 `warnings`(탐지 모듈 연결 전에는 빈 배열) | post.created | P0 | POST-01, CORE-06 |
| BE-POST-03 | 상세 | `GET /api/posts/{id}` | posts, users, profiles, post_likes, media_assets, post_hashtags | deleted·남의 hidden·차단 관계 → 404. `liked_by_me`, `is_mine`, 작성자에게 `moderation_notice` | - | P0 | POST-02, SOC-07 |
| BE-POST-04 | 수정 | `PATCH /api/posts/{id}` | posts, post_hashtags, media_assets | 작성자 아니면 403, hidden이면 409 `INVALID_STATE`, 빈 본문 422. `version+1`, 태그·미디어 다시 계산. 테스트 플래그 제거 | post.updated | P0 | POST-02 |
| BE-POST-05 | 삭제 | `DELETE /api/posts/{id}` | posts | 물리 삭제 → `status=deleted`·`deleted_at`. 작성자 아니면 403. 연결 미디어는 `deleted`로. 테스트 플래그 제거 | post.deleted | P0 | POST-02 |
| BE-POST-06 | 최신 목록 | `GET /api/posts` | posts | `status=active` 최신순 커서(= 피드 latest). 차단 필터 적용 | - | P0 | POST-02, CORE-04 |
| BE-POST-07 | 작성 요청·실패 기록 | (서비스) | event_outbox | 제출 시 `Idempotency-Key`를 request_id로 `post.submit_requested`, 검증·DB 실패 시 `post.submit_failed`(오류 클래스). 게시 성공률(§4.5)용 | post.submit_requested, post.submit_failed | P1 | CORE-10 |

### 4.5 댓글·좋아요·해시태그 (BE-CMT · BE-LIKE · BE-TAG) · 모듈 `posts` · 담당: 콘텐츠

| ID | 기능 | API | 테이블 | 핵심 규칙 | 이벤트 | P | 선행 |
|---|---|---|---|---|---|---|---|
| BE-CMT-01 | 댓글 작성 | `POST /api/posts/{id}/comments` | comments, posts.comment_count | content 1–500, 글이 active가 아니면 409, 차단 관계면 403. 분당 20건 제한 | comment.created | P0 | POST-03, 005 |
| BE-CMT-02 | 댓글 목록 | `GET /api/posts/{id}/comments` | comments, users | 오래된 순 커서. 삭제·숨김은 `{"id", "status"}` 자리만(Q-7). 차단 관계 작성자 댓글 제외 | - | P0 | CMT-01 |
| BE-CMT-03 | 댓글 수정 | `PATCH /api/comments/{id}` | comments | 작성자만, hidden이면 409, `version+1` | comment.updated | P0 | CMT-01 |
| BE-CMT-04 | 댓글 삭제 | `DELETE /api/comments/{id}` | comments, posts.comment_count | `status=deleted`, 카운터 감소 | comment.deleted | P0 | CMT-01 |
| BE-LIKE-01 | 좋아요·취소 | `PUT·DELETE /api/posts/{id}/like` | post_likes, posts.like_count | 복합 PK로 1건만. 실제 변경 시에만 카운터·이벤트. 볼 수 없는 글 404 | like.added, like.removed | P0 | POST-03, 005 |
| BE-TAG-01 | 태그 추출·정규화 | (서비스) | hashtags, post_hashtags | 본문 `#태그` + `tags` 필드 합침, NFKC·소문자·앞뒤 공백 제거, 1–50자, 최대 5개, 없으면 `hashtags` 생성(`review_status=pending`) | - | P0 | 006 |
| BE-TAG-02 | 태그별 글 | `GET /api/tags/{name}/posts` | post_hashtags, posts | 정규화한 이름으로 조회, active·차단 필터·커서 | - | P0 | TAG-01, CORE-04 |

### 4.6 미디어 (BE-MED) · 모듈 `media` · 담당: 안전·운영(공유 저장소와 함께, v0.2에서 콘텐츠에서 이동)

| ID | 기능 | API | 테이블 | 핵심 규칙 | 이벤트 | P | 선행 |
|---|---|---|---|---|---|---|---|
| BE-MED-01 | 이미지 업로드 | `POST /api/media` | media_assets | multipart `file`, jpg·png·webp, 5MB 이하. 확장자가 아닌 파일 시그니처로 형식 확인, EXIF 제거, 무작위 `storage_key`로 공유 저장소(`MEDIA_ROOT`) 저장 | - | P0(일정 부족 시 P1) | CORE-02, 007 |
| BE-MED-02 | 첨부 전 삭제 | `DELETE /api/media/{id}` | media_assets | 업로더만, `uploaded` 상태만 | - | P0 | MED-01 |
| BE-MED-03 | 미첨부 정리 | (배치 스크립트) | media_assets | 24시간 지난 `uploaded` 삭제 | - | P1 | MED-01 |
| BE-MED-04 | 파일 제공 | `GET /media/...`(Nginx 또는 FastAPI) | media_assets | 글이 deleted·hidden이거나 차단 관계면 접근 차단할지 결정 필요. 단순 정적 제공이면 URL 추측이 어려운 키로 대신함 | - | P0 | MED-01 |

### 4.7 피드 (BE-FEED) · 모듈 `feed` · 담당: 탐색·소통

| ID | 기능 | API | 테이블 | 핵심 규칙 | 이벤트 | P | 선행 |
|---|---|---|---|---|---|---|---|
| BE-FEED-01 | 최신 피드 | `GET /api/feed?tab=latest` | posts, users, profiles, post_likes | active 전체, 차단 필터, `PostSummary`(excerpt 120자, 썸네일 1장), 커서 | - | P0 | POST-06, SOC-07 |
| BE-FEED-02 | 팔로잉 피드 | `GET /api/feed?tab=following` | posts, follows | 회원만. 내가 팔로우한 사람 + 내 글. 인덱스 `posts(author_id, created_at, id)` 사용 | - | P0 | FEED-01, SOC-03 |
| BE-FEED-03 | 새 글 수 | `GET /api/feed/new-count?since_id=` | posts | 배너용 숫자만, 최대 99 | - | P0 | FEED-01 |
| BE-FEED-04 | `liked_by_me` 일괄 조회 | (서비스) | post_likes | 목록 20건에 대해 한 번의 IN 쿼리. N+1 금지 | - | P0 | LIKE-01 |
| BE-FEED-05 | 응답 `ads` 확장 지점 | (서비스) | - | 광고 단계에서 `ads` 배열을 붙일 수 있게 응답 스키마에 선택 필드로 예약. 지금은 항상 생략 | - | P1 | FEED-01 |

### 4.8 검색·트렌드 조회 (BE-SRCH) · 모듈 `search` · 담당: 탐색·소통

| ID | 기능 | API | 테이블 | 핵심 규칙 | 이벤트 | P | 선행 |
|---|---|---|---|---|---|---|---|
| BE-SRCH-01 | 검색어 정규화·사전 | (서비스) | search_keywords | 1–50자, NFKC·소문자·공백 정리. 없으면 `search_keywords` 생성(`pending`). 원문 검색어는 저장하지 않음 | - | P0 | 009 |
| BE-SRCH-02 | 통합 검색 | `GET /api/search?q=&scope=` | posts, users, profiles, hashtags | scope `all`(범위별 상위 5) · `posts` · `users` · `tags`. 처음엔 `LIKE`·접두 일치(D-3). active·차단 필터. `search_id`(UUID)와 `counts` 반환 | search.completed, search.refined(탭·정렬 변경) | P0 | SRCH-01, SOC-07 |
| BE-SRCH-03 | 무결과 응답 | (BE-SRCH-02 안) | hashtags | 0건이면 `items: []` + 승인된 태그 `suggestions`. 오류는 HTTP 오류로 구분 | search.failed(오류 시) | P0 | SRCH-02 |
| BE-SRCH-04 | 공개 인기 태그 | `GET /api/trends/tags` | hashtags, (집계 전) posts·post_hashtags | `approved` 태그만. 집계 테이블(`tmi_admin`) 준비 전에는 최근 24시간 SQL로 계산, `is_provisional: true` | - | P0 | TAG-01 |
| BE-SRCH-05 | 트렌드 토픽 조회 | `GET /api/trends/topics`, `/api/trends/topics/{id}/posts` | tmi_admin.trend_topics | 승인 토픽만, 미승인 ID 404. 트렌드 파이프라인이 준비될 때까지 빈 목록 | - | P0(조회 API), 데이터는 트렌드 단계 | SRCH-04 |
| BE-SRCH-06 | 검색 빈도 제한 | (의존성) | - | 회원·IP별 분당 60회 | - | P0 | CORE-09 |

### 4.9 사용자 쪽 안전 (BE-SAFE) · 모듈 `moderation` · 담당: 안전·운영

| ID | 기능 | API | 테이블 | 핵심 규칙 | 이벤트 | P | 선행 |
|---|---|---|---|---|---|---|---|
| BE-SAFE-01 | 신고 | `POST /api/reports` | reports | 대상 post·comment·user, 사유 코드 필수, detail ≤500. 진행 중 중복 409 `DUPLICATE_REPORT`(MariaDB는 `active_marker` 유일 제약, SQLite 테스트는 앱 검사), 자기 대상 422, 시간당 20건 | report.created | P0 | 010, POST-03, CMT-01 |
| BE-SAFE-02 | 내 신고 목록 | `GET /api/me/reports` | reports | 본인 신고만, 상태와 처리 시각. 처리 결과의 세부 사유는 대상자 정보가 드러나지 않게 요약 | - | P0 | SAFE-01 |
| BE-SAFE-03 | 나에게 적용된 조치 | `GET /api/me/moderation` | moderation_actions | 내 글·댓글·계정 대상 조치, 사유·기간, `appealable`. 신고자 신원 미노출 | - | P0 | 010 |
| BE-SAFE-04 | 이의제기 | `POST /api/appeals`, `GET /api/me/appeals` | appeals | 본인 대상 조치만, 조치당 1회(409), reason 1–1000 | moderation.appealed | P0 | SAFE-03 |
| BE-SAFE-05 | 숨김·정지 반영 | (서비스) | posts, comments, users | 관리자 조치가 바꾼 상태를 사용자 API가 일관되게 따름: hidden 404(작성자 제외), 정지 회원 쓰기 403. 관리자 API 전에는 테스트에서 직접 상태를 바꿔 검증 | - | P0 | CORE-05, POST-03 |

### 4.10 이벤트 수집 (BE-EVT) · 모듈 `events` · 담당: 데이터·통계

| ID | 기능 | API | 테이블 | 핵심 규칙 | 이벤트 | P | 선행 |
|---|---|---|---|---|---|---|---|
| BE-EVT-01 | 행동 이벤트 수집 | `POST /api/events` | (Kafka, DB 저장 없음) | [행동 이벤트](behavior-events.md) 한 번에 최대 20건. actor는 세션에서 채움. `search.result_clicked`는 계정·방문별로 발급한 결과 토큰을 검증. Kafka 연결 전에는 로그로 대체하는 어댑터 | (Kafka 직접) | P0 | CORE-05 |
| BE-EVT-02 | Outbox 발행기 | (별도 프로세스) | event_outbox | `published_at IS NULL` 행을 Kafka로, 재시도 시 같은 event_id. 순서를 지키도록 **하나만 실행**(MariaDB 이름 잠금). `SKIP LOCKED`로 나누면 같은 글의 순서가 바뀔 수 있어 쓰지 않음([Kafka 이벤트 명세](kafka-event-spec.md)) | - | P0 | CORE-06 |

### 4.11 P1 소통 기능 (BE-BMK · BE-NOTI · BE-CHAT)

| ID | 기능 | API | 테이블 | 핵심 규칙 | 담당 | 선행 |
|---|---|---|---|---|---|---|
| BE-BMK-01 | 북마크 | `PUT·DELETE /api/posts/{id}/bookmark`, `GET /api/me/bookmarks` | bookmarks | 본인만, 원본 deleted·차단 반영 | 콘텐츠 | POST-03, 013 |
| BE-NOTI-01 | 알림 생성 | (서비스) | notifications | 댓글·좋아요·팔로우·조치. 자기 행동 제외, `group_key`로 묶기 | 탐색·소통 | CMT-01, LIKE-01, SOC-03 |
| BE-NOTI-02 | 알림 목록·읽음 | `GET /api/me/notifications`, `POST /api/me/notifications/read` | notifications | 커서, 읽지 않은 수 | 탐색·소통 | NOTI-01 |
| BE-NOTI-03 | 알림 설정 | `GET·PUT /api/me/notification-settings` | notification_settings | 행 없으면 기본 켜짐 | 계정·관계 | NOTI-01 |
| BE-CHAT-01 | 대화방 | `GET·POST /api/rooms`, 초대·수락·나가기 | chat_rooms, chat_room_members | 그룹 최대 20명, 차단 관계 초대 불가 | 탐색·소통 | 014 |
| BE-CHAT-02 | 메시지 저장·복구 | `GET /api/rooms/{id}/messages?after_seq=` | chat_messages | 방별 `seq` 증가(`last_seq` 잠금), `client_request_id` 중복 방지 | 탐색·소통 | CHAT-01 |
| BE-CHAT-03 | WebSocket | `WS /api/ws/rooms/{id}` | - | 쿠키·Origin·멤버십 검사, 저장 후 전송. 서버 2대 간 전달은 Q-3 결정 후 | 탐색·소통 | CHAT-02 |

## 5. 의존 관계와 개발 순서

```mermaid
flowchart LR
  CORE["BE-CORE 공통 기반"] --> ACC["BE-ACC 계정"]
  CORE --> EVT["BE-EVT 이벤트"]
  ACC --> SOC["BE-SOC 프로필·관계"]
  ACC --> POST["BE-POST 게시물"]
  POST --> CMT["BE-CMT 댓글"]
  POST --> LIKE["BE-LIKE 좋아요"]
  POST --> TAG["BE-TAG 해시태그"]
  POST --> MED["BE-MED 미디어"]
  SOC --> FEED["BE-FEED 피드"]
  POST --> FEED
  TAG --> SRCH["BE-SRCH 검색·트렌드"]
  SOC --> SRCH
  POST --> SAFE["BE-SAFE 신고·이의제기"]
  CMT --> SAFE
  FEED --> P1["P1 북마크·알림·채팅"]
```

| 묶음 | 기간(제안) | 계정·관계 | 콘텐츠 | 탐색·소통 | 데이터·통계 | 안전·운영 |
|---|---|---|---|---|---|---|
| W0 기반 | 1주 | CORE-02·05·07, 002 | CORE-01·08, 003 | CORE-04 | CORE-06, 008 | CORE-03·09 |
| W1 핵심 쓰기 | 1주 | ACC-01–05·07 | POST-01–05, 011 | (W0 마무리, 피드 설계) | EVT-01, EVT-02 | 010 마이그레이션, SAFE-05 테스트 틀, 공유 미디어 저장소 준비 |
| W2 관계·반응 | 1주 | SOC-01–07, ACC-06 | CMT-01–04, LIKE-01, TAG-01–02 | FEED-01·03·04 | 이벤트 계약 스키마(DE01) | SAFE-01–02 |
| W3 탐색·안전 | 1주 | SOC-08 | POST-06, 사용자 기능 통합 테스트 | FEED-02, SRCH-01–06 | 합성 데이터로 이벤트 검증 | SAFE-03–04, MED-01·02·04 |
| W4 P1 | 일정 확인 후 | ACC-08·09, NOTI-03 | BMK-01, POST-07, CORE-10 | NOTI-01–02, CHAT-01–03, FEED-05 | Kafka→Spark 기본 집계 착수 | MED-03 |
| W5 관리자 | 사용자 서비스 완료 후 | 회원 관리·역할 API | 탐지 연동 | 검색어 심사 | 통계 API | 관리자 페이지 API·화면 |

- 기간은 마감일이 정해지지 않아 제안값입니다. 각 묶음 끝에 develop 통합과 인수 시나리오(기획서 §8) 일부를 함께 확인합니다.
- W0의 `get_current_user`는 첫날 가짜 사용자 버전으로 먼저 merge해서, 다른 서비스가 인증을 기다리지 않게 합니다.
- 012(`author_id NOT NULL`)는 011이 main에 배포되고 구버전이 사라진 다음 묶음에서 별도 PR로 합니다.

## 6. 공통 완료 기준

모든 기능 PR이 지켜야 하는 조건입니다.

- [ ] 기능 ID를 PR 제목이나 본문에 적고, 해당 GitHub 이슈와 연결
- [ ] 정상 경로 + 401·403·404·409·422 중 해당하는 오류 경로 테스트(pytest)
- [ ] 상태 변경은 업무 테이블과 outbox가 같은 트랜잭션. 롤백 테스트 1개
- [ ] 목록은 커서·차단 필터·`status` 필터 테스트
- [ ] 마이그레이션 SQL과 ORM 모델이 같은 PR. 되돌리는 SQL을 PR 리뷰 참고에 기재
- [ ] MariaDB 전용 문법(CHECK·생성 열·JSON_VALID)은 로컬 MariaDB에서 확인하고 PR에 적음
- [ ] 응답에 비밀번호 해시·타인 이메일·신고자 신원 없음
- [ ] `python scripts/verify.py` 통과, CI 3개 작업 통과
- [ ] 응답 필드를 지우거나 이름을 바꾸지 않음(Blue/Green 호환). 바꿔야 하면 추가 → 이전 → 다음 배포에서 삭제

## 7. 문서 밖에서 정할 것

| 항목 | 참조 | 영향 받는 기능 |
|---|---|---|
| 비밀번호 해시 알고리즘(argon2id·bcrypt) | ERD D-2 | BE-ACC-01·02·05 |
| 인증 방식 확정(DB 세션 + 쿠키) | API Q-1 | BE-CORE-05 |
| 같은 출처인지 브라우저 직접 접속인지 | API Q-2 | BE-CORE-07, 쿠키 설정 |
| 서버 2대 공유 상태(빈도 제한·WebSocket) | API Q-3 | BE-CORE-09, BE-CHAT-03 |
| 검색 구현(LIKE·FULLTEXT) | ERD D-3 | BE-SRCH-02 |
| 탈퇴 익명화 범위 | ERD D-5 | BE-ACC-06 |
| 비회원 읽기 허용 | ERD D-6 | BE-FEED-01, BE-POST-03, BE-SRCH-02 |
| 미디어 파일 접근 제어 방식 | 이 문서 BE-MED-04 | BE-MED-04 |
| `idempotency_keys`·비밀번호 재설정 토큰 테이블을 ERD에 추가할지 | 이 문서 BE-CORE-10, BE-ACC-08 | P1 |
