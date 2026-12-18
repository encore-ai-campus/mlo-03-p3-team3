# TMI 백엔드 API 명세서 초안 (v0.2)

> 상태: **초안**. 기획서 §5.5의 경로 제안을 요청·응답 단위로 구체화했습니다. 구현이 끝난 엔드포인트는 FastAPI `/docs`(OpenAPI)를 계약 원본으로 보고, 이 문서는 아직 구현하지 않은 계약과 화면 연결을 맡습니다.
> 근거: [기능 기획서 v0.6](../planning/tmi-service-spec.md) §3·§4·§5.5–5.8, [팀 가이드라인 §2](../team/guideline.md#2-api-계약-규칙), [ERD 초안](erd.md).
> 스택: FastAPI 0.168 · SQLAlchemy 2.1 · PyMySQL → MariaDB(InnoDB, utf8mb4).
>
> v0.2: 채용 공고 기반 추가 요구사항([근거](../planning/job-market-requirements.md))에 따라 광고(§8), 실험(§9), 트렌드 분석(§10), 데이터 품질·지표 정의(§11)를 추가했습니다. 피드·검색 응답에 `ads`, 통계 응답에 `metric_version`·`quality_warning`이 붙습니다.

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
- 응답 헤더 `X-Request-ID`: 요청에 있으면 그 값을 그대로 쓰고, 없으면 서버가 만듭니다. 이 값은 Loki 로그와 감사 로그(`admin_audit_logs.request_id`)를 잇는 데 씁니다.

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
- 생성 요청 중 재시도로 중복될 수 있는 것(게시물, 채팅 메시지, 운영 조치)은 `Idempotency-Key` 헤더(UUID)를 받습니다. 같은 키가 다시 오면 처음 응답을 그대로 돌려줍니다. 게시물은 이 키를 `post.submit_requested` 이벤트의 `request_id`로도 씁니다(§4.5 게시 성공률).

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
  "tags": ["점심", "맛집"], "thumbnail_url": null,
  "like_count": 3, "comment_count": 1, "liked_by_me": false,
  "created_at": "2026-12-18T03:00:00Z", "updated_at": "2026-12-18T03:00:00Z"
}

// PostDetail = PostSummary − excerpt − thumbnail_url
//            + content, media[], bookmarked_by_me, is_mine, moderation_notice
// moderation_notice: 작성자에게만, 숨김 상태일 때만
{ "action_id": 55, "action_type": "hide", "reason": "욕설·비방", "appealable": true }
```

## 3. 계정·관계 (account)

| 메서드 | 경로 | 인증 | 상태 | 설명 |
|---|---|---|---|---|
| POST | /api/auth/signup | - | P0 | 회원가입(U01) |
| POST | /api/auth/login | - | P0 | 로그인(U02), 세션 쿠키 발급 |
| POST | /api/auth/logout | 회원 | P0 | 현재 세션 폐기 |
| GET | /api/auth/me | 회원 | P0 | 내 계정·역할·상태 |
| PATCH | /api/me/password | 회원 | P0 | 비밀번호 변경. 다른 세션은 모두 폐기(U03) |
| DELETE | /api/me | 회원 | P0 | 탈퇴 요청(U03) |
| GET | /api/users/{handle} | - | P0 | 공개 프로필(U04) |
| PATCH | /api/me/profile | 회원 | P0 | 내 프로필 수정 |
| GET | /api/users/{handle}/posts | - | P0 | 작성 글 목록 |
| GET | /api/users/{handle}/followers · /following | - | P0 | 팔로워·팔로잉 목록(U05) |
| PUT · DELETE | /api/users/{handle}/follow | 회원 | P0 | 팔로우·해제 |
| PUT · DELETE | /api/users/{handle}/block | 회원 | P0 | 차단·해제(U16) |
| GET | /api/me/blocks | 회원 | P0 | 차단 목록 |
| GET · PATCH | /api/me/privacy | 회원 | P1 | 맞춤형 광고 설정 `{ "personalized_ads": false }`(U28) |
| POST | /api/auth/password-reset | - | P1 | 재설정 메일 요청(메일 환경 확보 후) |

> 기획서 §5.5의 `PATCH /api/users/{handle}`은 가이드라인 §2의 "본인 리소스는 `/api/me/...`" 규칙에 맞춰 `PATCH /api/me/profile`로 바꿨습니다. 기획서 표도 같이 고칠지 확인이 필요합니다(Q-4).

### POST /api/auth/signup

요청
```json
{ "email": "user@example.com", "password": "********", "handle": "tmi_kim", "nickname": "김티엠아이",
  "agreements": [{ "type": "terms", "version": "2026-12" }, { "type": "privacy", "version": "2026-12" }] }
