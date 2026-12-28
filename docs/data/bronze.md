# 브론즈: 무엇을 가져오는가 (초안)

원천에서 받은 값을 바꾸지 않고 저장합니다. 나중에 규칙이 바뀌어도 여기서 다시 계산합니다.

## 1. 원칙

| 원칙 | 내용 |
|---|---|
| 값을 바꾸지 않음 | 이벤트는 받은 JSON 문자열 그대로 둡니다. 읽을 수 없는 메시지도 저장합니다 |
| 어디서 왔는지 남김 | 토픽·파티션·위치 또는 테이블·복사 날짜를 함께 저장합니다 |
| 두 번 돌려도 같음 | 이벤트는 토픽·파티션·위치가 같으면 다시 넣지 않고, DB 복사본은 그날 것을 통째로 바꿉니다 |
| 필요 없는 개인정보는 가져오지 않음 | "값을 바꾸지 않음"의 예외입니다. [3장](#3-db-복사본)의 제외 컬럼은 처음부터 읽지 않습니다 |

## 2. 이벤트

### 이벤트 로그가 남는 방식

| | 서버가 확정한 일 | 화면에서 본 일 | 서버가 바로 보내는 일 |
|---|---|---|---|
| 이벤트 | 글·댓글·좋아요·북마크·팔로우·차단·가입·신고·조치 | `post.exposed`, `post.viewed`, `video.watched`, `ad.viewed`, `ad.exposed`, `ad.clicked` | `search.completed`, `ad.served`, `ad.hidden` |
| 가는 길 | MariaDB `event_outbox` → 발행기 → Kafka | 화면 → `POST /api/events` → Kafka | FastAPI → Kafka |
| 잃어버릴 수 있는지 | DB 저장과 함께 기록해 Kafka가 멈춰도 남음 | 있음 | 있음 |
| 중복 | 있음. 발행기가 다시 보낼 때 | 있음. 화면이 최대 3번 다시 보낼 때 | Kafka 전송을 다시 할 때 있을 수 있음 |
| `event_seq` | 있음 | 없음 | 없음 |
| `received_at` | 없음 | 있음 | 있음 |
| `session_id`, `device` | 없음 | 있음 | 없음 |
| DB와 건수 비교 | 할 수 있음 | 할 수 없음. 광고 클릭만 `ad_clicks`와 참고로 비교 | 할 수 없음 |

그래서 글·댓글·가입 수는 DB와 맞춰 보고, 노출·검색 수는 중복과 형식만 검사합니다. 발행기는 보낸 지 7일이 지난 행을 `event_outbox`에서 지우므로 오래된 이벤트를 DB에서 다시 꺼낼 수 없습니다.

### 저장하는 표

표는 `raw.events` 하나입니다.

| 컬럼 | 타입 | 뜻 |
|---|---|---|
| `topic`, `partition`, `offset` | STRING, INT, BIGINT | Kafka에서의 위치. 셋이 기본키 |
| `kafka_timestamp` | TIMESTAMP | Kafka 메시지의 시각(UTC) |
| `message_key` | STRING | 메시지 키. 비회원 행동은 NULL |
| `value_text` | STRING | 받은 JSON 원문 |
| `ingested_at` | TIMESTAMP | 브론즈에 저장한 시각(UTC) |
| `dt` | DATE | 저장한 날짜(한국 시간). 파티션 |
| `event_type` | STRING | 메시지 헤더의 값. 없으면 `unknown`. 파티션 |

| 토픽 | 이벤트 | 한 건의 뜻 | Kafka 보존 | 가져오기 |
|---|---|---|---:|---|
| `tmi.activity.recorded.v1` | `post.exposed`, `post.viewed`, `video.watched` | 글이나 동영상을 한 번 봄 | 7일 | O |
| | `search.completed` | 검색 한 번 | | O |
| | `ad.served`, `ad.viewed`, `ad.exposed`, `ad.clicked`, `ad.hidden` | 광고를 내보냄, 봄, 누름, 숨김 | | O |
| | `like.added`, `like.removed`, `bookmark.added`, `bookmark.removed` | 좋아요·북마크를 켜거나 끔 | | O |
| | `follow.created`, `follow.removed` | 팔로우를 하거나 풂 | | O |
| `tmi.posts.changed.v1` | `post.created`, `post.updated`, `post.hidden`, `post.restored`, `post.deleted`, `post.captured` | 글이 한 번 바뀜 | 7일 | O |
| `tmi.comments.changed.v1` | `comment.created`, `comment.updated`, `comment.hidden`, `comment.restored`, `comment.deleted`, `comment.captured` | 댓글이 한 번 바뀜 | 7일 | O |
| `tmi.ops.recorded.v1` | `account.created`, `account.withdrawn`, `block.created`, `block.removed`, `report.created`, `moderation.action_applied`, `moderation.appealed` | 가입·차단·신고·조치 한 건 | 7일 | O |
| `tmi.chat.changed.v1` | `message.*` | 채팅 메시지가 바뀜 | 3일 | X (D-05) |
| `tmi.dlq.quarantined.v1` | 격리된 메시지의 위치와 이유 | 처리하지 못한 메시지 | 14일 | X. 건수만 비교 |

`post.captured`와 `comment.captured`는 기존 글을 처음 옮길 때 만드는 기록입니다. **사람이 쓴 것이 아니므로 작성 수에 넣지 않습니다.**

### MongoDB가 아니라 Kafka에서 읽는 이유

| | Kafka | MongoDB `user_activities` |
|---|---|---|
| 원본 | 받은 메시지 그대로 | 컨슈머가 모양을 바꾼 뒤(`user_id`를 밖으로 옮김, 번호를 Decimal128로 저장) |
| 중복 | 들어 있음. 중복률을 잴 수 있음 | 이미 걸러짐 |
| 신고·조치·가입 | 있음 | 없음 |
| 보존 | 7일 | 30일 |

시작 전 8~30일 전의 행동이 필요하면 그 기간만 MongoDB에서 옮기고, 이벤트에 원래 위치가 없다는 표시를 남깁니다.

## 3. DB 복사본

표는 `raw.db_<테이블>`이고, `snapshot_date`(한국 시간)로 나눕니다. 매일 자정이 지난 뒤 읽기 전용 계정으로 복사합니다. 자정에 정확히 맞춰 읽을 수는 없으므로, 날짜별 건수를 비교할 때는 `created_at`이 그날 안에 있는 행만 셉니다.

| 테이블 | 한 행의 뜻 | 실버 표 | 가져오지 않는 컬럼 |
|---|---|---|---|
| `tmi.users` | 회원 한 명 | `users` | `email`, `password_hash`, `handle` |
| `tmi.posts` | 글 하나 | `posts` | |
| `tmi.media_assets` | 첨부 파일 하나 | `posts.content_type` 계산에만 씀 | `storage_key` |
| `tmi.comments` | 댓글 하나 | `comments` | |
| `tmi.hashtags` | 태그 하나 | `hashtags` | |
| `tmi.post_hashtags` | 글에 달린 태그 하나 | `post_hashtags` | |
| `tmi.search_keywords` | 검색어 하나 | `search_keywords` | `reviewed_by` |
| `tmi_ads.advertisers` | 광고주 하나 | `advertisers` | `contact_name`, `contact_phone`, `suspend_reason` |
| `tmi_ads.ad_campaigns` | 캠페인 하나 | `ad_campaigns` | `review_note`, `suspend_reason` |
| `tmi_ads.ad_groups` | 광고그룹 하나 | `ad_groups` | |
| `tmi_ads.ad_creatives` | 소재 하나 | `ad_creatives` | `review_note` |
| `tmi_ads.ad_clicks` | 과금을 판단한 클릭 하나 | `ad_clicks` | |
| `tmi_ads.ad_transactions` | 광고비 거래 하나 | `ad_transactions` | `reason`, `idempotency_key`, `created_by` |

### 가져오지 않는 테이블

| 테이블 | 이유 |
|---|---|
| `user_sessions`, `terms_agreements` | 로그인 토큰과 동의 기록. 분석에 필요 없음 |
| `profiles`, `business_profiles` | 닉네임·소개·연락처 |
| `chat_*` | 개인 대화 |
| `reports`, `appeals` | 신고 내용이 자유 글. 건수와 종류는 이벤트로 셈 |
| `notifications`, `notification_settings` | 지금 정한 지표에 쓰지 않음 |
| `event_outbox` | 같은 내용이 Kafka에 있음 |
| `follows`, `blocks`, `post_likes`, `bookmarks` | 이벤트로 먼저 계산. 현재 수를 대조해야 하면 그때 추가 |
| `tmi_admin`의 통계 표 | 원천이 아니라 결과 |

## 4. 저장 기록

한 번 저장할 때마다 `tmi_admin.pipeline_runs`에 작업 이름, 날짜, 행 수, 성공 여부를 남깁니다. 이벤트는 토픽·파티션별 시작 위치와 끝 위치도 있어야 빠진 구간을 찾을 수 있습니다. 이 표에는 넣을 컬럼이 없으므로 `raw._load_log`로 따로 저장합니다.
