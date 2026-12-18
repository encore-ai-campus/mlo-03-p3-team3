# TMI 백엔드 API 명세서 초안 (v0.1)

> 상태: **초안**. 기획서 §5.5의 경로 제안을 요청·응답 단위로 구체화했습니다. 구현이 끝난 엔드포인트는 FastAPI `/docs`(OpenAPI)를 계약 원본으로 보고, 이 문서는 아직 구현하지 않은 계약과 화면 연결을 맡습니다.
> 근거: [기능 기획서 v0.5](../planning/tmi-service-spec.md) §3·§4·§5.5, [팀 가이드라인 §2](../team/guideline.md#2-api-계약-규칙), [ERD 초안](erd.md).
> 스택: FastAPI 0.168 · SQLAlchemy 2.1 · PyMySQL → MariaDB(InnoDB, utf8mb4).

## 0. 표기

| 표기 | 뜻 |
|---|---|
| 인증 `-` | 로그인 없이 호출 가능 |
| 인증 `회원` | 로그인 필요(`Depends(get_current_user)`). 정지 회원은 읽기만 허용하고, 쓰기는 403 `ACCOUNT_SUSPENDED` |
| 인증 `운영자`·`분석가`·`관리자` | `Depends(require_role(...))`. 상위 역할이 하위 권한을 자동으로 갖지 않으므로 엔드포인트마다 허용 역할을 적습니다 |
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
  "role": "member", "status": "active", "suspended_until": null, "created_at": "2026-12-18T03:00:00Z" }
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
- 허용하는 `event_type`은 `feed.viewed`·`post.viewed`·`search.result_clicked`뿐입니다. 서버가 바뀐 것을 확정하는 이벤트는 outbox로 기록하므로 여기서 받지 않습니다.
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
  "freshness": { "computed_at": "…", "lag_seconds": 42 } }
```
- 분모가 0이면 `value: null`을 줍니다(N/A). 비교 데이터가 없으면 `change_pct: null`이며 0%로 표시하지 않습니다(§4.5).
- `metric` 허용 값은 기획서 §4.4 S01–S15에 맞춰 지표 사전 상수로 관리합니다.

## 7. 안전·운영 (ops)

| 메서드 | 경로 | 인증 | 상태 | 설명 |
|---|---|---|---|---|
| POST | /api/reports | 회원 | P0 | 신고(U17) |
| GET | /api/me/reports | 회원 | P0 | 내 신고 상태 |
| GET | /api/me/moderation | 회원 | P0 | 나에게 적용된 조치(U19) |
| POST | /api/appeals | 회원 | P0 | 이의제기(R05) |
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

## 8. 시스템 (구현)

| 메서드 | 경로 | 인증 | 응답 |
|---|---|---|---|
| GET | /api/health | - | `200 {"status": "ok", "server": "<hostname>"}`. HAProxy 헬스 체크와 Blue/Green 확인에 씀 |

시스템 지표(`/metrics` 등)는 Alloy가 수집하는 경로로, 관리자 API에 넣지 않습니다(기획서 §4.11). 노출 방식은 인프라 담당 서비스가 정합니다.

## 9. 서비스별 담당 범위

| 서비스 | 이 문서의 절 | 백엔드 모듈(`backend/app/modules/`) |
|---|---|---|
| 계정·관계 | §3 | auth·users(추가 예정) |
| 콘텐츠 | §4 | posts·media |
| 탐색·소통 | §5 | search·notifications·chat |
| 데이터·통계 | §6 | events·analytics |
| 안전·운영 | §7 | moderation·admin |

## 10. 결정이 필요한 사항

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