```

| 필드 | 규칙 |
|---|---|
| email | 이메일 형식, 최대 255자, 소문자로 정규화 |
| password | 8–64자(제안). 응답·로그에 남기지 않음 |
| handle | `^[a-z0-9_]{3,20}$` |
| nickname | 1–30자, 앞뒤 공백 제거 |
| agreements | terms·privacy가 모두 있어야 함 |

응답 `201`: `{ "handle": "tmi_kim", "nickname": "김티엠아이" }`. 가입하면 바로 로그인 상태로 할지는 Q-5에서 정합니다.
오류: 409 `EMAIL_TAKEN`·`HANDLE_TAKEN`, 422.
부수 효과: `users`·`profiles`·`terms_agreements`를 만들고, 같은 트랜잭션에서 outbox에 `account.created`를 씁니다.

### POST /api/auth/login

요청 `{ "email": "...", "password": "..." }`
응답 `200`: `Set-Cookie`와 함께 `GET /api/auth/me`와 같은 본문을 줍니다.

- 이메일이 없을 때와 비밀번호가 틀릴 때 모두 같은 401 `INVALID_CREDENTIALS`를 보냅니다. 계정 존재 여부를 드러내지 않기 위해서입니다.
- 실패하면 `auth.login_failed`(가명 `actor_key`, 실패 유형)를 수집합니다. N05 탐지에 씁니다.
- 탈퇴 계정은 401입니다. 정지 계정은 로그인은 허용하고 `status: "suspended"`·`suspended_until`을 응답에 넣습니다. 그래야 안전 센터에서 이의제기를 할 수 있습니다(U19).

### GET /api/auth/me

```json
{ "handle": "tmi_kim", "nickname": "김티엠아이", "email": "user@example.com",
  "role": "member", "status": "active", "personalized_ads": true, "suspended_until": null, "created_at": "2026-12-18T03:00:00Z" }
```
`email`은 본인 응답에만 들어갑니다.

### GET /api/users/{handle}

```json
{ "handle": "tmi_kim", "nickname": "김티엠아이", "bio": "소개", "avatar_url": null,
  "post_count": 12, "follower_count": 30, "following_count": 8,
  "followed_by_me": false, "blocked_by_me": false, "created_at": "2026-12-01T00:00:00Z" }
```
- 상대가 나를 차단했거나 탈퇴한 계정이면 404를 보냅니다.
- 내가 상대를 차단한 경우에는 프로필은 보이고, 글 목록은 빈 목록과 `blocked_by_me: true`를 줍니다.

### PUT /api/users/{handle}/follow

응답 `204`. 자기 자신이면 422 `SELF_FOLLOW`, 차단 관계가 있으면 403을 보냅니다. 실제로 관계가 바뀔 때만 `follow.created` 이벤트와 알림(P1)을 만듭니다.

### PUT /api/users/{handle}/block

응답 `204`. 같은 트랜잭션에서 양방향 팔로우를 지우고 `block.created`를 기록합니다. 피드·검색·댓글 목록에서 차단 상대가 서로 보이지 않습니다.

## 4. 콘텐츠 (content)

| 메서드 | 경로 | 인증 | 상태 | 설명 |
|---|---|---|---|---|
| POST | /api/posts | 회원 | **구현**(인증 없음) | 게시물 작성(U07) |
| GET | /api/posts | - | P0 | 최신 공개 글 목록(피드 latest와 같음) |
| GET | /api/posts/{id} | - | P0 | 상세(U09) |
| PATCH | /api/posts/{id} | 작성자 | **구현**(테스트 플래그) | 수정 |
| DELETE | /api/posts/{id} | 작성자 | **구현**(테스트 플래그) | 본인 삭제 → `status=deleted` |
| GET | /api/posts/{id}/comments | - | P0 | 댓글 목록(U10), 오래된 순 |
| POST | /api/posts/{id}/comments | 회원 | P0 | 댓글 작성 |
| PATCH · DELETE | /api/comments/{id} | 작성자 | P0 | 댓글 수정·삭제 |
| PUT · DELETE | /api/posts/{id}/like | 회원 | P0 | 좋아요·취소(U11) |
| GET | /api/tags/{name}/posts | - | P0 | 태그별 글(U12) |
| POST | /api/media | 회원 | P0 | 이미지 업로드(U08), multipart |
| DELETE | /api/media/{id} | 업로더 | P0 | 첨부 전 이미지 삭제 |
| PUT · DELETE | /api/posts/{id}/bookmark | 회원 | P1 | 북마크(U21) |
| GET | /api/me/bookmarks | 회원 | P1 | 내 북마크 |

### POST /api/posts

현재 구현: 요청 `{title, content}`, 응답 `201 {id, title, content}`, DB 오류 시 503. 인증과 작성자 연결은 아직 없습니다.

목표 계약(필드는 모두 추가 방식이므로 기존 프론트와 호환됩니다):
```json
{ "title": "오늘 점심", "content": "본문 #점심 #맛집", "tags": ["점심", "맛집"], "media_ids": [12, 13] }
```

| 필드 | 규칙 |
|---|---|
| title | 1–100자, 앞뒤 공백 제거(구현) |
| content | 1–2000자(구현) |
| tags | 선택, 최대 5개, 각 1–50자. 본문의 `#태그`와 합쳐 정규화(NFKC·소문자) |
| media_ids | 선택, 최대 4개. 본인이 올린 `status=uploaded` 미디어만 |

응답 `201`: `PostDetail`.
부수 효과: 한 트랜잭션에서 `posts`·`post_hashtags`·`media_assets.post_id`와 outbox `post.created`를 씁니다.
콘텐츠 탐지(M01·M07): 저장 후 규칙 탐지를 돌립니다. 확정되지 않은 의심 결과는 저장을 막지 않고, 응답의 `warnings: [{ "code": "SUSPECTED_ABUSE", "detail": "…" }]`로 수정을 안내합니다. 작성 전에 미리 경고할지는 Q-6에서 정합니다.

