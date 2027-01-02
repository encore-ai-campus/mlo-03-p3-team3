# TMI 사용자 서비스 API 명세서 초안 (v0.3)

[SNS OpenAPI](http://localhost:18000/docs)와 [앱에 등록된 라우터](../../services/sns/backend/tmi_sns/main.py)에서 현재 호출 가능한 API를 확인하세요. 기본 주소는 [로컬 Compose](../../infra/local/README.md)를 기준으로 합니다.

## 구현된 요청 예시

| 요청 | 로그인 조건과 결과 | 구현 |
| --- | --- | --- |
| `GET /api/feed?tab=latest` | 비회원도 최신 글을 조회할 수 있습니다. `recommended`도 공개하며 `following`에는 로그인이 필요합니다. | [피드](../../services/sns/backend/tmi_sns/modules/feed/router.py) |
| `POST /api/media?purpose=post` | 로그인한 활성 회원이 `multipart/form-data`의 `file`에 사진을 첨부합니다. 성공하면 `201`과 미디어 ID를 받습니다. | [미디어](../../services/sns/backend/tmi_sns/modules/media/router.py) |
| `POST /api/posts` | 활성 회원이 제목과 본문을 전송합니다. 본인이 올린 사진은 `media_ids`에 최대 4개까지 넣을 수 있습니다. | [게시글 작성 예제](../post-create.md) |
| `GET /api/rooms` | 현재 회원의 채팅방 목록입니다. 세션이 없으면 `401`을 반환합니다. | [채팅](../../services/sns/backend/tmi_sns/modules/chat/router.py) |

## 설계안 읽는 방법

아래 표의 `P0`·`P1`은 개발 우선순위입니다. 설계 예시에는 구현 예정인 계약도 포함합니다. 호출 전 경로와 메서드를 OpenAPI에서 찾고, 요청·응답 예시는 해당 경로의 스키마와 대조하세요.

> 상태: **초안**. 회원이 쓰는 SNS 기능의 엔드포인트입니다. 사용자 서비스 백엔드가 구현하고 사용자 서비스 프론트가 호출합니다.
> 표기(§0)·공통 규칙(§1: 인증·커서·오류·멱등성·빈도 제한)·공통 스키마(§2)는 [공통 규칙](api-spec.md)을 따릅니다. 관리자 페이지용 `/api/admin/*`는 [관리자 API](api-spec-admin.md)에 있습니다.
> 테이블은 [확정 ERD v0.2](erd.md)을 봅니다.

## 1. 계정·관계 (account)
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
| GET · POST · PATCH | /api/me/business-profile | 회원 | **구현** | 광고용 계정 정보 조회·전환·수정(#220) |
| GET | /api/users/{handle}/posts | - | P0 | 작성 글 목록. 본인에게는 숨김 글도 `status: "hidden"`으로 보임, 내가 차단한 상대는 빈 목록 |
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
{ "handle": "tmi_kim", "nickname": "김티엠아이", "avatar_url": null, "email": "user@example.com",
  "role": "member", "status": "active", "account_type": "personal", "personalized_ads": true, "suspended_until": null, "created_at": "2026-12-18T03:00:00Z" }
```
`email`은 본인 응답에만 들어갑니다. `account_type`은 `personal`·`business`·`creator` 중 하나입니다.

### GET /api/users/{handle}

```json
{ "handle": "tmi_kim", "nickname": "김티엠아이", "bio": "소개", "avatar_url": null,
  "post_count": 12, "follower_count": 30, "following_count": 8,
  "followed_by_me": false, "blocked_by_me": false, "business": null, "created_at": "2026-12-01T00:00:00Z" }
```
- 광고용 계정이면 `business`는 `{ "type": "business", "category": "photographer", "website": "https://…", "contact": { "email": "…", "phone": null } }`입니다. 본인이 숨긴 카테고리는 `null`입니다. `contact`는 본인이 켰고 값이 있을 때 로그인한 사람에게만 줍니다.
- 상대가 나를 차단했거나 탈퇴한 계정이면 404를 보냅니다.
- 내가 상대를 차단한 경우에는 프로필은 보이고, 글 목록은 빈 목록과 `blocked_by_me: true`를 줍니다.

### PATCH /api/me/profile

`nickname`, `bio`, `avatar_media_id` 중 바꿀 항목을 보냅니다. `POST /api/media?purpose=profile`로 이미지를 올린 뒤 응답의 `id`를 `avatar_media_id`로 보내면 사진이 연결됩니다. `null`을 보내면 기본 아바타로 돌아갑니다.

본인이 올린 미첨부 이미지만 연결할 수 있습니다. 응답 `200`은 공개 프로필과 같은 형식이고, 등록한 사진의 작은 이미지 URL을 `avatar_url`로 돌려줍니다. 사진을 바꾸거나 제거하면 이전 사진 연결과 파일을 정리합니다.

### /api/me/business-profile

로그인한 본인 계정에만 적용합니다. 전환과 수정은 정지 회원이 할 수 없습니다(403).

```json
{ "type": "business", "category": "photographer", "show_category": true,
  "public_email": "hello@example.com", "public_phone": null, "website": "example.com", "show_contact": true }
```

| 필드 | 규칙 |
|---|---|
| type | `business`·`creator` |
| category | `photographer`(사진작가), `cafe_restaurant`(카페·음식점), `fashion`(의류·잡화), `workshop`(공방·클래스), `local_shop`(지역 가게), `writer`(작가·블로거), `musician`(음악가), `education`(교육), `nonprofit`(비영리 단체), `etc`(기타) |
| show_category, show_contact | 기본값은 `true`, `false` |
| public_email, public_phone, website | 선택. 빈 값은 `null`로 저장. 로그인 이메일을 대신 넣지 않음 |
| public_phone | 숫자·공백·`-`·`()` 7–20자. 맨 앞에 `+` 가능 |
| website | `http`·`https`만. 앞부분이 없으면 `https://`를 붙임. 최대 255자 |

- `POST`: `201`. 이미 전환했으면 409 `ALREADY_BUSINESS`.
- `PATCH`: 바꿀 항목만 보냅니다. `200`.
- `GET`·`PATCH`: 전환하지 않았으면 404. 응답은 위 필드에 `created_at`, `updated_at`을 더한 값입니다.

### PUT /api/users/{handle}/follow

응답 `204`. 자기 자신이면 422 `SELF_FOLLOW`, 차단 관계가 있으면 403을 보냅니다. 실제로 관계가 바뀔 때만 `follow.created` 이벤트와 알림(P1)을 만듭니다.

### PUT /api/users/{handle}/block

응답 `204`. 같은 트랜잭션에서 양방향 팔로우를 지우고 `block.created`를 기록합니다. 피드·검색·댓글 목록에서 차단 상대가 서로 보이지 않습니다.

## 2. 콘텐츠 (content)
| 메서드 | 경로 | 인증 | 상태 | 설명 |
|---|---|---|---|---|
| POST | /api/posts | 회원 | **구현**(인증 없음) | 게시물 작성(U07) |
| GET | /api/posts | - | P0 | 최신 공개 글 목록(피드 latest와 같음) |
| GET | /api/posts/{id} | - | P0 | 상세(U09) |
| PATCH | /api/posts/{id} | 작성자 | **구현**(테스트 플래그) | 수정 |
| DELETE | /api/posts/{id} | 작성자 | **구현**(테스트 플래그) | 본인 삭제 → `status=deleted` |
| GET | /api/posts/{id}/comments | - | P0 | 원댓글 목록(U10), 오래된 순 |
| GET | /api/comments/{id}/replies | - | P1 | 원댓글 하나의 답글 목록, 오래된 순 |
| POST | /api/posts/{id}/comments | 회원 | P0 | 댓글 작성 |
| PATCH · DELETE | /api/comments/{id} | 작성자 | P0 | 댓글 수정·삭제 |
| PUT · DELETE | /api/posts/{id}/like | 회원 | P0 | 좋아요·취소(U11) |
| GET | /api/tags/{name}/posts | - | P0 | 태그별 글(U12) |
| POST | /api/media | 회원 | P0 | 이미지 업로드(U08), multipart |
| DELETE | /api/media/{id} | 업로더 | P0 | 첨부 전 이미지 삭제 |
| PUT · DELETE | /api/posts/{id}/bookmark | 회원 | P1 | 북마크(U21) |
| GET | /api/me/bookmarks | 회원 | P1 | 내 북마크 |
| PUT · DELETE | /api/posts/{id}/repost | 회원 | P1 | 리포스트(#729) |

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
| background_color | 선택, `#rrggbb`. 사진 없는 글의 카드 배경색. 없으면 `null`(기본색). 글자색은 화면이 밝기로 정함 |

응답 `201`: `PostDetail`.
부수 효과: 한 트랜잭션에서 `posts`·`post_hashtags`·`media_assets.post_id`와 outbox `post.created`를 씁니다.
콘텐츠 탐지(M01·M07): 저장 후 규칙 탐지를 돌립니다. 확정되지 않은 의심 결과는 저장을 막지 않고, 응답의 `warnings: [{ "code": "SUSPECTED_ABUSE", "detail": "…" }]`로 수정을 안내합니다. 작성 전에 미리 경고할지는 Q-6에서 정합니다.

### GET /api/posts

로그인 없이 공개 게시글 목록을 조회할 수 있습니다. 등록 시각 내림차순으로 정렬하고, 등록 시각이 같으면 ID 내림차순으로 정렬합니다. 숨김·삭제된 글과 로그인한 요청자와 차단 관계인 작성자의 글은 목록에서 제외합니다.

- `limit`은 기본 20건이며 1–50건을 지정할 수 있습니다. 다음 페이지를 조회하려면 앞선 응답의 `next_cursor`를 `cursor`로 전달합니다.
- 응답은 `200 { "items": [PostSummary, …], "next_cursor": "…" }`입니다. 조회할 글이 없으면 `{ "items": [], "next_cursor": null }`을 반환합니다.
- 잘못된 `limit`이나 `cursor`는 422를, DB를 사용할 수 없으면 503을 반환합니다.

### GET /api/posts/{id}

응답 `200 PostDetail`. 다음 경우에는 404를 보냅니다.
- `deleted` 상태인 글
- `hidden` 상태인데 요청자가 작성자가 아닌 글
- 작성자와 요청자 사이에 차단 관계가 있는 글

작성자에게는 `moderation_notice`를 줍니다. 상세 열람 이벤트(`post.viewed`)는 프론트가 `POST /api/events`로 보냅니다.

### PATCH /api/posts/{id}

요청은 `title`·`content`·`tags`·`media_ids`·`background_color` 중 1개 이상입니다(구현: 빈 본문이면 422). 작성자가 아니면 403, 숨김 상태면 409 `INVALID_STATE`를 보냅니다. 수정하면 `version`이 1 오르고 `post.updated`가 기록되며 탐지를 다시 돌립니다.
- 태그(구현): `content`나 `tags`가 요청에 있으면 새 본문의 `#태그`와 이번 요청의 `tags`로 다시 계산합니다. 수정 화면은 태그 입력값을 함께 보내야 합니다. 제목만 바꾸면 태그는 그대로입니다.

### DELETE /api/posts/{id}

응답 `204`. 물리 삭제 대신 `status=deleted`·`deleted_at`을 채웁니다. 현재 구현은 행을 지우므로, 작성자 연결(ERD §4 이전 단계)과 함께 바꿉니다.

### 댓글

- `POST /api/posts/{id}/comments` `{ "content": "1–500자", "reply_to_id": 12 }` → `201 { id, status, content, author, is_mine, parent_id, reply_count, created_at, updated_at }`.
- 답글: `reply_to_id`(선택)에 답글을 달 댓글이나 답글의 id를 넣습니다. 답글에 단 답글도 같은 원댓글 아래에 저장하고 `parent_id`는 항상 원댓글의 id입니다. 없거나 다른 게시물의 댓글이면 404, 그 댓글이나 원댓글이 삭제·숨김 상태면 409를 보냅니다.
- `GET /api/comments/{id}/replies`는 원댓글의 답글을 커서로 줍니다. 삭제한 답글과 차단 관계 작성자의 답글은 목록과 `reply_count`에서 뺍니다. 원댓글을 지우거나 숨겨도 답글은 남고, `comment_count`에는 답글도 포함합니다.
- 답글을 받은 사람에게 `reply` 알림이 가고, 켜고 끄는 설정은 `comment`를 따릅니다. 한 댓글로 한 사람에게 하나만, `reply` → `mention` → `comment` 순으로 보냅니다.
- 게시물이 `active`가 아니면 409 `INVALID_STATE`, 볼 수 없는 글(삭제·남의 숨김·차단 관계)이면 404를 보냅니다. 회원별 1분 20건까지입니다.
- 원댓글 목록은 오래된 순 커서입니다. 삭제 댓글(누구에게나)과 숨김 댓글(작성자 외)은 자리만 남기고 `content`·`author`를 `null`로 줍니다. `status`로 구분합니다(Q-7). 차단 관계 작성자의 댓글은 목록에서 뺍니다.
- `PATCH·DELETE /api/comments/{id}`: 작성자만(403), 숨김 댓글 수정은 409, 삭제하면 `comment_count`가 줄어듭니다(구현).

### 북마크 (P1, 구현)

- `PUT·DELETE /api/posts/{id}/bookmark` → `204`. 반복해도 결과가 같습니다. 볼 수 없는 글에 PUT하면 404, DELETE는 원본이 지워졌어도 됩니다.
- `GET /api/me/bookmarks?limit=&cursor=` → `PostPage`. 저장한 시각 최신순이고 본인만 봅니다. 지워진 글, 남의 숨김 글, 차단 관계 작성자의 글은 빠집니다.
- `PostSummary`·`PostDetail`에 `bookmarked_by_me`가 더해졌습니다(필드 추가만).
- `PUT·DELETE /api/posts/{id}/repost` → `204`. 반복해도 결과가 같습니다. 볼 수 없는 글에 PUT하면 404, 내 글과 광고 글은 409입니다. DELETE는 원본이 지워졌어도 됩니다. `PostSummary`·`PostDetail`의 `reposted_by_me`로 내가 리포스트했는지 알 수 있습니다.

### POST /api/media

`multipart/form-data`의 `file` 필드로 보냅니다. jpg·png·webp만 받고, 5MB 이하여야 합니다. 서버에서 형식을 확인하고 메타데이터를 제거합니다.
응답 `201`: `{ "id": 12, "url": "/media/…", "thumb_url": "/media/…_t480.webp", "width": 1080, "height": 720, "status": "uploaded" }`.
- 구현: 파일 내용으로 형식을 판별하고(확장자 무시), EXIF 회전을 적용한 뒤 메타데이터를 지워 WebP로 저장합니다. `url`은 상세용(가로 최대 1600px), `thumb_url`은 목록용(가로 최대 480px)이며 원본보다 크게 늘리지 않습니다. `width`·`height`는 상세용 크기입니다.
- 오류: 형식·손상·움직이는 사진 422, 5MB 초과 413, 해상도 초과(4천만 화소) 422, 미인증 401, 정지 회원 403, 저장소 미준비 503. 회원별 1분 20장.
- 쿼리 `purpose=profile`을 보내면 프로필 사진용 경로에 저장합니다. 기본값 `post`는 게시물 사진용 경로를 사용합니다.
- `DELETE /api/media/{id}` → `204`. 업로더 본인의 첨부 전 미디어만 지웁니다. 남의 것은 404, 이미 첨부된 것은 409입니다.
- 글에 붙으면 `PostDetail.media[]`에 `{ id, kind, url, thumb_url, width, height }`가 첨부 순서대로 나옵니다. 목록의 `thumbnail_url`과 `thumbnail_kind`는 첫 첨부 파일의 표시 URL과 종류(`image`·`video`)입니다. 로컬에서 작은 사진이 없으면 상세 URL을 사용합니다. [MinIO 모드](../minio-media.md)는 썸네일 요청 시 파생본이 없으면 상세본을 제공합니다. 영상은 원본 URL을 사용합니다. 글을 지우면 첨부 미디어도 지워집니다.
24시간 안에 글에 붙지 않은 미디어는 정리 작업이 지웁니다(미구현, BE-MED-03). 영상(U22)은 P1이며 `kind=video`와 처리 상태 조회 API를 추가합니다.

## 3. 탐색·소통 (discovery)
| 메서드 | 경로 | 인증 | 상태 | 설명 |
|---|---|---|---|---|
| GET | /api/feed?tab=latest\|following\|recommended | latest·recommended `-`, following `회원` | P0 | 홈 피드(U06), 추천(U26) |
| GET | /api/feed/new-count?since_id=&tab= | latest `-`, following `회원` | P0 | 새 글 배너 수 `{ "count": 0–99 }` |
| GET | /api/search?q=&scope=all\|posts\|users\|tags | - | P0 | 통합 검색(U13·U14) |
| GET | /api/search/corrections | - | P1 | 사전의 오타·띄어쓰기·동의어 제안 |
| GET | /api/search/autocomplete | - | P1 | 공개 검색어 접두어 자동완성 |
| GET | /api/search/reformulations | - | P1 | 무결과 검색의 공개 재검색어 제안 |
| GET | /api/trends/tags | - | P0 | 공개 인기 태그(U15) |
| GET | /api/trends/rising | - | P1 | 급상승 주제 |
| GET | /api/me/notifications | 회원 | P1 | 알림 목록(U20) |
| POST | /api/me/notifications/read | 회원 | P1 | `{ "ids": [...] }` 또는 `{ "all": true }` |
| GET · PUT | /api/me/notification-settings | 회원 | P1 | 알림 설정(U25) |
| GET · POST | /api/rooms | 회원 | P1 | 내 대화방·방 생성(U23) |
| DELETE | /api/rooms/{id} | 생성자 | P1 | 전송 내역이 없는 대화방 삭제 |
| POST | /api/rooms/{id}/invites · /accept · /leave | 회원 | P1 | 초대·수락·나가기 |
| GET | /api/rooms/{id}/messages?after_seq= | 멤버 | P1 | 누락 메시지 복구 |
| PATCH · DELETE | /api/rooms/{id}/messages/{message_id} | 보낸 회원 | P1 | 본문 수정·전송 취소 |
| WS | /api/ws/rooms/{id} | 멤버 | P1 | 실시간 송수신 |

### GET /api/feed

- `tab=latest`: `status=active`인 전체 공개 글을 보여 줍니다.
- `tab=following`: 내가 팔로우한 사람과 내 글을 보여 줍니다.
- `tab=recommended`: 인기 글, 팔로우한 사람의 글, 무작위 발굴 글을 섞어 최대 200개를 보여 줍니다. 커서 없이 부를 때마다 다시 섞고, 커서로 이어 받는 동안에는 순서가 유지됩니다. 내 글은 나오지 않습니다. 계산 방법은 [참고 기록](recommendation-reference.md)에 있습니다.
- 모든 탭에서 차단 관계가 있는 작성자의 글은 빼고 `PostSummary` 목록과 커서를 줍니다.
- 상세를 보고 돌아왔을 때 스크롤 위치를 복원하는 것은 프론트 상태로 처리합니다(U06).
- (v0.2, P1) 응답에 `ads` 배열이 더해질 수 있습니다: `{"items": [...], "next_cursor": "…", "ads": [ /* AdSlot, §6.2 */ ]}`. `items`는 바뀌지 않으므로 광고를 모르는 구버전 프론트도 그대로 동작합니다.
- (v0.2) 실험 배정(§7)에 따라 정렬 방식이 달라질 수 있고, 이때 서버가 `experiment.exposed`를 기록합니다.

### GET /api/search/reformulations

- `X-Search-Prefix`에 UTF-8 퍼센트 인코딩한 **전체 검색어**를 보냅니다. 통합 검색과 같은 규칙으로 정규화한 1–50자를 정확히 일치시킵니다.
- [한국 시간 어제 집계](../../data-pipelines/transforms/SEARCH_REFORMULATIONS_DAILY.md)에서 같은 회원이 5분 미만에 다른 말로 바꿔 찾은 방향별 고유 인원이 5명 이상이어야 합니다. 원래 말과 바꾼 말의 승인 상태 및 개인정보 의심 표현을 재확인합니다. 인원 내림차순, 검색어 번호 오름차순으로 최대 3개를 `{"items":["카페","라떼"]}`처럼 줍니다. 회원 정보, 검색 번호와 인원 수는 반환하지 않습니다.
- 회원·IP별 1분 60회로 통합 검색과 따로 제한합니다. `Cache-Control: no-store`를 사용합니다. SNS DB 계정에는 `tmi_admin.search_reformulations_daily`의 SELECT만 허용합니다. 집계가 없거나 표를 읽을 수 없으면 `{"items":[]}`를 줍니다. 제안 자체는 검색으로 기록하지 않습니다.
- 정상 응답이 0건인 화면에서 비슷한 공개 태그와 함께 표시합니다. 후보 하나를 선택할 때 새 검색을 한 번 요청합니다. 검색 중·오류 화면이나 해시태그 목록에서는 표시하지 않습니다.

### GET /api/search/autocomplete

- 제출 전 입력을 접근 로그의 URL에 남기지 않도록 `X-Search-Prefix` 헤더에 UTF-8 퍼센트 인코딩한 접두어를 보냅니다(`encodeURIComponent`). 통합 검색과 같은 규칙으로 정규화한 1–50자이며 `%`와 `_`도 문자 그대로 찾습니다. 예를 들어 `커`에는 `{"items": ["커피", "커피 맛집"]}`처럼 최대 5개를 반환합니다.
- 조회 시점에 승인된 검색어 중 연락처·주소 등 개인정보 의심 항목을 빼고, 직전 완료된 24개 시간대 중 한 시간이라도 고유 검색자 5명 이상인 항목만 표시합니다. 총 검색 횟수 내림차순, 시간당 최대 고유 검색자 수 내림차순, 검색어 오름차순입니다.
- 회원별 기록을 읽거나 검색 이벤트를 남기지 않습니다. 회원·IP별 1분 60회로 통합 검색·멘션과 별도로 제한합니다. 응답은 저장하지 않습니다(`Cache-Control: no-store`).
- SNS DB 계정에 `tmi_admin.search_hourly` 조회 권한이 필요합니다. 집계를 읽지 못하면 503을 반환하고 화면에서는 직접 검색을 유지합니다.

### GET /api/search/corrections

- `X-Search-Prefix` 헤더로 UTF-8 퍼센트 인코딩한 전체 검색어를 보냅니다. 통합 검색과 같은 규칙으로 정규화한 1–50자입니다. 회원·IP별 1분에 60회까지 별도로 허용합니다.
- 예를 들어 `겨울캠핑`에 `{"items":[{"word":"겨울 캠핑","kind":"spacing"}]}`을 반환합니다. 종류는 `typo`, `spacing`, `synonym` 중 하나입니다. 후보는 최대 한 개이고 공개 가능한 후보가 없으면 `{"items":[]}`입니다.
- 검색 이벤트와 검색 기록을 남기지 않습니다. 응답은 `Cache-Control: no-store`입니다. [사전 버전과 공개 조건](search-corrections.md)을 참고하세요.

### GET /api/search

기본 검색 엔진은 MariaDB입니다. [Elasticsearch 검색을 켜면](../../infra/elasticsearch/README.md) 정규화 후 2자 이상인 게시물 검색어로 제목과 본문에서 후보를 찾고, MariaDB에서 해당 글의 공개 상태·차단 관계·현재 문구를 확인합니다. 한 글자 검색은 MariaDB를 사용합니다. [회원·태그 검색](../../infra/elasticsearch/directory.md)은 별도 설정을 켠 경우에만 ES 후보를 조회하며, 장애나 후보 초과 시 해당 영역은 기존 SQL을 사용합니다. 게시물 검색에서 ES 장애나 부분 응답으로 결과를 확정할 수 없으면 `503 SERVICE_UNAVAILABLE`을 반환합니다.

| 쿼리 | 규칙 |
|---|---|
| q | 1–50자, 공백·대소문자·유니코드 정규화 |
| scope | `all`(각 범위에서 상위 5개) 또는 `posts`·`users`·`tags`(커서 목록) |
| sort | `latest`(기본) 또는 `popular`. `scope=posts`에만 적용하며, `popular`는 최신 일치 글 200개 안에서 정렬 |
| suggest | `true`와 `scope=users`를 함께 쓰면 멘션·채팅 상대 찾기용으로 처리하고 검색 통계와 횟수 제한을 분리 |

```json
{ "search_id": "b3c1…uuid", "q": "점심", "scope": "posts",
  "counts": { "posts": 42, "users": null, "tags": null }, "counts_capped": [],
  "items": [ /* PostSummary */ ], "next_cursor": "…" }
```
- `counts`는 요청한 범위만 100건까지 셉니다. 100건을 넘으면 값은 100이고 `counts_capped`에 범위 이름이 들어갑니다. 세지 않은 범위와 커서로 이어 받는 쪽은 `null`입니다.
- `search_id`는 클릭 이벤트(`search.result_clicked`)를 검색과 잇는 데 씁니다(S11 클릭률).
- 구현: `scope=all`이면 `items`는 빈 배열이고 `sections: { posts: [PostSummary], users: [UserSummary], tags: [{name, post_count}] }`(각 최대 5개)를 줍니다. `scope=tags`는 글 수 순 상위 `limit`개이며 커서가 없습니다. 게시물은 제목·본문 부분 일치, 회원은 handle 접두·닉네임 부분 일치, 태그는 접두 일치이고 `%`·`_`는 문자 그대로 찾습니다. 회원·IP별 1분 60회까지입니다.
- 검색 결과가 0건일 때는 `items: []`와 `suggestions: { "tags": [...] }`를 줍니다. 오류는 HTTP 오류로 보냅니다. 그래야 화면에서 0건과 실패를 구분할 수 있습니다(U14).
- 검색 화면은 선택 헤더 `X-Search-Visit`에 행동 수집용 `session_id`(UUID)를 보냅니다. 응답의 `tracking`은 `context` 문자열과 `posts`, `users`, `tags` 토큰 배열입니다. 각 배열 순서는 해당 `sections` 항목 또는 선택한 범위의 `items`와 같습니다.
- 처음 조회하면 결과가 0건이어도 `search.completed`를 남깁니다. 같은 검색에서 탭·정렬을 바꾸거나 다음 쪽을 받으면 직전 `tracking.context`를 `X-Search-Context`로 보냅니다. 변경만 `search.refined`로 남기고 커서 조회는 세지 않습니다. 같은 검색어를 다시 제출하면 문맥 헤더를 빼고 새로 시작합니다.
- 방문 번호나 서명 키가 없으면 `tracking`은 `null`입니다. 이때 후속 요청은 `X-Search-Context: -`로 표시합니다. 문맥이 만료되거나 유효하지 않으면 결과는 보여 주되 행동을 연결하지 않습니다. 헤더를 쓰지 않는 기존 클라이언트의 첫 쪽 기록 방식은 유지합니다.
- (v0.2, P1) `scope=all`·`posts`·`tags` 응답에 문맥 광고 `ads`(최대 1개)가 붙을 수 있습니다.

### GET /api/trends/tags

`{ "items": [{ "name": "점심", "post_count_24h": 31 }], "computed_at": "…", "is_provisional": true }`
서로 다른 작성자 5명 이상이 쓴 태그만 보여 주고, 반려된(`rejected`) 태그와 연락처·주소로 보이는 태그는 뺍니다. 로그인한 경우 양방향 차단 관계에 있는 작성자의 글을 제외한 뒤, 최근 24시간 공개 글 수와 순위를 계산합니다. 결과는 캐시하지 않습니다.

### 알림 (P1, 구현)

- 생성: 내 글의 댓글·좋아요·리포스트(끄기는 좋아요 설정을 따름), 나를 팔로우, 그룹 대화방 초대. 자기 행동, 꺼 둔 종류, 차단 관계는 만들지 않습니다. 같은 묶음(`like:post:{id}` 등)은 1행으로 합치고 `group_count`를 올리며, 이미 읽은 묶음이면 1부터 다시 셉니다.
- `GET /api/me/notifications?limit=&cursor=` → `{ "items": [{ "id", "type", "actor": UserSummary|null, "target_type", "target_id", "group_count", "read", "created_at" }], "next_cursor", "unread_count" }`. 최신순이고, 차단 관계 행위자의 알림은 뺍니다.
- `POST /api/me/notifications/read` `{ "ids": [...] }`(최대 100) 또는 `{ "all": true }` → `204`. 둘 다 보내거나 둘 다 없으면 422.
- `GET·PUT /api/me/notification-settings` → `{ "comment": true, "like": true, "follow": true, "invite": true }`. PUT은 바꿀 종류만 보내도 됩니다. 운영 조치(`moderation`) 알림은 끌 수 없습니다.

### 대화방·메시지 (P1, 구현)

- `POST /api/rooms`: 1:1 `{ "kind": "direct", "handles": ["상대"] }`, 그룹 `{ "kind": "group", "title": "선택 ≤50", "handles": [...] }`. 1:1은 같은 상대와의 방이 있으면 `200`으로 그 방을 다시 열고, 새로 만들면 `201`입니다. 그룹은 만든 사람만 `joined`, 나머지는 `invited`(초대 알림)이고 최대 20명(422 `ROOM_FULL`)입니다. 자기 자신은 422 `SELF_TARGET`, 차단 관계는 403입니다.
- `RoomResponse`: `{ id, kind, title, state, members: [{ user, state }], last_seq, unread_count, last_message, last_activity_at, can_delete }`. `last_activity_at`은 마지막 메시지 시각(없으면 방 생성 시각)이고 목록은 이 순서입니다. 읽지 않은 수는 `last_seq - last_read_seq`입니다.
- `GET /api/rooms`: 참여·초대 중인 방을 최근 대화 순으로(최대 100개). 차단 관계인 상대와의 1:1 방은 숨깁니다. `GET /api/rooms/{id}`: 방 하나.
- `POST /api/rooms/{id}/invites` `{ "handles": [...] }`(그룹만, 1:1은 409) · `/accept` · `/leave` → `204`. 나간 방과 남의 방은 404입니다.
- `DELETE /api/rooms/{id}` → `204`. 만든 회원이 참여 중이며 전송 내역이 없는 방(`can_delete: true`)을 모든 목록에서 제거하고 그룹 초대 알림을 정리합니다. 다른 회원은 403, 전송 내역이 있으면 409, 이미 삭제된 방은 404입니다.
- `GET /api/rooms/{id}/messages?after_seq=` → 그 뒤를 오래된 순으로(재접속 복구). `after_seq` 없이 부르면 최근 `limit`개, `before_seq=`로 위로 넘깁니다. 응답 `{ items: [MessageResponse], last_seq, has_more }`. `MessageResponse.client_request_id`는 보낼 때 쓴 요청 번호이며 전송을 취소한 메시지에도 남습니다. 초대 수락 전에는 403 `NOT_JOINED`입니다.
- `POST /api/rooms/{id}/messages` `{ client_request_id, message_type: "text"|"post_share", body, ref_id, reply_to_id }` → `201`(같은 요청 번호면 `200`과 해당 메시지의 현재 상태). WebSocket이 끊겼을 때 쓰고, 연결된 사람에게도 전달합니다.
- 답장: 보낼 때 `reply_to_id`(선택)에 원본 메시지 번호를 넣습니다. REST, 첨부, WebSocket이 같습니다. 같은 방의 메시지가 아니거나 차단 관계인 회원의 메시지면 404, 전송을 취소한 메시지면 409 `INVALID_STATE`입니다.
- `MessageResponse.reply_to`: 답장이 아니면 `null`, 답장이면 `{ id, seq, sender, message_type, body, ref_id }`입니다. `body`는 앞 100자입니다. 원본이 전송 취소되면 `message_type: "deleted"`, 차단 관계인 회원의 원본이면 `message_type: "hidden"`이고 둘 다 내용이 비어 있습니다.
- `POST /api/rooms/{id}/messages/attachment` → `201`과 메시지. `multipart/form-data`로 `file` 한 개, `client_request_id`, 선택 본문 `body`(1000자 이하), 선택 `reply_to_id`를 받습니다. JPEG·PNG·WebP 사진 최대 5 MiB, MP4 동영상 최대 20 MiB이며 파일 형식은 내용 기준으로 확인합니다. 동영상 재생은 브라우저가 지원하는 코덱에 따릅니다. 응답의 `message_type`은 `image` 또는 `video`, `ref_id`는 미디어 ID입니다. 같은 요청 번호를 다시 보내면 `200`과 저장된 메시지의 현재 상태를 돌려줍니다. 회원별 분당 최대 10건입니다.
- `GET·HEAD /api/rooms/{id}/messages/{message_id}/attachment` → 참여 중인 회원에게 사진·동영상을 제공합니다. 구간 요청(Range)을 지원합니다. 차단 관계, 삭제된 첨부, 다른 방 메시지는 404입니다. S3에서는 비공개 `chat/` 키로 저장합니다. 로컬에서는 `CHAT_MEDIA_ROOT`에 파일을 저장합니다. Blue/Green 백엔드에 같은 공유 디렉터리를 연결하고 공개 `MEDIA_ROOT` 경로와 분리합니다. 로컬 Compose는 별도 볼륨을 사용합니다.
- `PATCH /api/rooms/{id}/messages/{message_id}` `{ "body": "수정 내용" }` → `200`과 메시지. 보낸 회원이 텍스트 메시지를 수정하며 공백을 제거한 본문은 1–1000자입니다. 텍스트 이외 형식 및 이미 삭제한 메시지의 수정은 409입니다.
- `DELETE /api/rooms/{id}/messages/{message_id}` → `200`과 삭제 표시(`message_type: "deleted"`, 안내 문구, `ref_id: null`). 본문과 공유·첨부 참조를 지우고 순번·전송 시각·중복 요청 키를 유지합니다. 연결된 첨부 접근을 막고 저장소의 파일을 제거합니다. 반복 삭제에도 같은 결과를 줍니다. 타인이 보낸 메시지의 수정·삭제는 403, 다른 방에 속한 메시지나 존재하지 않는 메시지는 404입니다. 전송·수정·삭제는 회원별 10초 30건까지입니다.
- `POST /api/rooms/{id}/read` `{ "seq": 120 }` → `204`.
- `PUT /api/rooms/{id}/messages/{message_id}/reaction` `{ "reaction": "heart" }` → `200`. 참여 회원은 메시지당 공감 1개를 선택하거나 바꿉니다. `DELETE` 같은 경로로 취소합니다. 허용 값은 `heart`, `like`, `laugh`, `wow`, `sad`, `angry`, `question`(❓)이며 빈도는 회원별 10초 30건입니다. 응답과 메시지 목록에 `{ reactions: [{ reaction, count }], my_reaction }`가 포함됩니다. 삭제된 메시지와 차단 관계의 작성자 메시지는 404입니다. 차단 관계 사용자에게 받은 공감은 집계에서 제외합니다. 변경 시 `message_changed`를 보냅니다. 공감 테이블이 없거나 접근 권한이 없으면 메시지는 계속 조회되고, 공감 등록·취소 요청에는 503 `CHAT_REACTIONS_UNAVAILABLE`을 반환합니다.
- 1:1에서 상대가 나갔어도 새 메시지가 오면 상대 목록에 다시 보입니다. 정지 회원은 읽기만 됩니다.

### WebSocket /api/ws/rooms/{id} (P1)

- 연결할 때 세션 쿠키와 `Origin`을 검사하고 멤버십을 확인합니다. 실패하면 close code 4401·4403을 보냅니다. DB에 일시적으로 연결할 수 없으면 4503으로 닫습니다(잠시 후 재접속).
- 연결이 확인되면 서버가 먼저 `{ "type": "ready" }`를 보냅니다.
- 보내기: `{ "type": "send", "client_request_id": "uuid", "message_type": "text", "body": "…" }`. 답장이면 `"reply_to_id": 9000`을 더합니다.
- 받기(저장된 뒤): `{ "type": "message", "seq": 120, "id": 9001, "client_request_id": "uuid", "sender": { … }, "body": "…", "created_at": "…" }`
- 같은 `client_request_id`를 다시 보내면 원래 `seq`로 응답합니다(중복 방지).
- 웹 화면은 같은 `client_request_id`의 `message`를 받을 때까지 보낸 메시지를 보관합니다. 끊기면 다시 붙어 `ready`를 받고 `after_seq`로 저장된 대화를 확인한 뒤, 없는 것만 같은 번호로 보낸 순서대로 다시 보냅니다. 방을 옮겨도 남은 메시지를 마저 보내고, 새로고침하거나 창을 닫으려 하면 브라우저가 먼저 묻습니다.
- `error`로 거절된 메시지는 뒤의 메시지와 순서가 바뀌지 않도록 자동으로 다시 보내지 않습니다. 화면에 남겨 두고 회원이 다시 보내거나 지우게 합니다.
- 메시지 수정·삭제 시 `{ "type": "message_changed", "room_id": 1, "seq": 120 }`, 빈 방 삭제 시 `{ "type": "room_deleted", "room_id": 1 }`을 보냅니다. 웹 화면은 저장된 대화 내역을 다시 읽고 재접속 및 주기 조회로 다른 서버에서 생긴 변경도 반영합니다.
- 읽음: `{ "type": "read", "seq": 120 }`. 실패는 `{ "type": "error", "code", "detail", "client_request_id" }`로 받고, 방에서 나가거나 로그인이 풀리면 4403·4401로 닫힙니다.
- FastAPI 2대 사이에서 메시지를 전달할 방법이 필요합니다(Q-3). 구현은 같은 서버 연결끼리만 바로 전달하고, 다른 서버 연결은 `after_seq` 복구로 받습니다.

## 4. 행동 이벤트 수집 (insight)

| 메서드 | 경로 | 인증 | 상태 | 설명 |
|---|---|---|---|---|
| POST | /api/events | - (회원이면 actor 기록) | P0 | 열람·클릭 이벤트 수집 |

### POST /api/events

화면에서 생긴 행동을 모아 받습니다. 측정 방법과 필드의 뜻은 [사용자 행동 이벤트 명세](behavior-events.md)에, 형식 파일은 `contracts/events/`에 있습니다.

```json
{ "session_id": "0c9f…", "sent_at": "2026-12-23T03:00:00.000Z", "device": "mobile",
  "events": [ { "event_id": "5b0c…", "event_type": "post.viewed", "occurred_at": "2026-12-23T02:59:46.000Z",
                "payload": { "impression_id": "77ab…", "post_id": 101 } } ] }
```
- 구현한 `event_type`은 `post.exposed`·`post.viewed`·`video.watched`, 광고의 `ad.viewed`·`ad.exposed`·`ad.clicked`(§6.3), `search.result_clicked`입니다. 서버가 확정하는 이벤트(`like.added` 등)는 거절합니다.
- 검색 결과 클릭의 `payload`는 `{"result_token":"…"}`입니다. 서버가 해당 방문·계정에 발급한 토큰을 확인한 뒤에만 [검색 결과 정보](behavior-events.md#33-검색-행동)를 기록합니다. 토큰이나 대상 정보를 임의로 바꾸면 그 이벤트만 거절합니다.
- 응답은 `202 { "accepted": 19, "rejected": 1 }`입니다. 형식이 틀린 것, 보낸 시각보다 늦거나 하루보다 오래된 것은 그 이벤트만 거절합니다. 겉모양이 틀리면 전체가 422입니다.
- 한 번에 20건, 64KB까지입니다. 크기를 넘으면 413 `TOO_LARGE`, 회원(비회원은 IP)별 1분 30번을 넘으면 429입니다.
- `user_id`는 서버가 로그인 정보로 채웁니다. 본문에 넣으면 거절합니다. 기기 시계가 틀리면 `sent_at`과 받은 시각의 차이만큼 `occurred_at`을 옮깁니다.
- 전송 대기열이 가득 차면 503입니다. 화면은 **같은 `event_id`로** 최대 3번 다시 보냅니다.
- `KAFKA_BOOTSTRAP_SERVERS`가 있으면 `tmi.activity.recorded.v1` 토픽으로 보내고, 없으면 표준 출력에 남깁니다.
- `ACTIVITY_OUTBOX_ENABLED=1`에서는 같은 토픽으로 보내기 위해 이벤트를 Outbox에 커밋한 뒤 202를 반환합니다. DB 저장 실패는 503이며, 같은 이벤트 ID로 재시도할 수 있습니다. [발행 전환 절차](../../infra/debezium/README.md)

## 5. 신고·조치 확인·이의제기 (ops)

| 메서드 | 경로 | 인증 | 상태 | 설명 |
|---|---|---|---|---|
| POST | /api/reports | 회원 | P0 | 신고(U17) |
| GET | /api/me/reports | 회원 | P0 | 내 신고 상태 |
| GET | /api/me/moderation | 회원 | P0 | 나에게 적용된 조치(U19) |
| POST | /api/appeals | 회원 | P0 | 이의제기(R05) |
| GET | /api/me/appeals | 회원 | P0 | 내 이의제기 상태 |

### POST /api/reports

```json
{ "target_type": "post", "target_id": 101, "reason_code": "abuse", "detail": "선택, 500자" }
```
- 응답 `201 { "id": 77, "status": "received", "created_at": "…" }`.
- 같은 신고자가 같은 대상에 진행 중인 신고를 또 보내면 409 `DUPLICATE_REPORT`를 보냅니다. 빈도를 넘으면 429입니다.
- 자기 자신이나 자기 글을 신고하면 422입니다.
- 신고자 신원은 신고 대상자에게 절대 보이지 않습니다(R04).
- 구현: 회원 신고는 `target_id` 대신 `"target_handle": "tmi_kim"`을 보냅니다(경로에서 회원은 handle로 식별). 대상이 신고자에게 보이지 않으면(삭제·차단·탈퇴) 404, 자기 대상은 422 `SELF_REPORT`, 회원별 1시간 20건입니다. 정지 회원도 신고할 수 있습니다. 진행 중 중복은 앱 검사와 DB 유일 제약(`active_marker`, 마이그레이션 016)으로 막습니다.
- `GET /api/me/reports`: 내 신고 `{ id, target_type, target_id, reason_code, status, created_at, resolved_at }` 커서 목록.
- `GET /api/me/moderation`: 내 계정·글·댓글에 적용된 조치 `{ action_id, action_type, target_type, target_id, reason, expires_at, created_at, appealable, appeal_status }`. 처리자·신고자 신원은 넣지 않습니다. `warn`·`hide`·`suspend`이고 이의제기 전이면 `appealable: true`입니다.

### POST /api/appeals

`{ "action_id": 55, "reason": "1–1000자" }`. 본인에게 적용된 조치만 받습니다(남의 조치·없는 조치는 404). 이미 이의제기한 조치면 409 `DUPLICATE_APPEAL`, 이의제기 대상이 아닌 조치(`restore`·`unsuspend`·`dismiss`)는 409 `INVALID_STATE`입니다. 정지 회원도 이의제기할 수 있습니다.
처리 결과는 `GET /api/me/appeals`로 확인합니다. 운영자의 처리 API는 [관리자 API §2](api-spec-admin.md#2-운영-신고탐지조치-ops)에 있습니다.

## 6. 광고 노출 (ads, P1)

가상 예산 자체 광고입니다(기획서 §4.15·§4.16). 실제 결제 API는 없습니다. 캠페인·소재 관리와 성과 리포트는 [관리자 API §3](api-spec-admin.md#3-광고-관리-ads-p1)에 있습니다.

### 6.1 엔드포인트

| 메서드 | 경로 | 인증 | 설명 |
|---|---|---|---|
| (피드·검색 응답) | `ads` 필드 | - / 회원 | 광고 슬롯(AD03). 별도 호출 없이 붙여서 줌 |
| PUT | /api/ads/{creative_id}/hide | 회원 | 광고 숨기기(AD08) |
| GET | /api/ads/why?token= | 회원 | "이 광고가 보이는 이유"(AD08) |
| POST | /api/events | - / 회원 | `ad.viewed`·`ad.clicked` 수집(§4, `impression_token` 필수) |

### 6.2 AdSlot (피드·검색 응답의 `ads` 항목)

```json
{ "slot_index": 5, "impression_token": "v1.eyJpIjoi…서명",
  "creative": { "id": 31, "headline": "겨울 사진 공모전", "body": "참여하고 굿즈 받기",
    "image_url": "/media/ad/31.webp", "landing": { "type": "profile", "handle": "tmi_photo" } },
  "label": "광고" }
```
- 서버는 광고를 응답에 넣을 때 `ad.served`를 기록하고, 빈도·페이싱 카운터를 올립니다. 회원의 하루 빈도는 같은 광고를 30분 안에 다시 실을 때 올리지 않습니다. 새로 고침만으로 하루 횟수를 다 쓰지 않게 하려는 것이며, 그 사이 실린 광고는 횟수를 다 썼어도 나갑니다(#224).
- `impression_token`은 HMAC으로 서명한 값입니다. 노출 ID·소재·회원(비회원은 익명 키)·만료(30분)를 담습니다. 서명 키는 환경 변수로만 받습니다.
- 다음 경우에는 광고를 넣지 않습니다(브랜드 안전, AD04): 승인되지 않은 소재, 예산·기간·빈도 제한을 넘은 광고, 숨긴 소재, 광고주 계정과 차단 관계가 있는 경우, 승인되지 않은 트렌드 토픽 문맥, 신고 대기 글 바로 옆 칸.
- 맞춤형 광고를 끈 회원(`personalized_ads=false`)과 비회원에게는 문맥 타겟팅(검색어·태그 페이지)만 적용합니다.

구현(#224):
- `GET /api/feed`는 항상 `ads` 배열을 주고, 광고가 없으면 빈 배열입니다. **광고 카드를 그리는 화면만 `ads=true`로 요청합니다.** 넣는 순간 노출 수와 예산을 쓰므로, 탐색처럼 광고를 그리지 않는 화면은 요청하지 않습니다. 3번째 칸부터 글 5개마다 1개씩 넣고, 한 쪽에 같은 캠페인은 한 번만 넣습니다. 회원이 30분 안에 받은 광고는 맨 뒤 순서입니다.
- `GET /api/search?ads=true`는 통합·게시글 검색 첫 쪽에 글이 있을 때 맨 앞(`slot_index=1`)에 최대 한 개를 줍니다. 그 외에는 `ads: []`입니다. 광고를 표시할 화면만 요청합니다. 검색 순위, 결과 수, 커서는 그대로입니다.
- 검색 지면의 문맥 광고만 대상으로 하며 정규화한 검색어 또는 태그가 승인된 대상과 일치해야 합니다. 비회원과 맞춤형 광고를 끈 회원도 받을 수 있습니다. 광고 이벤트와 토큰에 검색어는 넣지 않습니다. 피드와 같은 캠페인 예산과 회원별 횟수 제한을 적용합니다.
- `slot_index`는 화면에서 광고가 놓일 칸 번호로 1부터 셉니다. 3이면 두 번째 글, 8이면 일곱 번째 글 다음입니다. 앞에 놓인 광고는 세지 않습니다.
- `landing`은 `{ "type": "profile"|"post"|"url", "handle", "post_id", "url", "link_type" }`입니다. `post_id`는 게시물 연결일 때만 있고, 광고주 자신의 공개 글이어야 합니다. `url`(https)과 `link_type`(`site`·`shop`·`recruit`·`event`)은 외부 주소일 때만 있고, 화면은 `link_type`으로 버튼 글자를 고릅니다.
- 타겟이 없는 광고는 비회원과 맞춤형 광고를 끈 회원에게도 나갑니다. 관심 태그 광고는 최근 30일에 좋아요를 누른 글의 태그로 고릅니다. 회원 절반은 A/B 비교 중이라, 그보다 앞에 남보다 자주 좋아요한 주제 5개까지의 광고를 둡니다(`AD_LIKE_RATIO_PERCENT`, [favorites.py](../../services/sns/backend/tmi_sns/modules/ads/favorites.py)). 맞춤형 광고를 켠 회원에게는 관심 태그가 맞는 광고, 타겟이 없는 광고, 나머지 관심 태그 광고 순서로 채우므로 활동이 없는 새 회원에게도 광고가 나갑니다. 자기 광고는 보이지 않습니다.
- 하루 예산은 한국 시간 기준으로 시간마다 고르게 풉니다. CPM 지출은 노출할 때, CPC 지출은 누를 때(§6.3) 반영합니다.
- 집행 상태·심사 결과가 바뀌면 최대 30초 뒤에 반영됩니다. 광고 처리에 실패하면 광고만 빠지고 피드는 정상 응답합니다.
- `PUT /api/ads/{creative_id}/hide`는 204입니다. 여러 번 보내도 같고, 없는 소재는 404입니다.
- `GET /api/ads/why`는 `{ "reason": "interest"|"general"|"context", "tag": "사진"|null, "message" }`를 줍니다. 위조·만료됐거나 다른 회원의 토큰이면 422 `INVALID_AD_TOKEN`입니다.
- 서명 키 환경 변수는 `IMPRESSION_SIGNING_KEY`(32자 이상)입니다. 비어 있으면 광고를 내보내지 않습니다. 서버 두 대에 같은 값을 넣어야 합니다.

### 6.3 광고 이벤트 (`POST /api/events`)

겉모양은 [§4](#post-apievents)와 같고, `payload`는 다음과 같습니다.

| `event_type` | `payload` |
|---|---|
| `ad.viewed` | `{ "impression_token": "v1.…", "visible_ms": 1000 }` |
| `ad.exposed` | `impression_token`과 `surface`, `position`, `nth`, 시간 필드([명세 §3.2](behavior-events.md#32-광고)) |
| `ad.clicked` | `{ "impression_token": "v1.…" }` |

- 토큰 서명이 맞지 않거나, 만료됐거나, 요청 회원과 토큰 회원이 다르면 그 이벤트는 `rejected`로 세고 저장하지 않습니다.
- 만료 뒤 2분까지는 받습니다. 화면이 모았다가 다시 보내는 시간입니다.
- `ad.viewed`는 끊기지 않고 1초 보였을 때만 보내고, `visible_ms`가 1000보다 작으면 거절합니다. 광고의 50%(242,500px² 이상이면 30%)가 보여야 합니다.
- CPC 캠페인이면 `ad.clicked`를 받을 때 단가를 예산에서 뺍니다(#286). 같은 노출은 한 번만 빼고, 같은 회원이 같은 소재를 30초 안에 다시 누르면 빼지 않습니다. 하루 예산과 총 예산을 넘지 않으며, 차면 다음 피드부터 나가지 않습니다. 빼지 못해도 응답은 202입니다.
- 무효 클릭(같은 토큰 중복, 30초 안 반복, N09 대상 계정)은 Spark에서 걸러 `invalid_clicks`로 따로 셉니다(AD07).
- 전환(`ad.converted`)은 API로 받지 않습니다. Spark가 `follow.created`·`like.added`를 클릭과 7일 마지막 클릭 기준으로 연결해 만듭니다.

## 7. 실험 배정 (experiments, P1)

| 메서드 | 경로 | 인증 | 설명 |
|---|---|---|---|
| GET | /api/me/experiments | - / 회원 | 현재 배정된 변형과 설정 `{ "feed_ranking_v2": { "variant": "treatment_a", "config": {…} } }` |
| POST | /api/events | - / 회원 | `experiment.exposed { experiment_key, variant_key, screen }` |

배정 규칙과 결과 조회는 [관리자 API §4](api-spec-admin.md#4-실험-관리-experiments-p1)에 있습니다.

## 8. 트렌드 공개 조회 (trends)

| 메서드 | 경로 | 인증 | 상태 | 설명 |
|---|---|---|---|---|
| GET | /api/trends/topics?period=day\|week | - | P0 | 승인된 트렌드 토픽(U29) |
| GET | /api/trends/topics/{id}/posts | - | P0 | 토픽 관련 공개 글(커서) |

### GET /api/trends/topics

`{ "items": [{ "id": 17, "label": "첫눈", "keywords": ["첫눈"], "post_count": 210 }], "computed_at": "…" }`
한국 시간 어제(`day`, 기본) 또는 오늘을 뺀 최근 7일(`week`)의 최신 일별 집계에서 주제와 검색어가 모두 승인된 항목을 최대 다섯 개 반환합니다. 빈 결과의 `computed_at`은 null입니다. 철회한 주제 ID로 글 목록을 요청하면 404입니다. [공개 조건과 글쓰기 동작](approved-writing-topics.md)을 참고하세요.

## 9. 시스템 (구현)
| 메서드 | 경로 | 인증 | 응답 |
|---|---|---|---|
| GET | /api/health | - | `200 {"status": "ok", "server": "<hostname>"}`. HAProxy 헬스 체크와 Blue/Green 확인에 씀 |

시스템 지표(`/metrics` 등)는 Alloy가 수집하는 경로로, 관리자 API에 넣지 않습니다(기획서 §4.11). 노출 방식은 인프라 담당 서비스가 정합니다.

## 광고주 서버

광고주 Vue와 같은 출처에서 기존 `POST /api/auth/login`, `POST /api/auth/logout`으로 인증한다. `GET /api/advertiser/campaigns`는 로그인 계정에 연결된 활성 광고주 이름(`advertiser`)과 최근 ID 순 캠페인 최대 50건(`items`의 `id`, `name`, `status`)을 반환한다. 미인증은 401, 정지되었거나 활성 광고주와 연결되지 않은 계정은 403이다.
