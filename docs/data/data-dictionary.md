# 데이터 사전: 실버 (초안)

실버 표 25개, 컬럼 256개입니다. 원천 컬럼은 [신규 설치 SQL](../../database/schema/install.sql)과 [이벤트 형식](../../contracts/events)에서 확인했습니다. 업무 DB의 컬럼은 [ERD](../design/erd.md)에 있습니다.

## 읽는 방법

| 칸 | 뜻 |
|---|---|
| NULL | 비어 있을 수 있는지. "아니오"인데 비었으면 [DQ-C01](quality-rules.md#완전성) |
| 원천 컬럼 | `payload.`이 붙으면 이벤트 내용, 없으면 이벤트 공통 필드나 DB 컬럼. "(계산)"은 그 컬럼으로 계산, "(메타)"는 저장할 때 붙인 값 |
| 규칙 | [표준화 규칙](standardization.md#1-공통-규칙) 번호 |
| 개인정보 | "가명"은 회원과 연결되는 번호. "확인 필요"는 글자에 개인정보가 섞일 수 있음 |

이메일, 비밀번호, 핸들, 닉네임, 연락처, 글·댓글·채팅 본문은 실버에 없습니다.

## 표 목록

| 표 | 원천 | 한 행 |
|---|---|---|
| [`events`](#cleanevents) | 이벤트 | 받아들인 이벤트 한 건(채팅 제외) |
| [`post_exposures`](#cleanpost_exposures) | 이벤트 | 글 하나가 화면에 한 번 보인 기록 |
| [`post_views`](#cleanpost_views) | 이벤트 | 글 상세를 한 번 연 기록 |
| [`video_watches`](#cleanvideo_watches) | 이벤트 | 동영상을 한 번 본 기록 |
| [`searches`](#cleansearches) | 이벤트 | 검색 한 번 |
| [`ad_events`](#cleanad_events) | 이벤트 | 광고 이벤트 한 건 |
| [`reactions`](#cleanreactions) | 이벤트 | 좋아요나 북마크를 켜거나 끈 기록 |
| [`relations`](#cleanrelations) | 이벤트 | 팔로우나 차단을 하거나 푼 기록 |
| [`post_changes`](#cleanpost_changes) | 이벤트 | 글이 한 번 바뀐 기록 |
| [`post_change_tags`](#cleanpost_change_tags) | 이벤트 | 바뀐 글에 달린 태그 하나 |
| [`comment_changes`](#cleancomment_changes) | 이벤트 | 댓글이 한 번 바뀐 기록 |
| [`account_events`](#cleanaccount_events) | 이벤트 | 가입이나 탈퇴 한 건 |
| [`safety_events`](#cleansafety_events) | 이벤트 | 신고, 조치, 이의제기 한 건 |
| [`users`](#cleanusers) | DB 복사본 | 그날의 회원 한 명 |
| [`posts`](#cleanposts) | DB 복사본 | 그날의 글 하나 |
| [`comments`](#cleancomments) | DB 복사본 | 그날의 댓글 하나 |
| [`hashtags`](#cleanhashtags) | DB 복사본 | 그날의 태그 하나 |
| [`post_hashtags`](#cleanpost_hashtags) | DB 복사본 | 그날 글에 달린 태그 하나 |
| [`search_keywords`](#cleansearch_keywords) | DB 복사본 | 그날의 검색어 하나 |
| [`advertisers`](#cleanadvertisers) | DB 복사본 | 그날의 광고주 하나 |
| [`ad_campaigns`](#cleanad_campaigns) | DB 복사본 | 그날의 캠페인 하나 |
| [`ad_groups`](#cleanad_groups) | DB 복사본 | 그날의 광고그룹 하나 |
| [`ad_creatives`](#cleanad_creatives) | DB 복사본 | 그날의 소재 하나 |
| [`ad_clicks`](#cleanad_clicks) | DB 복사본 | 그날까지 과금을 판단한 클릭 하나 |
| [`ad_transactions`](#cleanad_transactions) | DB 복사본 | 그날까지의 광고비 거래 하나 |

## 1. 이벤트에서 만드는 표

### `clean.events`

- **한 행:** 받아들인 이벤트 한 건(채팅 제외)
- **기본키:** `event_id`
- **원천:** 채팅을 뺀 모든 이벤트. 종류는 [브론즈](bronze.md#2-이벤트)

| 컬럼 | 타입 | NULL | 원천 컬럼 | 규칙 | 뜻 | 개인정보 |
|---|---|---|---|---|---|---|
| `event_id` | STRING | 아니오 | `event_id` | S03 | 이벤트 번호. 중복을 거르는 기준 | 없음 |
| `event_type` | STRING | 아니오 | `event_type` | S06 | 이벤트 종류 | 없음 |
| `occurred_at` | TIMESTAMP | 아니오 | `occurred_at` | S04 | 일어난 시각(UTC) | 없음 |
| `schema_version` | INT | 아니오 | `schema_version` | S02 | 이벤트 형식의 버전 | 없음 |
| `event_seq` | BIGINT | 예 | `event_seq` | S02 | Outbox 순번. 같은 대상의 최신 판단에 씀. Outbox를 거치지 않으면 NULL | 없음 |
| `received_at` | TIMESTAMP | 예 | `received_at` | S04 | 서버가 받은 시각. FastAPI가 바로 보낸 이벤트만 있음 | 없음 |
| `session_id` | STRING | 예 | `session_id` | S03 | 이용 단위 번호. 화면이 보낸 이벤트만 있음 | 가명 |
| `device` | STRING | 예 | `device` | S06 | `mobile`, `desktop`. 화면이 보낸 이벤트만 있음 | 없음 |
| `aggregate_type` | STRING | 아니오 | `aggregate_type` | S06 | 대상 종류 | 없음 |
| `aggregate_id` | BIGINT | 아니오 | `aggregate_id` | S02 | 대상 번호. 대상이 회원이면 회원 번호 | 가명 |
| `is_simulated` | BOOLEAN | 아니오 | (계산) `session_id` | S07 | `session_id`가 `feed0257`로 시작하면 true | 없음 |
| `source_topic` | STRING | 아니오 | (메타) `topic` | S01 | 온 토픽. 브론즈로 되짚는 용도 | 없음 |
| `source_partition` | INT | 아니오 | (메타) `partition` | S02 | 온 파티션 | 없음 |
| `source_offset` | BIGINT | 아니오 | (메타) `offset` | S02 | 온 위치 | 없음 |
| `dt` | DATE | 아니오 | (계산) `occurred_at` | S05 | 한국 시간 날짜. 파티션 | 없음 |

### `clean.post_exposures`

- **한 행:** 글 하나가 화면에 한 번 보인 기록
- **기본키:** `event_id`
- **원천:** `post.exposed`

| 컬럼 | 타입 | NULL | 원천 컬럼 | 규칙 | 뜻 | 개인정보 |
|---|---|---|---|---|---|---|
| `event_id` | STRING | 아니오 | `event_id` | S03 | 이벤트 번호 | 없음 |
| `occurred_at` | TIMESTAMP | 아니오 | `occurred_at` | S04 | 일어난 시각(UTC) | 없음 |
| `session_id` | STRING | 아니오 | `session_id` | S03 | 이용 단위 번호. 30분 규칙이 아니라 화면이 만든 값 | 가명 |
| `device` | STRING | 아니오 | `device` | S06 | `mobile`, `desktop` | 없음 |
| `user_id` | BIGINT | 예 | `payload.user_id` | S02 | 행동한 회원. 비회원이면 NULL | 가명 |
| `impression_id` | STRING | 아니오 | `payload.impression_id` | S03 | 노출 번호 | 없음 |
| `post_id` | BIGINT | 아니오 | `payload.post_id` | S02 | 글 번호 | 없음 |
| `content_type` | STRING | 아니오 | `payload.content_type` | S06 | `text`, `image`, `video` | 없음 |
| `surface` | STRING | 아니오 | `payload.surface` | S06 | 본 곳. `home_*`는 피드, `post_detail`은 상세 | 없음 |
| `feed_position` | INT | 예 | `payload.position` | S01 | 피드에서 몇 번째 글인지. 1부터 | 없음 |
| `exposure_nth` | INT | 아니오 | `payload.nth` | S01 | 같은 이용 단위에서 이 글을 몇 번째로 봤는지 | 없음 |
| `visible_ms` | INT | 아니오 | `payload.visible_ms` | S08 | 보인 시간 합계 | 없음 |
| `max_continuous_ms` | INT | 아니오 | `payload.max_continuous_ms` | S08 | 가장 길게 이어서 보인 시간 | 없음 |
| `primary_ms` | INT | 아니오 | `payload.primary_ms` | S08 | 화면에서 가장 크게 보인 시간 | 없음 |
| `max_visible_ratio` | DECIMAL(5,4) | 아니오 | `payload.max_ratio` | S08 | 가장 많이 보인 비율. 0~1 | 없음 |
| `exit_reason` | STRING | 아니오 | `payload.exit_reason` | S06 | 끝난 이유. `scroll`, `navigate`, `hidden`, `removed` | 없음 |
| `dt` | DATE | 아니오 | (계산) `occurred_at` | S05 | 한국 시간 날짜. 파티션 | 없음 |

### `clean.post_views`

- **한 행:** 글 상세를 한 번 연 기록
- **기본키:** `event_id`
- **원천:** `post.viewed`

| 컬럼 | 타입 | NULL | 원천 컬럼 | 규칙 | 뜻 | 개인정보 |
|---|---|---|---|---|---|---|
| `event_id` | STRING | 아니오 | `event_id` | S03 | 이벤트 번호 | 없음 |
| `occurred_at` | TIMESTAMP | 아니오 | `occurred_at` | S04 | 일어난 시각(UTC) | 없음 |
| `session_id` | STRING | 아니오 | `session_id` | S03 | 이용 단위 번호. 30분 규칙이 아니라 화면이 만든 값 | 가명 |
| `device` | STRING | 아니오 | `device` | S06 | `mobile`, `desktop` | 없음 |
| `user_id` | BIGINT | 예 | `payload.user_id` | S02 | 행동한 회원. 비회원이면 NULL | 가명 |
| `impression_id` | STRING | 아니오 | `payload.impression_id` | S03 | 상세 노출 번호 | 없음 |
| `post_id` | BIGINT | 아니오 | `payload.post_id` | S02 | 글 번호 | 없음 |
| `dt` | DATE | 아니오 | (계산) `occurred_at` | S05 | 한국 시간 날짜. 파티션 | 없음 |

### `clean.video_watches`

- **한 행:** 동영상을 한 번 본 기록
- **기본키:** `event_id`
- **원천:** `video.watched`

| 컬럼 | 타입 | NULL | 원천 컬럼 | 규칙 | 뜻 | 개인정보 |
|---|---|---|---|---|---|---|
| `event_id` | STRING | 아니오 | `event_id` | S03 | 이벤트 번호 | 없음 |
| `occurred_at` | TIMESTAMP | 아니오 | `occurred_at` | S04 | 일어난 시각(UTC) | 없음 |
| `session_id` | STRING | 아니오 | `session_id` | S03 | 이용 단위 번호. 30분 규칙이 아니라 화면이 만든 값 | 가명 |
| `device` | STRING | 아니오 | `device` | S06 | `mobile`, `desktop` | 없음 |
| `user_id` | BIGINT | 예 | `payload.user_id` | S02 | 행동한 회원. 비회원이면 NULL | 가명 |
| `impression_id` | STRING | 아니오 | `payload.impression_id` | S03 | 노출 번호 | 없음 |
| `post_id` | BIGINT | 아니오 | `payload.post_id` | S02 | 글 번호 | 없음 |
| `surface` | STRING | 아니오 | `payload.surface` | S06 | 본 곳 | 없음 |
| `duration_ms` | INT | 아니오 | `payload.duration_ms` | S08 | 동영상 길이 | 없음 |
| `watched_ms` | INT | 아니오 | `payload.watched_ms` | S08 | 재생한 시간. 반복해서 보면 길이보다 클 수 있음 | 없음 |
| `covered_ms` | INT | 아니오 | `payload.covered_ms` | S08 | 겹치지 않게 센 본 구간 | 없음 |
| `max_progress_pct` | INT | 아니오 | `payload.max_progress_pct` | S08 | 가장 멀리 간 위치(%) | 없음 |
| `play_count` | INT | 아니오 | `payload.play_count` | S08 | 재생 횟수 | 없음 |
| `pause_count` | INT | 아니오 | `payload.pause_count` | S08 | 멈춘 횟수 | 없음 |
| `seek_count` | INT | 아니오 | `payload.seek_count` | S08 | 건너뛴 횟수 | 없음 |
| `replay_count` | INT | 아니오 | `payload.replay_count` | S08 | 다시 본 횟수 | 없음 |
| `is_autoplay` | BOOLEAN | 아니오 | `payload.autoplay` | S07 | 자동 재생이었는지 | 없음 |
| `is_completed` | BOOLEAN | 아니오 | `payload.completed` | S07 | 끝까지 봤는지 | 없음 |
| `dt` | DATE | 아니오 | (계산) `occurred_at` | S05 | 한국 시간 날짜. 파티션 | 없음 |

### `clean.searches`

- **한 행:** 검색 한 번
- **기본키:** `search_id`
- **원천:** `search.completed`

| 컬럼 | 타입 | NULL | 원천 컬럼 | 규칙 | 뜻 | 개인정보 |
|---|---|---|---|---|---|---|
| `search_id` | STRING | 아니오 | `payload.search_id` | S03 | 검색 번호 | 없음 |
| `event_id` | STRING | 아니오 | `event_id` | S03 | 이벤트 번호 | 없음 |
| `occurred_at` | TIMESTAMP | 아니오 | `occurred_at` | S04 | 검색한 시각(UTC) | 없음 |
| `user_id` | BIGINT | 예 | `payload.user_id` | S02 | 행동한 회원. 비회원이면 NULL | 가명 |
| `keyword_id` | BIGINT | 아니오 | `payload.keyword_id` | S02 | 검색어 번호. 검색어 글자는 이벤트에 없음 | 없음 |
| `search_scope` | STRING | 아니오 | `payload.scope` | S06 | `all`, `posts`, `users`, `tags` | 없음 |
| `result_count` | INT | 아니오 | `payload.result_count` | S08 | 결과 수 | 없음 |
| `is_zero_result` | BOOLEAN | 아니오 | (계산) `result_count` | S07 | 결과가 0건인지 | 없음 |
| `latency_ms` | INT | 아니오 | `payload.latency_ms` | S08 | 응답 시간 | 없음 |
| `dt` | DATE | 아니오 | (계산) `occurred_at` | S05 | 한국 시간 날짜. 파티션 | 없음 |

### `clean.ad_events`

- **한 행:** 광고 이벤트 한 건
- **기본키:** `event_id`
- **원천:** `ad.served`, `ad.viewed`, `ad.exposed`, `ad.clicked`, `ad.hidden`

| 컬럼 | 타입 | NULL | 원천 컬럼 | 규칙 | 뜻 | 개인정보 |
|---|---|---|---|---|---|---|
| `event_id` | STRING | 아니오 | `event_id` | S03 | 이벤트 번호. 중복을 거르는 기준 | 없음 |
| `event_type` | STRING | 아니오 | `event_type` | S06 | 이벤트 종류 | 없음 |
| `occurred_at` | TIMESTAMP | 아니오 | `occurred_at` | S04 | 일어난 시각(UTC) | 없음 |
| `session_id` | STRING | 예 | `session_id` | S03 | 이용 단위 번호. `ad.served`, `ad.hidden`은 NULL | 가명 |
| `device` | STRING | 예 | `device` | S06 | `ad.served`, `ad.hidden`은 NULL | 없음 |
| `user_id` | BIGINT | 예 | `payload.user_id` | S02 | 행동한 회원. 비회원이면 NULL | 가명 |
| `impression_id` | STRING | 예 | `payload.impression_id` | S03 | 광고 노출 번호. `ad.hidden`은 NULL | 없음 |
| `creative_id` | BIGINT | 아니오 | `payload.creative_id` | S02 | 소재 번호 | 없음 |
| `campaign_id` | BIGINT | 예 | `payload.campaign_id` | S02 | 캠페인 번호. `ad.hidden`은 NULL | 없음 |
| `placement` | STRING | 예 | `payload.placement` | S06 | 광고 위치. `ad.served`만 있음. 지금은 `feed` | 없음 |
| `surface` | STRING | 예 | `payload.surface` | S06 | 본 곳. `ad.exposed`만 있음 | 없음 |
| `feed_position` | INT | 예 | `payload.position` | S01 | 피드에서 몇 번째인지. `ad.exposed`만 있음 | 없음 |
| `exposure_nth` | INT | 예 | `payload.nth` | S01 | 이용 단위에서 몇 번째로 봤는지. `ad.exposed`만 있음 | 없음 |
| `visible_ms` | INT | 예 | `payload.visible_ms` | S08 | 보인 시간. `ad.viewed`, `ad.exposed`만 있음 | 없음 |
| `max_continuous_ms` | INT | 예 | `payload.max_continuous_ms` | S08 | 가장 길게 이어서 보인 시간. `ad.exposed`만 있음 | 없음 |
| `primary_ms` | INT | 예 | `payload.primary_ms` | S08 | 가장 크게 보인 시간. `ad.exposed`만 있음 | 없음 |
| `max_visible_ratio` | DECIMAL(5,4) | 예 | `payload.max_ratio` | S08 | 가장 많이 보인 비율. `ad.exposed`만 있음 | 없음 |
| `exit_reason` | STRING | 예 | `payload.exit_reason` | S06 | 끝난 이유. `ad.exposed`만 있음 | 없음 |
| `dt` | DATE | 아니오 | (계산) `occurred_at` | S05 | 한국 시간 날짜. 파티션 | 없음 |

### `clean.reactions`

- **한 행:** 좋아요나 북마크를 켜거나 끈 기록
- **기본키:** `event_id`
- **원천:** `like.added`, `like.removed`, `bookmark.added`, `bookmark.removed`

| 컬럼 | 타입 | NULL | 원천 컬럼 | 규칙 | 뜻 | 개인정보 |
|---|---|---|---|---|---|---|
| `event_id` | STRING | 아니오 | `event_id` | S03 | 이벤트 번호 | 없음 |
| `event_seq` | BIGINT | 아니오 | `event_seq` | S02 | Outbox 순번 | 없음 |
| `occurred_at` | TIMESTAMP | 아니오 | `occurred_at` | S04 | 일어난 시각(UTC) | 없음 |
| `reaction_type` | STRING | 아니오 | (계산) `event_type` | S06 | `like`, `bookmark` | 없음 |
| `is_added` | BOOLEAN | 아니오 | (계산) `event_type` | S07 | 켰으면 true, 껐으면 false | 없음 |
| `user_id` | BIGINT | 아니오 | `payload.user_id` | S02 | 누른 회원 | 가명 |
| `post_id` | BIGINT | 아니오 | `payload.post_id` | S02 | 글 번호 | 없음 |
| `dt` | DATE | 아니오 | (계산) `occurred_at` | S05 | 한국 시간 날짜. 파티션 | 없음 |

### `clean.relations`

- **한 행:** 팔로우나 차단을 하거나 푼 기록
- **기본키:** `event_id`
- **원천:** `follow.created`, `follow.removed`, `block.created`, `block.removed`

| 컬럼 | 타입 | NULL | 원천 컬럼 | 규칙 | 뜻 | 개인정보 |
|---|---|---|---|---|---|---|
| `event_id` | STRING | 아니오 | `event_id` | S03 | 이벤트 번호 | 없음 |
| `event_seq` | BIGINT | 아니오 | `event_seq` | S02 | Outbox 순번 | 없음 |
| `occurred_at` | TIMESTAMP | 아니오 | `occurred_at` | S04 | 일어난 시각(UTC) | 없음 |
| `relation_type` | STRING | 아니오 | (계산) `event_type` | S06 | `follow`, `block` | 없음 |
| `is_added` | BOOLEAN | 아니오 | (계산) `event_type` | S07 | 했으면 true, 풀었으면 false | 없음 |
| `user_id` | BIGINT | 아니오 | `payload.follower_id, payload.blocker_id` | S02 | 행동한 회원 | 가명 |
| `target_user_id` | BIGINT | 아니오 | `payload.followee_id, payload.blocked_id` | S02 | 상대 회원 | 가명 |
| `dt` | DATE | 아니오 | (계산) `occurred_at` | S05 | 한국 시간 날짜. 파티션 | 없음 |

### `clean.post_changes`

- **한 행:** 글이 한 번 바뀐 기록
- **기본키:** `event_id`
- **원천:** `post.created`, `post.updated`, `post.hidden`, `post.restored`, `post.deleted`, `post.captured`

| 컬럼 | 타입 | NULL | 원천 컬럼 | 규칙 | 뜻 | 개인정보 |
|---|---|---|---|---|---|---|
| `event_id` | STRING | 아니오 | `event_id` | S03 | 이벤트 번호. 중복을 거르는 기준 | 없음 |
| `event_type` | STRING | 아니오 | `event_type` | S06 | 이벤트 종류 | 없음 |
| `occurred_at` | TIMESTAMP | 아니오 | `occurred_at` | S04 | 일어난 시각(UTC) | 없음 |
| `event_seq` | BIGINT | 아니오 | `event_seq` | S02 | Outbox 순번. 큰 값이 최신 | 없음 |
| `is_captured` | BOOLEAN | 아니오 | (계산) `event_type` | S07 | 기존 글을 처음 옮긴 기록이면 true. 새 글 수에서 뺌 | 없음 |
| `post_id` | BIGINT | 아니오 | `payload.post_id` | S02 | 글 번호 | 없음 |
| `author_id` | BIGINT | 아니오 | `payload.author_id` | S02 | 쓴 회원 | 가명 |
| `post_status` | STRING | 아니오 | `payload.status` | S06 | `active`, `hidden`, `deleted` | 없음 |
| `content_version` | INT | 아니오 | `payload.version` | S01 | 수정할 때마다 1 늘어남 | 없음 |
| `title_length` | INT | 예 | `payload.title` | S10 | 제목 글자 수. 숨김·삭제면 NULL | 없음 |
| `content_length` | INT | 예 | `payload.content` | S10 | 본문 글자 수. 숨김·삭제면 NULL | 없음 |
| `tag_count` | INT | 아니오 | `payload.tags` | S08 | 태그 수. 숨김·삭제면 0 | 없음 |
| `post_created_at` | TIMESTAMP | 아니오 | `payload.created_at` | S04 | 글을 쓴 시각(UTC) | 없음 |
| `post_updated_at` | TIMESTAMP | 아니오 | `payload.updated_at` | S04 | 글을 마지막으로 바꾼 시각(UTC) | 없음 |
| `dt` | DATE | 아니오 | (계산) `occurred_at` | S05 | 한국 시간 날짜. 파티션 | 없음 |

### `clean.post_change_tags`

- **한 행:** 바뀐 글에 달린 태그 하나
- **기본키:** `event_id`, `tag_name`
- **원천:** `post.created`, `post.updated`, `post.hidden`, `post.restored`, `post.deleted`, `post.captured`

| 컬럼 | 타입 | NULL | 원천 컬럼 | 규칙 | 뜻 | 개인정보 |
|---|---|---|---|---|---|---|
| `event_id` | STRING | 아니오 | `event_id` | S03 | `post_changes`의 이벤트 번호 | 없음 |
| `post_id` | BIGINT | 아니오 | `payload.post_id` | S02 | 글 번호 | 없음 |
| `tag_name` | STRING | 아니오 | `payload.tags` | S11, S09 | 태그 하나. NFKC, 소문자, 앞뒤 공백 제거 | 없음 |
| `dt` | DATE | 아니오 | (계산) `occurred_at` | S05 | 한국 시간 날짜. 파티션 | 없음 |

### `clean.comment_changes`

- **한 행:** 댓글이 한 번 바뀐 기록
- **기본키:** `event_id`
- **원천:** `comment.created`, `comment.updated`, `comment.hidden`, `comment.restored`, `comment.deleted`, `comment.captured`

| 컬럼 | 타입 | NULL | 원천 컬럼 | 규칙 | 뜻 | 개인정보 |
|---|---|---|---|---|---|---|
| `event_id` | STRING | 아니오 | `event_id` | S03 | 이벤트 번호. 중복을 거르는 기준 | 없음 |
| `event_type` | STRING | 아니오 | `event_type` | S06 | 이벤트 종류 | 없음 |
| `occurred_at` | TIMESTAMP | 아니오 | `occurred_at` | S04 | 일어난 시각(UTC) | 없음 |
| `event_seq` | BIGINT | 아니오 | `event_seq` | S02 | Outbox 순번. 큰 값이 최신 | 없음 |
| `is_captured` | BOOLEAN | 아니오 | (계산) `event_type` | S07 | 기존 댓글을 처음 옮긴 기록이면 true | 없음 |
| `comment_id` | BIGINT | 아니오 | `payload.comment_id` | S02 | 댓글 번호 | 없음 |
| `post_id` | BIGINT | 아니오 | `payload.post_id` | S02 | 글 번호 | 없음 |
| `parent_id` | BIGINT | 예 | `payload.parent_id` | S02 | 원댓글 번호. 원댓글이면 NULL | 없음 |
| `author_id` | BIGINT | 아니오 | `payload.author_id` | S02 | 쓴 회원 | 가명 |
| `comment_status` | STRING | 아니오 | `payload.status` | S06 | `active`, `hidden`, `deleted` | 없음 |
| `content_version` | INT | 아니오 | `payload.version` | S01 | 수정할 때마다 1 늘어남 | 없음 |
| `content_length` | INT | 예 | `payload.content` | S10 | 댓글 글자 수. 숨김·삭제면 NULL | 없음 |
| `comment_created_at` | TIMESTAMP | 아니오 | `payload.created_at` | S04 | 댓글을 쓴 시각(UTC) | 없음 |
| `comment_updated_at` | TIMESTAMP | 아니오 | `payload.updated_at` | S04 | 댓글을 마지막으로 바꾼 시각(UTC) | 없음 |
| `dt` | DATE | 아니오 | (계산) `occurred_at` | S05 | 한국 시간 날짜. 파티션 | 없음 |

### `clean.account_events`

- **한 행:** 가입이나 탈퇴 한 건
- **기본키:** `event_id`
- **원천:** `account.created`, `account.withdrawn`

| 컬럼 | 타입 | NULL | 원천 컬럼 | 규칙 | 뜻 | 개인정보 |
|---|---|---|---|---|---|---|
| `event_id` | STRING | 아니오 | `event_id` | S03 | 이벤트 번호. 중복을 거르는 기준 | 없음 |
| `event_type` | STRING | 아니오 | `event_type` | S06 | 이벤트 종류 | 없음 |
| `occurred_at` | TIMESTAMP | 아니오 | `occurred_at` | S04 | 일어난 시각(UTC) | 없음 |
| `event_seq` | BIGINT | 아니오 | `event_seq` | S02 | Outbox 순번 | 없음 |
| `user_id` | BIGINT | 아니오 | `payload.user_id` | S02 | 회원 번호 | 가명 |
| `dt` | DATE | 아니오 | (계산) `occurred_at` | S05 | 한국 시간 날짜. 파티션 | 없음 |

### `clean.safety_events`

- **한 행:** 신고, 조치, 이의제기 한 건
- **기본키:** `event_id`
- **원천:** `report.created`, `moderation.action_applied`, `moderation.appealed`

| 컬럼 | 타입 | NULL | 원천 컬럼 | 규칙 | 뜻 | 개인정보 |
|---|---|---|---|---|---|---|
| `event_id` | STRING | 아니오 | `event_id` | S03 | 이벤트 번호. 중복을 거르는 기준 | 없음 |
| `event_type` | STRING | 아니오 | `event_type` | S06 | 이벤트 종류 | 없음 |
| `occurred_at` | TIMESTAMP | 아니오 | `occurred_at` | S04 | 일어난 시각(UTC) | 없음 |
| `event_seq` | BIGINT | 아니오 | `event_seq` | S02 | Outbox 순번 | 없음 |
| `report_id` | BIGINT | 예 | `payload.report_id` | S02 | 신고 번호. 신고만 | 없음 |
| `action_id` | BIGINT | 예 | `payload.action_id` | S02 | 조치 번호. 조치와 이의제기만 | 없음 |
| `appeal_id` | BIGINT | 예 | `payload.appeal_id` | S02 | 이의제기 번호. 이의제기만 | 없음 |
| `user_id` | BIGINT | 예 | `payload.reporter_id, payload.user_id` | S02 | 신고하거나 이의제기한 회원. 조치는 NULL | 가명 |
| `target_type` | STRING | 예 | `payload.target_type` | S06 | 신고 대상. `post`, `comment`, `user`. 신고만 | 없음 |
| `target_id` | BIGINT | 예 | `payload.target_id` | S02 | 대상 번호. 신고와 조치만. 대상이 회원이면 회원 번호 | 가명 |
| `reason_code` | STRING | 예 | `payload.reason_code` | S06 | `spam`, `abuse`, `hate`, `sexual`, `privacy`, `etc`. 신고만 | 없음 |
| `action_type` | STRING | 예 | `payload.type` | S06 | `suspend`, `unsuspend`, `hide`, `restore`, `dismiss`, `warn`. 조치만 | 없음 |
| `dt` | DATE | 아니오 | (계산) `occurred_at` | S05 | 한국 시간 날짜. 파티션 | 없음 |

## 2. DB 복사본에서 만드는 표

### `clean.users`

- **한 행:** 그날의 회원 한 명
- **기본키:** `snapshot_date`, `user_id`
- **원천:** `tmi.users`

| 컬럼 | 타입 | NULL | 원천 컬럼 | 규칙 | 뜻 | 개인정보 |
|---|---|---|---|---|---|---|
| `snapshot_date` | DATE | 아니오 | (메타) `snapshot_date` | S05 | DB를 복사한 한국 시간 날짜. 파티션 | 없음 |
| `user_id` | BIGINT | 아니오 | `id` | S01, S02 | 회원 번호 | 가명 |
| `user_role` | STRING | 아니오 | `role` | S06 | `member`, `operator`, `analyst`, `ad_manager`, `admin` | 없음 |
| `user_status` | STRING | 아니오 | `status` | S06 | `active`, `suspended`, `withdrawn` | 없음 |
| `is_personalized_ads` | BOOLEAN | 아니오 | `personalized_ads` | S07 | 맞춤형 광고를 켰는지 | 없음 |
| `joined_at` | TIMESTAMP | 아니오 | `created_at` | S01, S04 | 가입 시각(UTC) | 없음 |
| `joined_date` | DATE | 아니오 | (계산) `created_at` | S05 | 한국 시간 가입 날짜. 리텐션 기준 | 없음 |
| `last_active_at` | TIMESTAMP | 예 | `last_active_at` | S04 | 마지막 활동 시각(UTC). 기록이 없으면 NULL | 없음 |
| `withdrawn_at` | TIMESTAMP | 예 | `withdrawn_at` | S04 | 탈퇴 시각(UTC). 탈퇴하지 않았으면 NULL | 없음 |

### `clean.posts`

- **한 행:** 그날의 글 하나
- **기본키:** `snapshot_date`, `post_id`
- **원천:** `tmi.posts`

| 컬럼 | 타입 | NULL | 원천 컬럼 | 규칙 | 뜻 | 개인정보 |
|---|---|---|---|---|---|---|
| `snapshot_date` | DATE | 아니오 | (메타) `snapshot_date` | S05 | DB를 복사한 한국 시간 날짜. 파티션 | 없음 |
| `post_id` | BIGINT | 아니오 | `id` | S01, S02 | 글 번호 | 없음 |
| `author_id` | BIGINT | 아니오 | `author_id` | S02 | 쓴 회원 | 가명 |
| `post_status` | STRING | 아니오 | `status` | S01, S06 | `active`, `deleted`, `hidden` | 없음 |
| `content_version` | INT | 아니오 | `version` | S01 | 수정 버전 | 없음 |
| `content_type` | STRING | 아니오 | (계산) `tmi.media_assets.kind` | S06 | 동영상이 있으면 `video`, 사진이 있으면 `image`, 없으면 `text` | 없음 |
| `title_length` | INT | 아니오 | `title` | S10 | 제목 글자 수 | 없음 |
| `content_length` | INT | 아니오 | `content` | S10 | 본문 글자 수 | 없음 |
| `like_count` | INT | 아니오 | `like_count` | S08 | 서비스가 세어 둔 좋아요 수 | 없음 |
| `comment_count` | INT | 아니오 | `comment_count` | S08 | 서비스가 세어 둔 댓글 수 | 없음 |
| `created_at` | TIMESTAMP | 아니오 | `created_at` | S04 | 쓴 시각(UTC) | 없음 |
| `updated_at` | TIMESTAMP | 아니오 | `updated_at` | S04 | 바꾼 시각(UTC) | 없음 |
| `deleted_at` | TIMESTAMP | 예 | `deleted_at` | S04 | 지운 시각(UTC). 지우지 않았으면 NULL | 없음 |

### `clean.comments`

- **한 행:** 그날의 댓글 하나
- **기본키:** `snapshot_date`, `comment_id`
- **원천:** `tmi.comments`

| 컬럼 | 타입 | NULL | 원천 컬럼 | 규칙 | 뜻 | 개인정보 |
|---|---|---|---|---|---|---|
| `snapshot_date` | DATE | 아니오 | (메타) `snapshot_date` | S05 | DB를 복사한 한국 시간 날짜. 파티션 | 없음 |
| `comment_id` | BIGINT | 아니오 | `id` | S01, S02 | 댓글 번호 | 없음 |
| `post_id` | BIGINT | 아니오 | `post_id` | S02 | 글 번호 | 없음 |
| `parent_id` | BIGINT | 예 | `parent_id` | S02 | 원댓글 번호. 원댓글이면 NULL | 없음 |
| `author_id` | BIGINT | 아니오 | `author_id` | S02 | 쓴 회원 | 가명 |
| `comment_status` | STRING | 아니오 | `status` | S01, S06 | `active`, `deleted`, `hidden` | 없음 |
| `content_length` | INT | 아니오 | `content` | S10 | 댓글 글자 수 | 없음 |
| `created_at` | TIMESTAMP | 아니오 | `created_at` | S04 | 쓴 시각(UTC) | 없음 |
| `deleted_at` | TIMESTAMP | 예 | `deleted_at` | S04 | 지운 시각(UTC). 지우지 않았으면 NULL | 없음 |

### `clean.hashtags`

- **한 행:** 그날의 태그 하나
- **기본키:** `snapshot_date`, `hashtag_id`
- **원천:** `tmi.hashtags`

| 컬럼 | 타입 | NULL | 원천 컬럼 | 규칙 | 뜻 | 개인정보 |
|---|---|---|---|---|---|---|
| `snapshot_date` | DATE | 아니오 | (메타) `snapshot_date` | S05 | DB를 복사한 한국 시간 날짜. 파티션 | 없음 |
| `hashtag_id` | BIGINT | 아니오 | `id` | S01, S02 | 태그 번호 | 없음 |
| `tag_name` | STRING | 아니오 | `name` | S01 | 정규화한 태그 이름 | 없음 |
| `review_status` | STRING | 아니오 | `review_status` | S06 | `pending`, `approved`, `rejected` | 없음 |

### `clean.post_hashtags`

- **한 행:** 그날 글에 달린 태그 하나
- **기본키:** `snapshot_date`, `post_id`, `hashtag_id`
- **원천:** `tmi.post_hashtags`

| 컬럼 | 타입 | NULL | 원천 컬럼 | 규칙 | 뜻 | 개인정보 |
|---|---|---|---|---|---|---|
| `snapshot_date` | DATE | 아니오 | (메타) `snapshot_date` | S05 | DB를 복사한 한국 시간 날짜. 파티션 | 없음 |
| `post_id` | BIGINT | 아니오 | `post_id` | S02 | 글 번호 | 없음 |
| `hashtag_id` | BIGINT | 아니오 | `hashtag_id` | S02 | 태그 번호 | 없음 |
| `tag_position` | INT | 아니오 | `position` | S01 | 글 안에서의 순서. 0부터 4까지 | 없음 |

### `clean.search_keywords`

- **한 행:** 그날의 검색어 하나
- **기본키:** `snapshot_date`, `keyword_id`
- **원천:** `tmi.search_keywords`

| 컬럼 | 타입 | NULL | 원천 컬럼 | 규칙 | 뜻 | 개인정보 |
|---|---|---|---|---|---|---|
| `snapshot_date` | DATE | 아니오 | (메타) `snapshot_date` | S05 | DB를 복사한 한국 시간 날짜. 파티션 | 없음 |
| `keyword_id` | BIGINT | 아니오 | `id` | S01, S02 | 검색어 번호 | 없음 |
| `keyword_text` | STRING | 예 | `normalized` | S12 | 정규화한 검색어. 심사를 통과한 것만 두고 나머지는 NULL | 확인 필요 |
| `review_status` | STRING | 아니오 | `review_status` | S06 | `pending`, `approved`, `rejected`, `excluded` | 없음 |
| `first_seen_at` | TIMESTAMP | 아니오 | `first_seen_at` | S04 | 처음 검색된 시각(UTC) | 없음 |

### `clean.advertisers`

- **한 행:** 그날의 광고주 하나
- **기본키:** `snapshot_date`, `advertiser_id`
- **원천:** `tmi_ads.advertisers`

| 컬럼 | 타입 | NULL | 원천 컬럼 | 규칙 | 뜻 | 개인정보 |
|---|---|---|---|---|---|---|
| `snapshot_date` | DATE | 아니오 | (메타) `snapshot_date` | S05 | DB를 복사한 한국 시간 날짜. 파티션 | 없음 |
| `advertiser_id` | BIGINT | 아니오 | `id` | S01, S02 | 광고주 번호 | 없음 |
| `advertiser_name` | STRING | 아니오 | `name` | S01, S09 | 광고주 이름 | 확인 필요 |
| `profile_user_id` | BIGINT | 아니오 | `profile_user_id` | S02 | 광고주의 SNS 계정 | 가명 |
| `advertiser_status` | STRING | 아니오 | `status` | S01, S06 | `active`, `suspended` | 없음 |
| `created_at` | TIMESTAMP | 아니오 | `created_at` | S04 | 등록 시각(UTC) | 없음 |

### `clean.ad_campaigns`

- **한 행:** 그날의 캠페인 하나
- **기본키:** `snapshot_date`, `campaign_id`
- **원천:** `tmi_ads.ad_campaigns`

| 컬럼 | 타입 | NULL | 원천 컬럼 | 규칙 | 뜻 | 개인정보 |
|---|---|---|---|---|---|---|
| `snapshot_date` | DATE | 아니오 | (메타) `snapshot_date` | S05 | DB를 복사한 한국 시간 날짜. 파티션 | 없음 |
| `campaign_id` | BIGINT | 아니오 | `id` | S01, S02 | 캠페인 번호 | 없음 |
| `advertiser_id` | BIGINT | 아니오 | `advertiser_id` | S02 | 광고주 번호 | 없음 |
| `campaign_name` | STRING | 아니오 | `name` | S01, S09 | 캠페인 이름 | 없음 |
| `objective` | STRING | 아니오 | `objective` | S06 | `awareness`, `traffic`, `engagement` | 없음 |
| `bid_type` | STRING | 아니오 | `bid_type` | S06 | `cpm`, `cpc` | 없음 |
| `bid_amount` | INT | 아니오 | `bid_amount` | S08 | 단가. CPM은 1,000회당 | 없음 |
| `daily_budget_amount` | INT | 아니오 | `daily_budget` | S01, S08 | 하루 예산 | 없음 |
| `total_budget_amount` | INT | 아니오 | `total_budget` | S01, S08 | 전체 예산 | 없음 |
| `starts_at` | TIMESTAMP | 아니오 | `starts_at` | S04 | 시작 시각(UTC) | 없음 |
| `ends_at` | TIMESTAMP | 아니오 | `ends_at` | S04 | 종료 시각(UTC) | 없음 |
| `campaign_status` | STRING | 아니오 | `status` | S01, S06 | `draft`, `review`, `active`, `paused`, `ended` | 없음 |
| `review_status` | STRING | 아니오 | `review_status` | S06 | `draft`, `pending`, `approved`, `rejected` | 없음 |
| `suspended_at` | TIMESTAMP | 예 | `suspended_at` | S04 | 운영자가 중단한 시각(UTC). 중단이 아니면 NULL | 없음 |

### `clean.ad_groups`

- **한 행:** 그날의 광고그룹 하나
- **기본키:** `snapshot_date`, `ad_group_id`
- **원천:** `tmi_ads.ad_groups`

| 컬럼 | 타입 | NULL | 원천 컬럼 | 규칙 | 뜻 | 개인정보 |
|---|---|---|---|---|---|---|
| `snapshot_date` | DATE | 아니오 | (메타) `snapshot_date` | S05 | DB를 복사한 한국 시간 날짜. 파티션 | 없음 |
| `ad_group_id` | BIGINT | 아니오 | `id` | S01, S02 | 광고그룹 번호 | 없음 |
| `campaign_id` | BIGINT | 아니오 | `campaign_id` | S02 | 캠페인 번호 | 없음 |
| `placement` | STRING | 아니오 | `placement` | S06 | `feed`, `search`, `tag` | 없음 |
| `frequency_cap_daily` | INT | 아니오 | `frequency_cap_daily` | S08 | 한 회원에게 하루에 보여 줄 최대 횟수 | 없음 |
| `is_interest_targeted` | BOOLEAN | 아니오 | `use_interest` | S07 | 관심 태그로 대상을 고르는지 | 없음 |
| `ad_group_status` | STRING | 아니오 | `status` | S01, S06 | `active`, `paused` | 없음 |

### `clean.ad_creatives`

- **한 행:** 그날의 소재 하나
- **기본키:** `snapshot_date`, `creative_id`
- **원천:** `tmi_ads.ad_creatives`

| 컬럼 | 타입 | NULL | 원천 컬럼 | 규칙 | 뜻 | 개인정보 |
|---|---|---|---|---|---|---|
| `snapshot_date` | DATE | 아니오 | (메타) `snapshot_date` | S05 | DB를 복사한 한국 시간 날짜. 파티션 | 없음 |
| `creative_id` | BIGINT | 아니오 | `id` | S01, S02 | 소재 번호 | 없음 |
| `ad_group_id` | BIGINT | 아니오 | `ad_group_id` | S02 | 광고그룹 번호 | 없음 |
| `creative_name` | STRING | 예 | `name` | S01, S09 | 광고주가 붙인 이름. 없으면 NULL | 없음 |
| `headline` | STRING | 아니오 | `headline` | S09 | 광고 제목 | 없음 |
| `landing_type` | STRING | 아니오 | `landing_type` | S06 | 눌렀을 때 가는 곳. `profile`, `post`, `url` | 없음 |
| `landing_post_id` | BIGINT | 예 | `landing_post_id` | S02 | 연결한 글. 글이 아니면 NULL | 없음 |
| `is_enabled` | BOOLEAN | 아니오 | `enabled` | S07 | 광고주가 켰는지 | 없음 |
| `review_status` | STRING | 아니오 | `review_status` | S06 | `draft`, `pending`, `approved`, `rejected`, `suspended` | 없음 |
| `creative_version` | INT | 아니오 | `version` | S01 | 수정 버전 | 없음 |

### `clean.ad_clicks`

- **한 행:** 그날까지 과금을 판단한 클릭 하나
- **기본키:** `snapshot_date`, `impression_id`
- **원천:** `tmi_ads.ad_clicks`

| 컬럼 | 타입 | NULL | 원천 컬럼 | 규칙 | 뜻 | 개인정보 |
|---|---|---|---|---|---|---|
| `snapshot_date` | DATE | 아니오 | (메타) `snapshot_date` | S05 | DB를 복사한 한국 시간 날짜. 파티션 | 없음 |
| `impression_id` | STRING | 아니오 | `impression_id` | S03 | 광고 노출 번호 | 없음 |
| `campaign_id` | BIGINT | 아니오 | `campaign_id` | S02 | 캠페인 번호 | 없음 |
| `creative_id` | BIGINT | 아니오 | `creative_id` | S02 | 소재 번호 | 없음 |
| `user_id` | BIGINT | 예 | `user_id` | S02 | 누른 회원. 비회원이면 NULL | 가명 |
| `charged_amount` | INT | 아니오 | `charged` | S01, S08 | 예산에서 뺀 금액. 무효 클릭이면 0 | 없음 |
| `clicked_at` | TIMESTAMP | 아니오 | `clicked_at` | S04 | 마지막으로 누른 시각(UTC) | 없음 |

### `clean.ad_transactions`

- **한 행:** 그날까지의 광고비 거래 하나
- **기본키:** `snapshot_date`, `transaction_id`
- **원천:** `tmi_ads.ad_transactions`

| 컬럼 | 타입 | NULL | 원천 컬럼 | 규칙 | 뜻 | 개인정보 |
|---|---|---|---|---|---|---|
| `snapshot_date` | DATE | 아니오 | (메타) `snapshot_date` | S05 | DB를 복사한 한국 시간 날짜. 파티션 | 없음 |
| `transaction_id` | BIGINT | 아니오 | `id` | S01, S02 | 거래 번호 | 없음 |
| `advertiser_id` | BIGINT | 아니오 | `advertiser_id` | S02 | 광고주 번호 | 없음 |
| `transaction_type` | STRING | 아니오 | `type` | S01, S06 | `virtual_credit`, `click_charge`, `click_reversal` | 없음 |
| `amount` | BIGINT | 아니오 | `amount` | S08 | 금액(가상 원화). 지급과 취소는 +, 과금은 - | 없음 |
| `balance_after` | BIGINT | 아니오 | `balance_after` | S08 | 거래 뒤 잔액(가상 원화) | 없음 |
| `campaign_id` | BIGINT | 예 | `campaign_id` | S02 | 캠페인 번호. 과금이 아니면 NULL일 수 있음 | 없음 |
| `creative_id` | BIGINT | 예 | `creative_id` | S02 | 소재 번호. 과금이 아니면 NULL일 수 있음 | 없음 |
| `impression_id` | STRING | 예 | `impression_id` | S03 | 과금한 노출 번호. 과금만 있음 | 없음 |
| `reverses_transaction_id` | BIGINT | 예 | `reverses_id` | S01, S02 | 취소한 원래 거래. 취소만 있음 | 없음 |
| `created_at` | TIMESTAMP | 아니오 | `created_at` | S04 | 거래 시각(UTC) | 없음 |