### GET /api/posts/{id}

응답 `200 PostDetail`. 다음 경우에는 404를 보냅니다.
- `deleted` 상태인 글
- `hidden` 상태인데 요청자가 작성자가 아닌 글
- 작성자와 요청자 사이에 차단 관계가 있는 글

작성자에게는 `moderation_notice`를 줍니다. 상세 열람 이벤트(`post.viewed`)는 프론트가 `POST /api/events`로 보냅니다.

### PATCH /api/posts/{id}

요청은 `title`·`content`·`tags`·`media_ids` 중 1개 이상입니다(구현: 빈 본문이면 422). 작성자가 아니면 403, 숨김 상태면 409 `INVALID_STATE`를 보냅니다. 수정하면 `version`이 1 오르고 `post.updated`가 기록되며 탐지를 다시 돌립니다.

### DELETE /api/posts/{id}

응답 `204`. 물리 삭제 대신 `status=deleted`·`deleted_at`을 채웁니다. 현재 구현은 행을 지우므로, 작성자 연결(ERD §4 이전 단계)과 함께 바꿉니다.

### 댓글

- `POST /api/posts/{id}/comments` `{ "content": "1–500자" }` → `201 { id, content, author, created_at, is_mine }`.
- 게시물이 `active`가 아니면 409 `INVALID_STATE`를 보냅니다.
- 목록은 오래된 순 커서입니다. 숨김·삭제 댓글은 자리만 남기고 `{"id": 9, "status": "deleted"}`로 표시합니다. 이 표시 방식은 화면과 맞춰야 합니다(Q-7).

### POST /api/media

`multipart/form-data`의 `file` 필드로 보냅니다. jpg·png·webp만 받고, 5MB 이하여야 합니다. 서버에서 형식을 확인하고 메타데이터를 제거합니다.
응답 `201`: `{ "id": 12, "url": "/media/…", "width": 1080, "height": 720, "status": "uploaded" }`.
24시간 안에 글에 붙지 않은 미디어는 정리 작업이 지웁니다. 영상(U22)은 P1이며 `kind=video`와 처리 상태 조회 API를 추가합니다.

## 5. 탐색·소통 (discovery)

| 메서드 | 경로 | 인증 | 상태 | 설명 |
|---|---|---|---|---|
| GET | /api/feed?tab=latest\|following | latest `-`, following `회원` | P0 | 홈 피드(U06) |
| GET | /api/feed/new-count?since_id= | - | P0 | 새 글 배너 수 |
| GET | /api/search?q=&scope=all\|posts\|users\|tags | - | P0 | 통합 검색(U13·U14) |
| GET | /api/trends/tags | - | P0 | 공개 인기 태그(U15) |
| GET | /api/trends/rising | - | P1 | 급상승 주제 |
| GET | /api/me/notifications | 회원 | P1 | 알림 목록(U20) |
| POST | /api/me/notifications/read | 회원 | P1 | `{ "ids": [...] }` 또는 `{ "all": true }` |
| GET · PUT | /api/me/notification-settings | 회원 | P1 | 알림 설정(U25) |
| GET · POST | /api/rooms | 회원 | P1 | 내 대화방·방 생성(U23) |
| POST | /api/rooms/{id}/invites · /accept · /leave | 회원 | P1 | 초대·수락·나가기 |
| GET | /api/rooms/{id}/messages?after_seq= | 멤버 | P1 | 누락 메시지 복구 |
| WS | /api/ws/rooms/{id} | 멤버 | P1 | 실시간 송수신 |

### GET /api/feed

- `tab=latest`: `status=active`인 전체 공개 글을 보여 줍니다.
- `tab=following`: 내가 팔로우한 사람과 내 글을 보여 줍니다.
- 두 탭 모두 차단 관계가 있는 작성자의 글은 빼고 `PostSummary` 목록과 커서를 줍니다.
- 상세를 보고 돌아왔을 때 스크롤 위치를 복원하는 것은 프론트 상태로 처리합니다(U06).
- (v0.2, P1) 응답에 `ads` 배열이 더해질 수 있습니다: `{"items": [...], "next_cursor": "…", "ads": [ /* AdSlot, §8.2 */ ]}`. `items`는 바뀌지 않으므로 광고를 모르는 구버전 프론트도 그대로 동작합니다.
- (v0.2) 실험 배정(§9)에 따라 정렬 방식이 달라질 수 있고, 이때 서버가 `experiment.exposed`를 기록합니다.

### GET /api/search

| 쿼리 | 규칙 |
|---|---|
| q | 1–50자, 공백·대소문자·유니코드 정규화 |
| scope | `all`(각 범위에서 상위 5개) 또는 `posts`·`users`·`tags`(커서 목록) |

```json
{ "search_id": "b3c1…uuid", "q": "점심", "scope": "posts",
  "counts": { "posts": 42, "users": 1, "tags": 2 },
  "items": [ /* PostSummary */ ], "next_cursor": "…" }
```
- `search_id`는 클릭 이벤트(`search.result_clicked`)를 검색과 잇는 데 씁니다(S11 클릭률).
- 검색 결과가 0건일 때는 `items: []`와 `suggestions: { "tags": [...] }`를 줍니다. 오류는 HTTP 오류로 보냅니다. 그래야 화면에서 0건과 실패를 구분할 수 있습니다(U14).
- 서버는 `search.completed`를 수집합니다. 이 이벤트에는 `keyword_id`만 넣고 원시 검색어는 넣지 않습니다(§4.6).
- (v0.2, P1) `scope=all`·`posts`·`tags` 응답에 문맥 광고 `ads`(최대 1개)가 붙을 수 있습니다.

### GET /api/trends/tags

`{ "items": [{ "name": "점심", "post_count_24h": 31 }], "computed_at": "…", "is_provisional": true }`
운영 검토를 통과한(`approved`) 태그만 보여 줍니다.

### WebSocket /api/ws/rooms/{id} (P1)

- 연결할 때 세션 쿠키와 `Origin`을 검사하고 멤버십을 확인합니다. 실패하면 close code 4401·4403을 보냅니다.
- 보내기: `{ "type": "send", "client_request_id": "uuid", "message_type": "text", "body": "…" }`
- 받기(저장된 뒤): `{ "type": "message", "seq": 120, "id": 9001, "sender": { … }, "body": "…", "created_at": "…" }`
- 같은 `client_request_id`를 다시 보내면 원래 `seq`로 응답합니다(중복 방지).
- FastAPI 2대 사이에서 메시지를 전달할 방법이 필요합니다(Q-3).

## 6. 데이터·통계 (insight)

| 메서드 | 경로 | 인증 | 상태 | 설명 |
|---|---|---|---|---|
| POST | /api/events | - (회원이면 actor 기록) | P0 | 열람·클릭 이벤트 수집 |
| GET | /api/admin/overview | 운영자·분석가·관리자 | P0 | 종합 대시보드 KPI(O01–O05) |
| GET | /api/admin/stats/{metric} | 분석가·관리자(운영자는 안전 지표만) | P0 | 지표 시계열 |
| GET | /api/admin/stats/search/keywords | 분석가·관리자 | P0 | 인기·급상승·무결과 키워드(S10·S11) |
| GET | /api/admin/stats/{metric}/export | 분석가·관리자 | P1 | CSV(C07) |
| GET | /api/admin/freshness | 운영자·분석가·관리자 | P0 | 집계 최신성(C06·O05) |

### POST /api/events

```json
{ "events": [
  { "event_type": "post.viewed", "object_id": 101, "screen": "post_detail", "client_ts": "2026-12-18T03:00:01Z" },
  { "event_type": "search.result_clicked", "search_id": "b3c1…", "object_type": "post", "object_id": 101, "rank": 3 }
] }
```
- 허용하는 `event_type`은 `feed.viewed`·`post.viewed`·`search.result_clicked`와 (v0.2) `ad.viewed`·`ad.clicked`·`experiment.exposed`뿐입니다. 서버가 바뀐 것을 확정하는 이벤트는 outbox로 기록하므로 여기서 받지 않습니다.
- `actor_key`는 서버가 세션에서 채웁니다. 본문에 사용자 ID가 있어도 무시합니다. `search_id`는 요청자가 실제로 한 검색인지 확인합니다.
- 한 번에 최대 20건까지 받습니다. 응답 `202 { "accepted": 2, "rejected": 0 }`. Kafka 전송에 실패하면 수집 실패 지표를 올리고 503을 보냅니다. 프론트는 다시 보내지 않고 버립니다(Q-8).

### GET /api/admin/stats/{metric}

| 쿼리 | 예 | 규칙 |
|---|---|---|
| from, to | `2026-12-11T15:00:00Z` | 필수. KST 경계는 프론트에서 UTC로 바꿔서 보냄(C01) |
| granularity | `hour`·`day` | 기간에 따라 허용 범위가 있음(C03) |
| compare | `previous`·`day_ago`·`week_ago` | 선택(C02) |
| group_by | `content_type`·`user_segment` 등 | 지표별 허용 목록(C04) |

```json
{ "metric": "dau", "granularity": "day", "unit": "users",
  "series": [{ "bucket": "2026-12-17T15:00:00Z", "value": 120, "is_provisional": false }],
  "compare": { "series": [ ... ], "change_pct": 12.5 },
  "freshness": { "computed_at": "…", "lag_seconds": 42 },
  "metric_version": 2, "quality_warning": null }
```
- 분모가 0이면 `value: null`을 줍니다(N/A). 비교 데이터가 없으면 `change_pct: null`이며 0%로 표시하지 않습니다(§4.5).
- `metric` 허용 값은 기획서 §4.4 S01–S15에 맞춰 지표 사전 상수로 관리합니다.
- (v0.2) `metric` 허용 값과 정의는 `metric_definitions`(§11)에서 읽습니다. `metric_version`은 계산에 쓴 정의 버전입니다. 관련 품질 검사가 실패하면 `quality_warning: {"check_id": "events_dup_rate", "since": "…"}`를 줍니다(DE05).
- (v0.2) `group_by=user_segment`의 값은 `new`·`regular`·`heavy`·`dormant`입니다(BA05).

## 7. 안전·운영 (ops)

| 메서드 | 경로 | 인증 | 상태 | 설명 |
|---|---|---|---|---|
| POST | /api/reports | 회원 | P0 | 신고(U17) |
| GET | /api/me/reports | 회원 | P0 | 내 신고 상태 |
| GET | /api/me/moderation | 회원 | P0 | 나에게 적용된 조치(U19) |
| POST | /api/appeals | 회원 | P0 | 이의제기(R05) |
| GET | /api/me/appeals | 회원 | P0 | 내 이의제기 상태 |
| GET | /api/admin/incidents | 운영자·관리자 | P0 | 검토 대기열(M05) |
| GET | /api/admin/incidents/{id} | 운영자·관리자 | P0 | 상세 근거(M06) |
| PATCH | /api/admin/incidents/{id} | 운영자·관리자 | P0 | 배정·상태 변경(R02) |
| GET | /api/admin/reports | 운영자·관리자 | P0 | 신고 목록(R01) |
| POST | /api/admin/actions | 운영자·관리자 | P0 | 조치(R03) |
| GET | /api/admin/appeals · PATCH /api/admin/appeals/{id} | 운영자·관리자 | P0 | 이의제기 처리 |
| GET | /api/admin/users · /api/admin/users/{handle} | 운영자·관리자 | P0 | 회원 검색·제재 내역(A01) |
| PATCH | /api/admin/users/{handle}/role | 관리자 | P0 | 역할 변경(A02) |
| GET · POST | /api/admin/policies | 조회 운영자·관리자, 생성 관리자 | P0(조회), P1(UI) | 탐지 정책(A03) |
| GET | /api/admin/audit | 관리자(운영자는 본인 기록) | P0 | 감사 로그(A05) |
| GET | /api/admin/search-keywords · PATCH …/{id} | 운영자·관리자 | P0 | 검색어 노출 심사(§4.6) |

### POST /api/reports

```json
{ "target_type": "post", "target_id": 101, "reason_code": "abuse", "detail": "선택, 500자" }
```
- 응답 `201 { "id": 77, "status": "received", "created_at": "…" }`.
- 같은 신고자가 같은 대상에 진행 중인 신고를 또 보내면 409 `DUPLICATE_REPORT`를 보냅니다. 빈도를 넘으면 429입니다.
- 자기 자신이나 자기 글을 신고하면 422입니다.
- 신고자 신원은 신고 대상자에게 절대 보이지 않습니다(R04).

### GET /api/admin/incidents

쿼리: `status`, `severity`, `source`, `rule_code`, `target_type`, `assignee=me|none`, `from`, `to`, `cursor`.
```json
{ "items": [{ "id": 3, "source": "anomaly_rule", "rule_code": "N01", "severity": "high", "status": "open",
  "target": { "type": "user", "handle": "spam_bot" }, "hit_count": 42, "report_count": 3,
  "detected_at": "…", "assignee": null }], "next_cursor": null }
```

### GET /api/admin/incidents/{id}

목록 필드에 다음을 더해서 줍니다.
- 탐지 근거: `policy { rule_code, version, window_seconds, threshold }`, `observed_value`, `evidence`
- 관련 신고 `reports[]`
- 이전 조치 `actions[]`
- `content_preview`: 민감 콘텐츠는 기본으로 `masked: true`를 줍니다. 원문은 `?reveal=true`로 요청할 때만 주고, 이 요청을 감사 로그에 남깁니다(M06).

### PATCH /api/admin/incidents/{id}

`{ "assignee": "me" | null, "status": "in_review" }`. 허용하는 상태 전이는 `open → in_review → (actioned|dismissed)`입니다. 그 밖의 전이는 409 `INVALID_STATE`입니다.

### POST /api/admin/actions

헤더 `Idempotency-Key`가 필요합니다.
```json
{ "incident_id": 3, "action_type": "suspend", "target_type": "user", "target_id": 501,
  "reason": "댓글 도배(N01) 확인", "expires_at": "2026-12-25T00:00:00Z" }
```

| action_type | 대상 | 효과 |
|---|---|---|
| warn | post·comment·user | 이용자 통지만 |
| hide · restore | post·comment | `status` hidden ↔ active |
| suspend · unsuspend | user | `users.status`·`suspended_until`, 세션 폐기 |
| dismiss | incident | 사건 기각 |

- `suspend`는 `expires_at`이 필수입니다. 영구 정지는 관리자만 할 수 있습니다(Q-9).
- 응답 `201 { "id": 55, "action_type": "suspend", "created_at": "…" }`.
- 같은 트랜잭션에서 다음을 처리합니다: 대상 상태 변경, 사건과 연결 신고 종결, `admin_audit_logs` 기록, outbox `moderation.action_applied`, 이용자 알림.

### POST /api/appeals

`{ "action_id": 55, "reason": "1–1000자" }`. 본인에게 적용된 조치만 받습니다. 이미 이의제기한 조치면 409입니다.
운영자는 `PATCH /api/admin/appeals/{id}`에 `{ "status": "upheld" | "reversed", "decision_note": "…" }`를 보냅니다. `reversed`이면 `restore`·`unsuspend` 조치를 자동으로 기록합니다.

### GET /api/admin/audit

쿼리: `actor`, `action`, `target_type`, `target_id`, `from`, `to`, `cursor`. 응답 항목은 `{ id, actor, action, target, before_state, after_state, reason, request_id, created_at }`입니다. 수정·삭제 API는 두지 않습니다.

## 8. 광고 (ads, v0.2, P1)

가상 예산 자체 광고입니다(기획서 §4.15·§4.16). 실제 결제 API는 없습니다.

### 8.1 엔드포인트

| 메서드 | 경로 | 인증 | 설명 |
|---|---|---|---|
| (피드·검색 응답) | `ads` 필드 | - / 회원 | 광고 슬롯(AD03). 별도 호출 없이 붙여서 줌 |
| PUT | /api/ads/{creative_id}/hide | 회원 | 광고 숨기기(AD08) |
| GET | /api/ads/why?token= | 회원 | "이 광고가 보이는 이유"(AD08) |
| POST | /api/events | - / 회원 | `ad.viewed`·`ad.clicked` 수집(§6, `impression_token` 필수) |
| GET · POST | /api/admin/advertisers | 광고관리자·관리자 | 광고주 목록·등록(AD01) |
| GET · PATCH | /api/admin/advertisers/{id} | 광고관리자·관리자 | 광고주 조회·수정 |
| GET · POST | /api/admin/ad-campaigns | 광고관리자·관리자 | 캠페인 목록·등록 |
| GET · PATCH | /api/admin/ad-campaigns/{id} | 광고관리자·관리자 | 캠페인 수정(예산·기간·단가) |
| POST | /api/admin/ad-campaigns/{id}/submit · /pause · /resume · /end | 광고관리자·관리자 | 상태 전이 |
| POST | /api/admin/ad-campaigns/{id}/groups | 광고관리자·관리자 | 광고그룹 등록(지면·타겟·빈도 제한) |
| PATCH | /api/admin/ad-groups/{id} | 광고관리자·관리자 | 광고그룹 수정 |
| POST | /api/admin/ad-groups/{id}/creatives | 광고관리자·관리자 | 소재 등록 → 자동 탐지 + 심사 대기 |
| PATCH | /api/admin/ad-creatives/{id} | 광고관리자·관리자 | 소재 수정(다시 심사) |
| GET | /api/admin/ad-creatives?review_status=pending | 운영자·관리자 | 소재 심사 대기열(AD02) |
| PATCH | /api/admin/ad-creatives/{id}/review | 운영자·관리자 | 승인·반려 `{ "decision": "approved", "note": "…" }` |
| GET | /api/admin/ads/reports | 광고관리자·분석가·관리자 | 성과 리포트(AD06) |
| GET | /api/admin/ads/reports/export | 광고관리자·관리자 | CSV |

### 8.2 AdSlot (피드·검색 응답의 `ads` 항목)

```json
{ "slot_index": 5, "impression_token": "v1.eyJpIjoi…서명",
  "creative": { "id": 31, "headline": "겨울 사진 공모전", "body": "참여하고 굿즈 받기",
    "image_url": "/media/ad/31.webp", "landing": { "type": "profile", "handle": "tmi_photo" } },
  "label": "광고" }
```
- 서버는 광고를 응답에 넣을 때 `ad.served`를 기록하고, 빈도·페이싱 카운터를 올립니다.
- `impression_token`은 HMAC으로 서명한 값입니다. 노출 ID·소재·회원(비회원은 익명 키)·만료(30분)를 담습니다. 서명 키는 환경 변수로만 받습니다.
- 다음 경우에는 광고를 넣지 않습니다(브랜드 안전, AD04): 승인되지 않은 소재, 예산·기간·빈도 제한을 넘은 광고, 숨긴 소재, 광고주 계정과 차단 관계가 있는 경우, 승인되지 않은 트렌드 토픽 문맥, 신고 대기 글 바로 옆 칸.
- 맞춤형 광고를 끈 회원(`personalized_ads=false`)과 비회원에게는 문맥 타겟팅(검색어·태그 페이지)만 적용합니다.

### 8.3 광고 이벤트 (`POST /api/events`)

```json
{ "events": [
  { "event_type": "ad.viewed", "impression_token": "v1.…", "visible_ms": 1200 },
  { "event_type": "ad.clicked", "impression_token": "v1.…" }
] }
```
- 토큰 서명이 맞지 않거나, 만료됐거나, 요청 회원과 토큰 회원이 다르면 그 이벤트는 `rejected`로 세고 저장하지 않습니다.
- `ad.viewed`는 `visible_ms ≥ 1000`일 때만 가시 노출로 셉니다(프론트는 IntersectionObserver 50% 기준).
- 무효 클릭(같은 토큰 중복, 30초 안 반복, N09 대상 계정)은 Spark에서 걸러 `invalid_clicks`로 따로 셉니다(AD07).
- 전환(`ad.converted`)은 API로 받지 않습니다. Spark가 `follow.created`·`like.added`를 클릭과 7일 마지막 클릭 기준으로 연결해 만듭니다.

### 8.4 POST /api/admin/ad-campaigns

```json
{ "advertiser_id": 3, "name": "겨울 공모전", "objective": "engagement",
  "bid_type": "cpm", "bid_amount": 2000, "daily_budget": 50000, "total_budget": 500000,
  "starts_at": "2026-12-20T00:00:00Z", "ends_at": "2027-01-10T00:00:00Z" }
```
- 응답 `201`, `status: "draft"`.
- `submit`은 승인된 소재가 하나도 없으면 409 `NO_APPROVED_CREATIVE`를 보냅니다. 승인 소재가 있으면 시작 시각에 `active`가 됩니다.
- 예산·단가를 바꾸면 감사 로그에 남깁니다.

### 8.5 POST /api/admin/ad-campaigns/{id}/groups

```json
{ "placement": "feed", "frequency_cap_daily": 3, "use_interest": true,
  "targets": [{ "type": "tag", "name": "사진" }, { "type": "keyword", "keyword_id": 88 }, { "type": "segment", "value": "heavy" }] }
```
나이·성별·위치 타겟 필드는 없습니다. 보내면 422를 보냅니다(`extra="forbid"`).

### 8.6 GET /api/admin/ads/reports

| 쿼리 | 규칙 |
|---|---|
| level | `campaign`·`group`·`creative` |
| id | 선택. 없으면 전체 |
| from, to, granularity, compare | §6 통계 API와 같음 |

```json
{ "level": "campaign", "rows": [{ "id": 12, "name": "겨울 공모전",
  "served": 12000, "viewable": 8100, "clicks": 162, "invalid_clicks": 9, "ctr_pct": 2.0,
  "conversions": 21, "cvr_pct": 12.96, "spend": 16200, "cpm": 2000, "cpc": 100,
  "reach": 3100, "frequency": 2.61, "is_provisional": true }],
  "metric_version": { "ad_ctr": 1, "ad_cvr": 1 }, "freshness": { "computed_at": "…" } }
```
- 지표 정의는 기획서 §4.15 표와 `metric_definitions`를 따릅니다. 분모가 0이면 `null`입니다.
- 전환은 7일 귀속이 끝나기 전까지 잠정(`is_provisional: true`)입니다.

## 9. 실험 (experiments, v0.2, P1)

| 메서드 | 경로 | 인증 | 설명 |
|---|---|---|---|
| GET | /api/me/experiments | - / 회원 | 현재 배정된 변형과 설정 `{ "feed_ranking_v2": { "variant": "treatment_a", "config": {…} } }` |
| POST | /api/events | - / 회원 | `experiment.exposed { experiment_key, variant_key, screen }` |
| GET · POST | /api/admin/experiments | 분석가·관리자 | 실험 목록·등록(BA04) |
| GET · PATCH | /api/admin/experiments/{key} | 분석가·관리자 | 조회·수정(`draft`일 때만 수정 가능) |
| POST | /api/admin/experiments/{key}/start · /stop · /conclude | 분석가·관리자 | 상태 전이. `running` 중 설정 변경은 409 |
| GET | /api/admin/experiments/{key}/results | 분석가·관리자·광고관리자(소재 실험만) | 변형별 결과 |

### POST /api/admin/experiments

```json
{ "exp_key": "feed_ranking_v2", "title": "팔로잉 탭 정렬 개선", "hypothesis": "…",
  "surface": "feed", "traffic_pct": 50,
  "variants": [{ "key": "control", "weight_pct": 50 }, { "key": "treatment_a", "weight_pct": 50, "config": { "ranking": "engagement" } }],
  "metrics": [{ "metric_key": "feed_engagement_rate", "role": "primary", "mde": 0.02 },
              { "metric_key": "post_hide_rate", "role": "guardrail" }] }
```
- 변형 비율의 합이 100이 아니거나, 주요 지표가 1개가 아니면 422를 보냅니다.
- 배정: `hash(user_id + exp_key) mod 100 < traffic_pct`이면 참여하고, 다시 해시해서 변형을 고릅니다. 비회원은 배정하지 않습니다.

### GET /api/admin/experiments/{key}/results

```json
{ "exp_key": "feed_ranking_v2", "as_of": "2026-12-27", "srm": { "flag": false, "p_value": 0.41 },
  "variants": [
    { "key": "control", "exposed_users": 1520, "metrics": { "feed_engagement_rate": { "value": 0.181 } } },
    { "key": "treatment_a", "exposed_users": 1498, "metrics": { "feed_engagement_rate": { "value": 0.203, "lift_pct": 12.2, "ci": [3.1, 21.3], "p_value": 0.012 } } } ] }
```
`srm.flag`가 켜지면 결과 화면에 "배정 비율 이상, 결과 해석 보류"를 표시합니다.

## 10. 트렌드 분석 (trends, v0.2)

| 메서드 | 경로 | 인증 | 상태 | 설명 |
|---|---|---|---|---|
| GET | /api/trends/topics?period=day\|week | - | P0 | 승인된 트렌드 토픽(U29) |
| GET | /api/trends/topics/{id}/posts | - | P0 | 토픽 관련 공개 글(커서) |
| GET | /api/admin/trends/keywords | 운영자·분석가·관리자 | P0 | 키워드 트렌드(TR02) |
| GET | /api/admin/trends/topics | 운영자·분석가·관리자 | P0 | 토픽 목록과 심사 상태 |
| PATCH | /api/admin/trends/topics/{id} | 운영자·관리자 | P0 | 심사 `{ "review_status": "approved" }`(TR06) |
| GET | /api/admin/trends/keywords/{term}/related | 운영자·분석가·관리자 | P1 | 연관어(TR03) |
| GET | /api/admin/trends/gaps | 분석가·관리자 | P1 | 콘텐츠 갭(TR04) |
| GET | /api/admin/trends/reports?week=2026-W51 | 분석가·관리자 | P1 | 주간 리포트(TR07). `Accept: text/csv` 지원 |
| GET | /api/admin/trends/external?term=&from=&to= | 분석가·관리자 | P1 | 외부 트렌드 비교(TR08) |

### GET /api/admin/trends/keywords

쿼리: `source=content|search|both`, `from`, `to`, `granularity`, `sort=growth|volume|tfidf`, `limit`(최대 100).
```json
{ "items": [{ "term": "눈사람", "source": "content", "doc_count": 140, "unique_authors": 96,
  "growth_rate": 3.4, "tfidf_score": 0.82, "status": "rising", "topic_id": 17 }],
  "freshness": { "computed_at": "…", "is_provisional": true } }
```
- 고유 작성자가 5명 미만인 키워드는 결과에 나오지 않습니다(TR06).
- `status` 값: `rising`(§4.6 기준 충족), `new`(직전 0건), `insufficient`(표본 부족), `steady`.

### GET /api/trends/topics

`{ "items": [{ "id": 17, "label": "첫눈", "keywords": ["눈사람", "첫눈", "출근길"], "post_count": 210 }], "computed_at": "…" }`
`review_status=approved`인 토픽만 줍니다. 비승인 토픽 ID로 글 목록을 요청하면 404입니다.

### GET /api/admin/trends/gaps

`{ "items": [{ "term": "연말정산", "searches": 820, "posts": 12, "search_to_post_ratio": 68.3 }] }`. 검색어 노출 심사(§4.6)를 통과한 키워드만 줍니다.

## 11. 데이터 품질·지표 정의 (v0.2)

| 메서드 | 경로 | 인증 | 상태 | 설명 |
|---|---|---|---|---|
| GET | /api/admin/metrics | 운영자·분석가·광고관리자·관리자 | P1 | 지표 사전(DE06): 키·제목·단위·현재 버전·정의 설명 |
| GET | /api/admin/metrics/{key}/versions | 분석가·관리자 | P1 | 정의 변경 이력 |
| GET | /api/admin/freshness | 운영자·분석가·관리자 | P0 | (확장) 파이프라인별 최신성에 `quality` 필드 추가 |
| GET | /api/admin/data/assets | 분석가·관리자 | P1 | 데이터 카탈로그·거버넌스 등록부(DE08·DE10): 자산 키, 계층, 소유 서비스, 개인정보 등급, 보존 기간, 접근 역할 |
| POST | /api/admin/ask | 운영자·분석가·관리자 | P2 | AI 지표 질문하기(BA07) |

```json
{ "pipelines": [{ "name": "activity_stream", "last_event_at": "…", "computed_at": "…", "lag_seconds": 42,
  "quality": { "status": "warning", "failed_checks": ["events_dup_rate"], "since": "…" } }] }
```
- 품질 검사 상세·실행 이력·배치 실행 기록(`dq_check_runs`·`pipeline_runs`)은 Grafana 대시보드에서 봅니다(기획서 §4.11·§5.7). 관리자 API로 따로 노출하지 않습니다.
- 재처리·백필은 API가 아니라 배치 작업의 `--date`·`--from/--to` 인자로 실행합니다(DE04·DE07).

### GET /api/admin/trends/external (P1)

`{ "term": "연말정산", "provider": "naver_datalab", "series": [{ "day": "2026-12-10", "external_ratio": 64.2, "tmi_searches": 41, "tmi_posts": 3 }], "correlation": 0.71, "lead_days": 2 }`
- `external_ratio`는 상대 지수(기간 최댓값 100)입니다. 화면에서는 TMI 건수와 다른 축으로 그립니다.
- `lead_days`가 양수면 외부 관심이 TMI보다 그만큼 먼저 움직였다는 뜻입니다. 인과로 해석하지 않습니다.

### POST /api/admin/ask (P2)

요청 `{ "question": "지난주 신규 가입자의 D1 리텐션은?" }`
응답 `{ "answer": "…", "used": [{ "metric_key": "retention_d1", "metric_version": 1, "from": "…", "to": "…" }] }`
- LLM에 주는 도구는 지표 사전 조회와 통계 API 호출뿐입니다. 원시 이벤트·개인정보·회원 조치 API는 주지 않습니다.
- 질문과 사용한 지표는 감사 로그에 남깁니다. 모델·키 선택은 Q-14에서 정합니다.

## 12. 시스템 (구현)

| 메서드 | 경로 | 인증 | 응답 |
|---|---|---|---|
| GET | /api/health | - | `200 {"status": "ok", "server": "<hostname>"}`. HAProxy 헬스 체크와 Blue/Green 확인에 씀 |

시스템 지표(`/metrics` 등)는 Alloy가 수집하는 경로로, 관리자 API에 넣지 않습니다(기획서 §4.11). 노출 방식은 인프라 담당 서비스가 정합니다.

## 13. 서비스별 담당 범위

개발 단위(기능 ID)와 마이그레이션 순서는 [SNS 백엔드 기능 분할](sns-backend-features.md)에 있습니다.

| 서비스 | 이 문서의 절 | 백엔드 모듈(`backend/app/modules/`) |
|---|---|---|
| 계정·관계 | §3 | auth·users(추가 예정) |
| 콘텐츠 | §4 | posts·media |
| 탐색·소통 | §5, §8.2 광고 서빙, §9 배정 적용, §10 공개 토픽 | search·notifications·chat·ads(서빙) |
| 데이터·통계 | §6, §8.3·§8.6 광고 측정·리포트, §9 결과, §10 키워드·갭·리포트, §11 | events·analytics·experiments·trends |
| 안전·운영 | §7, §8.1 광고 관리·소재 심사, §10 토픽 심사 | moderation·admin·ads(관리) |

## 14. 결정이 필요한 사항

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
