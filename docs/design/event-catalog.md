# 이벤트 목록 (현행 발행 지점 대조)

SNS·관리자·광고주 서비스가 실제로 발행하는 이벤트를 코드와 설정에서 전수 대조한 목록입니다. 필드와 타입은 [JSON Schema](../../contracts/events/), 발생 조건의 예시는 [이벤트 로그](event-log.md), 토픽·순서·장애 규칙은 [Kafka 이벤트 명세](kafka-event-spec.md)를 따릅니다. 이 문서는 "지금 코드가 무엇을 어디서 보내고 누가 읽는가"만 다룹니다.

| 항목 | 값 |
| --- | --- |
| 기준 커밋 | `origin/develop` `f2c4078a28498449d5f2c136ba9a9d46795333c9` (2026-12-31 확인) |
| 확인한 발행 코드 | `services/sns/backend`, `services/admin/backend`, `services/advertiser/backend`, `services/sns/frontend/src/tracking`·`composables` |
| 확인한 전달·소비 코드 | `data-pipelines/ingestion/kafka/publisher.py`, `infra/debezium`(OutboxWire), `infra/logstash/pipeline`, `data-pipelines/ingestion/mongodb`, `data-pipelines/ingestion/elasticsearch/directory_index.py`, `data-pipelines/transforms`, `infra/kafka/apply-acls.sh` |
| 확인하지 않은 것 | 운영 서버의 실제 환경 변수·커넥터 상태·토픽 오프셋, 시험(`tests/`, `simulation/`) 전용 발행 |

**표기**

- **[구현]** 기준 커밋의 코드·설정에서 확인한 사실입니다. 표시가 없으면 [구현]입니다.
- **[관측]** 운영 기록 문서에 남은 측정값입니다. 출처 문서와 시각을 함께 적습니다.
- **[가설]** 코드로 확인하지 못한 추정입니다.
- **★** 계정 성장 분석([작성자 주간 성장](../../data-pipelines/transforms/CREATOR_WEEKLY.md), `creator_weekly`)이 직접 세는 이벤트입니다. 자세한 사용처는 [7장](#7-계정-성장-분석이-쓰는-이벤트)에 있습니다.
- 코드 링크에서 `sns/`는 `services/sns/backend/tmi_sns/`, `admin/`은 `services/admin/backend/tmi_admin/`, `pipe/`는 `data-pipelines/`의 줄임입니다.

## 1. 발행 경로

```mermaid
flowchart LR
    SNS["SNS FastAPI"] -->|"write_event()"| O["MariaDB tmi.event_outbox"]
    ADM["관리자 FastAPI"] -->|"write_event()"| O
    O -->|"id ≥ 경계"| D["Debezium OutboxWire"]
    O -->|"경계 전 잔여 행"| P["Python 발행기"]
    SNS -->|"log_event()·publish()"| K
    B["SNS 화면"] -->|"POST /api/events"| SNS
    D --> K["Kafka"]
    P --> K
```

| 방식 | 함수 | 순번 `event_seq` | 유실 | 근거 |
| --- | --- | --- | --- | --- |
| 업무 이벤트: 업무 변경과 같은 트랜잭션에서 `tmi.event_outbox`에 저장 | `write_event()` | 있음(`event_outbox.id`) | 없음 | [sns/common/outbox.py:27](../../services/sns/backend/tmi_sns/common/outbox.py#L27), [admin/common/outbox.py:24](../../services/admin/backend/tmi_admin/common/outbox.py#L24) |
| 서버 행동 이벤트: 응답 처리 중 Kafka로 바로 전송 | `log_event()` → `publish()` | 없음 | 있음(대기열 초과·전송 실패) | [sns/common/event_log.py:153](../../services/sns/backend/tmi_sns/common/event_log.py#L153) |
| 화면 행동 이벤트: 브라우저가 묶어 보내고 서버가 검증 후 전송 | `collect()` → `publish()` | 없음 | 있음 | [sns/modules/events/service.py:28](../../services/sns/backend/tmi_sns/modules/events/service.py#L28) |

- 행동 이벤트도 `ACTIVITY_OUTBOX_ENABLED=1`이면 Outbox에 원래 메시지를 `activity_event`로 감싸 저장합니다([event_log.py:174](../../services/sns/backend/tmi_sns/common/event_log.py#L174), [outbox.py:49](../../services/sns/backend/tmi_sns/common/outbox.py#L49)). 기본값은 0입니다([config.py:66](../../services/sns/backend/tmi_sns/core/config.py#L66)). **[관측]** 2026-12-29 전환 기록은 두 슬롯 모두 이 값을 쓰지 않는다고 적었습니다([전환 런북 §14](../handoff/debezium-outbox-cutover.md#14-실행-기록-2026-12-29)).
- `KAFKA_BOOTSTRAP_SERVERS`가 비어 있으면 직접 발행 이벤트는 Kafka 대신 표준 출력 한 줄로 남습니다([event_log.py:146](../../services/sns/backend/tmi_sns/common/event_log.py#L146)).
- 토픽과 키는 업무 코드가 아니라 전달 계층이 `event_type` 앞부분으로 정합니다. Python 발행기 [pipe/ingestion/kafka/publisher.py:45](../../data-pipelines/ingestion/kafka/publisher.py#L45)와 Debezium [OutboxWire.java:56](../../infra/debezium/src/main/java/tmi/OutboxWire.java#L56)가 같은 표를 씁니다. 표에 없는 앞부분은 `tmi.ops.recorded.v1`입니다.
- **광고주 서비스는 이벤트를 발행하지 않습니다.** `services/advertiser`에는 Outbox·Kafka·`log_event` 호출이 없습니다. 광고 노출·클릭은 SNS가, 광고주 계정 생성의 `account.created`는 관리자 서비스가 남깁니다.

## 2. 업무 이벤트 (Outbox → Debezium·Python 발행기)

모두 `tmi.event_outbox`를 거칩니다. 소비처 열의 약어는 [6장](#6-소비처-대조)의 표를 따릅니다.

### 2.1 게시글 · `tmi.posts.changed.v1` · 키 `post_id` · `schema_version` 2

| 이벤트 | 의미·발행 조건 | 발행 서비스와 코드 | 확인된 소비처 | ★ |
| --- | --- | --- | --- | --- |
| `post.created` | 회원이 글을 저장함 | SNS [posts/service.py:262](../../services/sns/backend/tmi_sns/modules/posts/service.py#L262) | Logstash→ES 색인, 레이크 `clean.post_changes`·`post_change_tags`, Spark `content_hourly`·`abuse_watch`(N02)·`hourly_tags`·`trend_daily`, ES 디렉터리 색인 | ★ |
| `post.updated` | 작성자가 글을 고침 | SNS [posts/service.py:297](../../services/sns/backend/tmi_sns/modules/posts/service.py#L297) | Logstash→ES, 레이크 `post_changes`, `hourly_tags` | |
| `post.deleted` | 작성자가 글을 지움 | SNS [posts/service.py:318](../../services/sns/backend/tmi_sns/modules/posts/service.py#L318) | Logstash→ES(상태만 남김), 레이크, `content_hourly` | |
| `post.hidden` | 관리자 숨김 조치 | 관리자 [admin/actions/service.py:65](../../services/admin/backend/tmi_admin/modules/admin/actions/service.py#L65) (`record_post` [posts/events.py:67](../../services/admin/backend/tmi_admin/modules/posts/events.py#L67)) | Logstash→ES, 레이크, `content_hourly` | ★ |
| `post.restored` | 관리자 숨김 해제 | 관리자 위와 같은 줄 | Logstash→ES, 레이크 | |
| `post.captured` | 기존 글 최초 적재용 | **발행 코드 없음**(계약만). [4장](#4-별칭버전-차이와-설계에만-남은-항목) | 레이크 `post_changes.is_captured`, Logstash 허용 | |

### 2.2 댓글 · `tmi.comments.changed.v1` · 키 `post_id` · `schema_version` 2

| 이벤트 | 의미·발행 조건 | 발행 서비스와 코드 | 확인된 소비처 | ★ |
| --- | --- | --- | --- | --- |
| `comment.created` | 댓글·대댓글 작성. 피드 노출에서 왔으면 `impression_id` 추가 | SNS [posts/comments.py:99](../../services/sns/backend/tmi_sns/modules/posts/comments.py#L99) | Mongo `tmi.comments`, 레이크 `comment_changes`, Spark `content_hourly`·`abuse_watch`(N01)·`user_interest_live` | ★ |
| `comment.updated` | 작성자가 댓글을 고침 | SNS [posts/comments.py:202](../../services/sns/backend/tmi_sns/modules/posts/comments.py#L202) | Mongo, 레이크 | |
| `comment.deleted` | 작성자가 댓글을 지움 | SNS [posts/comments.py:229](../../services/sns/backend/tmi_sns/modules/posts/comments.py#L229) | Mongo(본문 비움), 레이크, `user_interest_live` | |
| `comment.hidden`·`comment.restored` | 관리자 숨김·해제 | 관리자 [admin/actions/service.py:65](../../services/admin/backend/tmi_admin/modules/admin/actions/service.py#L65) (`record_comment` [posts/events.py:83](../../services/admin/backend/tmi_admin/modules/posts/events.py#L83)) | Mongo, 레이크 | |
| `comment.captured` | 기존 댓글 최초 적재용 | **발행 코드 없음** | Mongo·레이크가 받을 수 있음 | |

`creator_weekly`는 `comment_changes`를 180일 읽어 제재받은 댓글의 작성자를 찾습니다. 그래서 위 댓글 이벤트 전부가 귀속에 쓰이지만, 횟수로 세는 것은 `comment.created`뿐입니다.

### 2.3 채팅 · `tmi.chat.changed.v1` · 키 `room_id` · `schema_version` 1

| 이벤트 | 의미·발행 조건 | 발행 서비스와 코드 | 확인된 소비처 |
| --- | --- | --- | --- |
| `message.created` | 채팅 메시지·첨부 저장 | SNS [chat/service.py:827](../../services/sns/backend/tmi_sns/modules/chat/service.py#L827) | Mongo `tmi.chat_messages` |
| `message.updated` | 보낸 메시지 수정 | SNS [chat/service.py:500](../../services/sns/backend/tmi_sns/modules/chat/service.py#L500) | Mongo |
| `message.deleted` | 전송 취소. `message_type=deleted`, 본문 `null` | SNS [chat/service.py:544](../../services/sns/backend/tmi_sns/modules/chat/service.py#L544) | Mongo |
| `message.captured` | 최초 적재용 | **발행 코드 없음** | Mongo가 받을 수 있음 |

채팅 토픽은 레이크와 Spark가 읽지 않습니다([lake.py:14](../../data-pipelines/transforms/lake.py#L14)의 토픽 목록에 없음). 공감(`change_reaction`)과 읽음 표시는 이벤트를 남기지 않습니다.

### 2.4 반응·관계 · `tmi.activity.recorded.v1` · 키는 행위자 · `schema_version` 1

| 이벤트 | 의미·발행 조건 | 발행 서비스와 코드 | 키 | 확인된 소비처 | ★ |
| --- | --- | --- | --- | --- | --- |
| `like.added` | 좋아요(이미 누른 경우 기록 없음). 노출에서 왔으면 `impression_id` | SNS [posts/service.py:346](../../services/sns/backend/tmi_sns/modules/posts/service.py#L346) | `user_id` | Mongo `user_activities`, 레이크 `reactions`, `content_hourly`·`abuse_watch`(N03)·`user_interest_live` | ★ |
| `like.removed` | 좋아요 취소(실제 삭제된 경우만) | SNS [posts/service.py:366](../../services/sns/backend/tmi_sns/modules/posts/service.py#L366) | `user_id` | Mongo, 레이크, `abuse_watch`, `user_interest_live` | |
| `bookmark.added` | 저장 | SNS [posts/bookmarks.py:26](../../services/sns/backend/tmi_sns/modules/posts/bookmarks.py#L26) | `user_id` | Mongo, 레이크 `reactions`, `user_interest_live` | ★ |
| `bookmark.removed` | 저장 해제 | SNS [posts/bookmarks.py:38](../../services/sns/backend/tmi_sns/modules/posts/bookmarks.py#L38) | `user_id` | Mongo, 레이크, `user_interest_live` | |
| `repost.added` | 리포스트 | SNS [posts/reposts.py](../../services/sns/backend/tmi_sns/modules/posts/reposts.py) | `user_id` | Mongo, 레이크 `reactions` | |
| `repost.removed` | 리포스트 취소 | SNS [posts/reposts.py](../../services/sns/backend/tmi_sns/modules/posts/reposts.py) | `user_id` | Mongo, 레이크 `reactions` | |
| `follow.created` | 팔로우(이미 팔로우면 기록 없음) | SNS [social/service.py:181](../../services/sns/backend/tmi_sns/modules/social/service.py#L181) | `follower_id` | Mongo, 레이크 `relations`, `abuse_watch`, `user_interest_live` | ★ |
| `follow.removed` | 언팔로우 | SNS [social/service.py:209](../../services/sns/backend/tmi_sns/modules/social/service.py#L209) | `follower_id` | Mongo, 레이크, `abuse_watch`, `user_interest_live` | |

### 2.5 계정·안전 · `tmi.ops.recorded.v1` · 키 `aggregate_id` · `schema_version` 1

| 이벤트 | 의미·발행 조건 | 발행 서비스와 코드 | 확인된 소비처 |
| --- | --- | --- | --- |
| `account.created` | 회원 가입 | SNS [accounts/service.py:77](../../services/sns/backend/tmi_sns/modules/accounts/service.py#L77) | ES 디렉터리 색인, 레이크 `account_events`(DQ-S03 가입 수 대조) |
| `account.created` | 관리자가 광고주 계정을 개설하며 회원을 함께 만듦 | 관리자 [ads/admin/service.py:340](../../services/admin/backend/tmi_admin/modules/ads/admin/service.py#L340) | 같음. 이벤트만으로는 두 경로를 구분할 수 없음 |
| `account.nickname_changed` | 프로필 닉네임 변경 | SNS [social/service.py:132](../../services/sns/backend/tmi_sns/modules/social/service.py#L132) | ES 디렉터리 색인, 레이크 |
| `account.withdrawn` | 회원 탈퇴 | SNS [accounts/service.py:141](../../services/sns/backend/tmi_sns/modules/accounts/service.py#L141) | ES 디렉터리 색인, 레이크 |
| `block.created` | 차단(팔로우 관계도 함께 삭제) | SNS [social/service.py:274](../../services/sns/backend/tmi_sns/modules/social/service.py#L274) | 레이크 `relations` |
| `block.removed` | 차단 해제 | SNS [social/service.py:289](../../services/sns/backend/tmi_sns/modules/social/service.py#L289) | 레이크 `relations` |
| `report.created` | 신고 접수 | SNS [moderation/service.py:91](../../services/sns/backend/tmi_sns/modules/moderation/service.py#L91) | 레이크 `safety_events`, `abuse_watch`(N07) |
| `moderation.action_applied` | 관리자 조치(숨김·복구·경고·정지 등) | 관리자 [admin/actions/service.py:199](../../services/admin/backend/tmi_admin/modules/admin/actions/service.py#L199) | 레이크 `safety_events` |
| `moderation.appealed` | 조치에 이의제기 | SNS [moderation/service.py:210](../../services/sns/backend/tmi_sns/modules/moderation/service.py#L210) | 레이크 `safety_events` |

- 관리자의 글·댓글 숨김은 같은 트랜잭션에서 `post.hidden`(또는 `comment.*`)과 `moderation.action_applied`를 함께 씁니다.
- 레이크 `clean.safety_events`를 읽는 곳은 품질 검사([quality.py:61](../../data-pipelines/transforms/quality.py#L61))뿐입니다. 안전 관제 배치 `safety_daily`는 이 이벤트 대신 `tmi_admin.moderation_incidents`·`tmi.reports`·`tmi.appeals`의 DB 사본과 `post.exposed`를 읽습니다([safety_daily.py:15](../../data-pipelines/transforms/safety_daily.py#L15)). 계정 성장의 제재 귀속도 DB 사본 `raw.db_moderation_actions`를 씁니다.

## 3. 행동 이벤트 (FastAPI 직접 발행)

모두 `tmi.activity.recorded.v1`, `schema_version` 1이며 `event_seq`가 없고 `received_at`이 있습니다. 키는 `payload.user_id`이고 비회원은 Kafka null입니다([event_log.py:180](../../services/sns/backend/tmi_sns/common/event_log.py#L180)).

### 3.1 서버가 만드는 행동 (`log_event()`)

| 이벤트 | 의미·발행 조건 | 코드 | 확인된 소비처 | ★ |
| --- | --- | --- | --- | --- |
| `feed.served` | 추천 피드 한 쪽 반환 | SNS [feed/recommend.py:414](../../services/sns/backend/tmi_sns/modules/feed/recommend.py#L414) | 레이크 `feed_served`(→`feed_daily`, `feed_ranking`). **Mongo는 받지 않음** | |
| `search.completed` | 첫 검색 응답 후 | SNS [search/service.py:408](../../services/sns/backend/tmi_sns/modules/search/service.py#L408) (응답 뒤 `BackgroundTasks` [search/router.py:98](../../services/sns/backend/tmi_sns/modules/search/router.py#L98)) | Mongo, 레이크 `searches`, `usage_hourly`, `abuse_watch`(N04), `search_rank_hourly` | |
| `search.refined` | 같은 검색에서 범위·정렬 변경 | 위와 같은 줄(`action != "start"`) | Mongo, 레이크 `search_refinements` | |
| `search.served` | 검색 결과 한 쪽 반환. 키·`user_id` 항상 null | SNS [search/service.py:386](../../services/sns/backend/tmi_sns/modules/search/service.py#L386) ([search/router.py:99](../../services/sns/backend/tmi_sns/modules/search/router.py#L99)) | Mongo, 레이크 `search_results` | |
| `ad.served` | 피드·검색에 광고를 넣음 | SNS [ads/serving.py:613](../../services/sns/backend/tmi_sns/modules/ads/serving.py#L613) | Mongo, 레이크 `ad_events`(→`ad_mart`) | |
| `ad.hidden` | 회원이 광고를 숨김(처음 숨길 때만) | SNS [ads/serving.py:755](../../services/sns/backend/tmi_sns/modules/ads/serving.py#L755) | Mongo, 레이크 `ad_events` | |
| `post.not_interested` | 관심 없음 표시 | SNS [posts/hidden.py:29](../../services/sns/backend/tmi_sns/modules/posts/hidden.py#L29) | 레이크 `post_feedback`, `user_interest_live`. **Mongo는 받지 않음** | |
| `post.interest_restored` | 관심 없음 해제 | SNS [posts/hidden.py:42](../../services/sns/backend/tmi_sns/modules/posts/hidden.py#L42) | 위와 같음 | |

이벤트 이름과 대상 종류의 목록은 계약 생성 코드 [events/contracts.py:75](../../services/sns/backend/tmi_sns/modules/events/contracts.py#L75)에 있습니다. `usage_hourly`는 `*.served`를 뺀 행동 토픽의 모든 회원 이벤트를 활동으로 셉니다([usage_hourly.py:171](../../data-pipelines/transforms/usage_hourly.py#L171)).

### 3.2 화면이 보내는 행동 (`POST /api/events`)

화면 대기열 [tracking/queue.js:7](../../services/sns/frontend/src/tracking/queue.js#L7)이 묶어 보내고 서버 [events/router.py:17](../../services/sns/backend/tmi_sns/modules/events/router.py#L17) → [events/service.py:95](../../services/sns/backend/tmi_sns/modules/events/service.py#L95)이 검증 후 발행합니다. `event_id`는 화면이 만들고 `session_id`·`device`가 붙습니다. 허용 이름은 [events/schemas.py:172](../../services/sns/backend/tmi_sns/modules/events/schemas.py#L172)의 7종입니다.

| 이벤트 | 의미·발행 조건 | 화면 코드 | 확인된 소비처 | ★ |
| --- | --- | --- | --- | --- |
| `post.exposed` | 게시물이 화면에 보였다 사라짐 | [tracking/exposure.js:117](../../services/sns/frontend/src/tracking/exposure.js#L117) | Mongo, 레이크 `post_exposures`, `post_surge`, `usage_hourly`, `user_interest_live`, `safety_daily`, Python `post_dwell` | ★ |
| `post.viewed` | 상세를 엶 | [composables/exposure.js:23](../../services/sns/frontend/src/composables/exposure.js#L23) | Mongo, 레이크 `post_views`, `content_hourly`, `user_interest_live`, `post_dwell` | ★ |
| `video.watched` | 동영상 시청 구간 | [tracking/exposure.js:118](../../services/sns/frontend/src/tracking/exposure.js#L118) | Mongo, 레이크 `video_watches`, `post_dwell` | ★ |
| `ad.viewed` | 광고가 1초 이상 보임 | [tracking/exposure.js:57](../../services/sns/frontend/src/tracking/exposure.js#L57) | Mongo, 레이크 `ad_events`, Python `ad_performance` | |
| `ad.exposed` | 광고가 보였다 사라짐 | [tracking/exposure.js:116](../../services/sns/frontend/src/tracking/exposure.js#L116) | 위와 같음 | |
| `ad.clicked` | 광고 클릭. 서버가 클릭 과금 콜백도 부름 | [composables/exposure.js:37](../../services/sns/frontend/src/composables/exposure.js#L37) | 위와 같음 | |
| `search.result_clicked` | 서명 확인을 통과한 검색 결과 클릭 | [tracking/search.js:36](../../services/sns/frontend/src/tracking/search.js#L36) | Mongo, 레이크 `search_clicks`(→`search_daily`) | |

광고 이벤트는 노출 토큰을 확인한 뒤 `impression_id`·`creative_id`·`campaign_id`를 서버가 채웁니다([events/service.py:67](../../services/sns/backend/tmi_sns/modules/events/service.py#L67)).

## 4. 별칭·버전 차이와 설계에만 남은 항목

**같은 이벤트의 다른 모습**

| 항목 | 실제 경로 | 근거 |
| --- | --- | --- |
| 행동 이벤트를 Outbox로 보낼 때 | 이름·UUID·내용은 같고 Outbox 행의 `payload`가 `{"activity_event": 원래 메시지}`로 감싸집니다. Kafka에는 원래 메시지만 나가며 `event_seq`가 없습니다. | [outbox.py:49](../../services/sns/backend/tmi_sns/common/outbox.py#L49), [publisher.py:133](../../data-pipelines/ingestion/kafka/publisher.py#L133), [OutboxWire.java:138](../../infra/debezium/src/main/java/tmi/OutboxWire.java#L138) |
| `post.*`·`comment.*` `schema_version` 1 | 본문 없는 옛 형식. 발행기와 Debezium이 보내지 않고 건너뜀으로 표시합니다. 현재 코드는 2만 씁니다. | [publisher.py:122](../../data-pipelines/ingestion/kafka/publisher.py#L122), [posts/events.py:89](../../services/sns/backend/tmi_sns/modules/posts/events.py#L89) |
| Outbox에 남은 옛 `search.completed` | #147 이전 형식. `activity_event`로 감싸지 않은 행은 보내지 않습니다. 현재 `search.completed`는 직접 발행입니다. | [publisher.py:62](../../data-pipelines/ingestion/kafka/publisher.py#L62), [OutboxWire.java:139](../../infra/debezium/src/main/java/tmi/OutboxWire.java#L139) |
| `account.created` 두 발행처 | SNS 가입과 관리자 광고주 개설이 같은 이름·형식을 씁니다. | 2.5절 |
| 관리자 서비스의 `ad.create`·`ad.update`·`ad.review`·`creator.review` 등 | 이벤트가 아니라 관리자 감사 기록의 `action` 값입니다. Kafka로 나가지 않습니다. | [ads/admin/service.py:319](../../services/admin/backend/tmi_admin/modules/ads/admin/service.py#L319) |

**계약이나 설계 문서에만 있고 발행 코드가 없는 것**

| 항목 | 남은 곳 | 현재 코드 |
| --- | --- | --- |
| `post.captured`, `comment.captured`, `message.captured` | 계약([contracts.py:52](../../services/sns/backend/tmi_sns/modules/events/contracts.py#L52)), [Kafka 명세 §12](kafka-event-spec.md#12-전환-순서) | 서비스·스크립트에 이를 쓰는 코드가 없습니다. 소비처(Mongo·레이크·Logstash)는 받을 준비만 되어 있습니다. |
| MongoDB `post_history` 컬렉션과 `tmi-mongo-posts` 그룹 | [Kafka 명세 §4·§9](kafka-event-spec.md#9-python-컨슈머--mongodb), Kafka 권한 [apply-acls.sh:24](../../infra/kafka/apply-acls.sh#L24) | 게시글 MongoDB 컨슈머가 없습니다. `data-pipelines/ingestion/mongodb`에는 댓글·채팅·행동 3개만 있습니다. |
| Kafka 명세 §4의 Spark 그룹 목록 | `tmi-spark-surge`·`usage`·`members`·`content`·`trend`·`lake`·`abuse` | 코드의 그룹은 `tmi-spark-surge`·`usage`·`content`·`lake`·`abuse`·`interest`·`search-rank`·`content-tag-hourly`입니다. `members`·`trend`는 Kafka를 직접 읽지 않고 레이크를 읽습니다. |
| Kafka 명세 §6.5 "안전 관제 배치가 ops 기록 사용" | [Kafka 명세 §6.5](kafka-event-spec.md#65-tmiopsrecordedv1) | `safety_daily`는 DB 사본을 읽습니다(2.5절). ops 이벤트는 레이크와 `abuse_watch`(신고), ES 디렉터리 색인(계정)이 읽습니다. |

## 5. 기타 내부 비동기 메시지와 파이프라인 전용 레코드

Kafka 업무·행동 이벤트가 아닌 메시지입니다. 계약(`contracts/events`)이 없습니다.

| 이름 | 채널 | 의미 | 코드 |
| --- | --- | --- | --- |
| `chat` | 같은 서버 SNS 프로세스 사이 유닉스 데이터그램 소켓(`WEB_CONCURRENCY ≥ 2`일 때만) | 다른 프로세스에 붙은 채팅 연결에 프레임 전달 | [chat/hub.py:44](../../services/sns/backend/tmi_sns/modules/chat/hub.py#L44), [common/peers.py:52](../../services/sns/backend/tmi_sns/common/peers.py#L52) |
| `room_closed` | 위와 같음 | 대화방 삭제 시 다른 프로세스의 연결 종료 | [chat/hub.py:55](../../services/sns/backend/tmi_sns/modules/chat/hub.py#L55) |
| `hit` | 위와 같음 | 빈도 제한 횟수 공유 | [common/ratelimit.py:43](../../services/sns/backend/tmi_sns/common/ratelimit.py#L43) |
| WebSocket `message`·`message_changed`·`room_deleted`·`read`·`ready`·`error` | 채팅 WebSocket(서버 → 화면) | 실시간 채팅 표시. 서버 간 전달은 없고 재접속 시 `after_seq`로 복구 | [chat/router.py:66](../../services/sns/backend/tmi_sns/modules/chat/router.py#L66), [chat/router.py:196](../../services/sns/backend/tmi_sns/modules/chat/router.py#L196), [chat/hub.py:61](../../services/sns/backend/tmi_sns/modules/chat/hub.py#L61) |
| 검색 기록 작업 | FastAPI `BackgroundTasks`(같은 프로세스, 응답 뒤) | `search.completed`·`refined`·`served` 발행을 응답 뒤로 미룸 | [search/router.py:98](../../services/sns/backend/tmi_sns/modules/search/router.py#L98) |
| `tmi.dlq.quarantined.v1` | Kafka | MongoDB 컨슈머가 처리하지 못한 레코드의 출처 토픽·파티션·오프셋과 오류 코드(내용 없음) | [pipe/ingestion/mongodb/consumer.py:91](../../data-pipelines/ingestion/mongodb/consumer.py#L91) |
| Debezium 하트비트·스키마 이력 | Kafka `tmi-outbox-cdc` 접두 토픽, `tmi-outbox-cdc.schema-history` | 커넥터 내부용. OutboxWire가 하트비트를 그대로 통과시킴 | [connector.json](../../infra/debezium/connector.json), [OutboxWire.java:104](../../infra/debezium/src/main/java/tmi/OutboxWire.java#L104) |
| `tmi-outbox-cdc-ack` 그룹 | Kafka 소비 | Debezium이 보낸 행을 읽어 Outbox `published_at`만 기록(확인·정리 전용) | [publisher.py:108](../../data-pipelines/ingestion/kafka/publisher.py#L108) |

알림(`notify()`)은 같은 트랜잭션의 DB 행이고, 광고 클릭 과금은 `/api/events` 처리 중 동기 콜백이라 비동기 메시지로 보지 않았습니다.

## 6. 소비처 대조

### 6.1 MongoDB 컨슈머

| 그룹 | 토픽 | 받는 이벤트 | 컬렉션 | 코드 |
| --- | --- | --- | --- | --- |
| `tmi-mongo-comments` | `tmi.comments.changed.v1` | `comment.*` 6종(v2) | `tmi.comments` | [comments.py:26](../../data-pipelines/ingestion/mongodb/comments.py#L26) |
| `tmi-mongo-chat` | `tmi.chat.changed.v1` | `message.*` 4종 | `tmi.chat_messages` | [chat.py:27](../../data-pipelines/ingestion/mongodb/chat.py#L27) |
| `tmi-mongo-activity` | `tmi.activity.recorded.v1` | 20종: `ad.*` 5, `bookmark.*` 2, `repost.*` 2, `follow.*` 2, `like.*` 2, `post.exposed`, `post.viewed`, `search.*` 4, `video.watched` | `tmi.user_activities`(30일) | [activity.py:30](../../data-pipelines/ingestion/mongodb/activity.py#L30) |

- 행동 토픽의 `feed.served`, `post.not_interested`, `post.interest_restored`는 Mongo 목록에 없어 **모르는 유형으로 무시**됩니다. 이 셋은 Spark(레이크)에서만 볼 수 있습니다.
- `tmi.posts.changed.v1`과 `tmi.ops.recorded.v1`을 읽는 Mongo 컨슈머는 없습니다.
- Mongo `user_activities`를 읽는 분석은 Python `post_dwell`·`ad_performance`입니다([post_dwell.py:11](../../data-pipelines/transforms/post_dwell.py#L11)).

### 6.2 Kafka를 직접 읽는 그 밖의 소비처

| 소비처 | 그룹 | 토픽 | 쓰는 이벤트 | 코드 |
| --- | --- | --- | --- | --- |
| Logstash → ES `tmi-posts-v2` | `tmi-es-posts` | posts | `post.*` | [10-kafka.conf:5](../../infra/logstash/pipeline/10-kafka.conf#L5) |
| ES 회원·태그 색인 | 인덱스 이름(실행 인자) | ops, posts | `account.*` 3종, `post.*` | [directory_index.py:26](../../data-pipelines/ingestion/elasticsearch/directory_index.py#L26) |
| Spark `lake_daily` | `tmi-spark-lake` | activity, posts, comments, ops | 계약이 있는 모든 이벤트(채팅 제외) → `raw.events` → `clean.*` 16개 표 | [lake.py:14](../../data-pipelines/transforms/lake.py#L14), [lake.py:138](../../data-pipelines/transforms/lake.py#L138) |
| Spark `usage_hourly` | `tmi-spark-usage` | activity | `*.served` 제외 회원 이벤트, `search.completed`, `post.exposed`(`home_*`) | [usage_hourly.py:171](../../data-pipelines/transforms/usage_hourly.py#L171) |
| Spark `post_surge` | `tmi-spark-surge` | activity | `post.exposed`(`home_*`) | [post_surge.py:152](../../data-pipelines/transforms/post_surge.py#L152) |
| Spark `abuse_watch` | `tmi-spark-abuse` | activity, posts, comments, ops | N01 `comment.created`, N02 `post.created`, N03 `like.*`·`follow.*`, N04 `search.completed`, N07 `report.created` | [abuse_watch.py:34](../../data-pipelines/transforms/abuse_watch.py#L34) |
| Spark `content_hourly` | `tmi-spark-content` | posts, comments, activity | `post.created`·`deleted`·`hidden`, `comment.created`, `like.added`, `post.viewed` | [content_hourly.py:22](../../data-pipelines/transforms/content_hourly.py#L22) |
| Spark `user_interest_live` | `tmi-spark-interest` | activity, comments | `post.exposed`·`viewed`, `like`·`bookmark`·`follow` 추가·취소, `comment.created`·`deleted`, 관심 없음 2종 | [user_interest_live.py:40](../../data-pipelines/transforms/user_interest_live.py#L40) |
| Spark `hourly_tags` | `tmi-spark-content-tag-hourly` | posts | 글 태그 | [hourly_tags.py:197](../../data-pipelines/transforms/hourly_tags.py#L197) |
| Spark `search_rank_hourly`(최근 2시간) | `tmi-spark-search-rank` | activity | `search.completed` | [search_rank_hourly.py:247](../../data-pipelines/transforms/search_rank_hourly.py#L247) |

일별 배치(`members_daily`, `member_retention`, `feed_daily`, `ad_mart`, `search_daily`, `creator_weekly` 등)는 Kafka가 아니라 `lake_daily`가 만든 `clean.*` 표를 읽습니다. 활동 정의는 [mart.py:15](../../data-pipelines/transforms/mart.py#L15)의 `ACTS` 하나를 공유합니다.

## 7. 계정 성장 분석이 쓰는 이벤트

`creator_weekly`([CREATOR_WEEKLY.md](../../data-pipelines/transforms/CREATOR_WEEKLY.md))는 Kafka를 직접 읽지 않고 레이크 `clean.*` 7일치를 읽습니다. 표의 이벤트가 하나라도 빠지면 그 주의 해당 원천이 비어 `ValueError`로 멈출 수 있습니다.

| 이벤트 | 레이크 표 | 계정 성장에서의 쓰임 | 코드 |
| --- | --- | --- | --- |
| `post.exposed` | `clean.post_exposures` | 받은 노출(`home_recommended`·`home_latest`·`home_following`만), 시청자 수, 반응률 분모 | [creator_weekly.py:57](../../data-pipelines/transforms/creator_weekly.py#L57) |
| `post.viewed` | `clean.post_views` | 받은 열람 | 위와 같음 |
| `video.watched` | `clean.video_watches` | 동영상 비율 | 위와 같음 |
| `like.added` | `clean.reactions` | 받은 좋아요(주·회원·글 쌍당 한 번) | [mart.py:29](../../data-pipelines/transforms/mart.py#L29), [creator_weekly.py:61](../../data-pipelines/transforms/creator_weekly.py#L61) |
| `bookmark.added` | `clean.reactions` | 받은 북마크(쌍당 한 번) | 위와 같음 |
| `comment.created` | `clean.comment_changes` | 받은 댓글. 그 밖의 `comment.*`는 제재 댓글의 작성자 찾기(180일) | [creator_weekly.py:68](../../data-pipelines/transforms/creator_weekly.py#L68) |
| `follow.created` | `clean.relations` | 새 팔로워 | [mart.py:33](../../data-pipelines/transforms/mart.py#L33) |
| `post.created` | `clean.post_changes` | 쓴 글 수(광고 글 제외) | [creator_weekly.py:344](../../data-pipelines/transforms/creator_weekly.py#L344) |
| `post.hidden` | `clean.post_changes` | 숨겨진 글 수(고유 글) | [creator_weekly.py:353](../../data-pipelines/transforms/creator_weekly.py#L353) |

- `*.removed`·`*.captured`는 세지 않습니다([mart.py:28](../../data-pipelines/transforms/mart.py#L28) 주석).
- 이벤트가 아닌 입력: `clean.posts`·`clean.follows`·`clean.users`(DB 사본), `raw.db_moderation_actions`(조치 DB 사본). 팔로워 수·잃은 팔로워·정지 여부·경고/숨김/정지 귀속은 이벤트가 아니라 이 사본으로 계산합니다.
- 게시 조건으로 `raw.events` 완료 표시와 `lake_daily` 중요 검사(DQ-U03·C03·C04)를 확인하므로, `lake_daily`가 읽는 네 토픽 전체가 간접 의존입니다.

## 8. 관측된 운영 사실

코드가 아니라 운영 기록 문서의 값입니다. 현재 상태를 보장하지 않습니다.

| 시각(UTC) | 내용 | 출처 |
| --- | --- | --- |
| 2026-12-29 06:53 | 커넥터 `tmi-outbox-cdc` RUNNING. `id ≥ 64144`의 미발행 행 39건 중 Python이 보낼 행 14건(post.updated 5, post.created 4, post.deleted 3, report.created 1, block.created 1) | [전환 런북 §14](../handoff/debezium-outbox-cutover.md#14-실행-기록-2026-12-29) |
| 2026-12-29 07:28 이후 | 실제로 밀린 24건 발행(account.created 10, post.updated 5, post.created 4, post.deleted 3, block.created 1, report.created 1). 07:42에 `published_at` NULL 0건 | 같음 |
| 2026-12-29 08:06–08:08 | 경계 이후 시험 행(post.created·updated·deleted, report.created, block.created·removed)을 Debezium이 한 번씩 보내고 Python은 보내지 않음 | 같음 |
| 2026-12-29 | 행동 이벤트는 `ACTIVITY_OUTBOX_ENABLED` 미설정으로 직접 발행 유지 | 같음 |

**[가설]** 위 전환 이후 모든 업무 이벤트(`OUTBOX_CDC_ALL_MIN_ID` 이후)는 Debezium이 보내고 Python 발행기는 확인·정리만 한다고 봅니다. 기준 커밋 이후의 서버 설정은 확인하지 않았습니다.

## 9. 확인 방법과 누락 가능 영역

**전수 대조 방법**

1. 세 서비스 백엔드에서 `write_event(`, `log_event(`, `publish(`, `record_post|comment|bookmark|message(` 호출을 모두 찾고 호출부의 이벤트 이름을 읽었습니다.
2. `"<대상>.<동작>"` 모양의 문자열을 서비스 전체에서 찾아 발행 목록, 계약 생성 목록([contracts.py:45](../../services/sns/backend/tmi_sns/modules/events/contracts.py#L45)·[75](../../services/sns/backend/tmi_sns/modules/events/contracts.py#L75)), 화면 허용 목록([schemas.py:172](../../services/sns/backend/tmi_sns/modules/events/schemas.py#L172)), `contracts/events/` 파일 45개와 대조했습니다. 계약은 있으나 발행이 없는 것은 `*.captured` 3종뿐입니다.
3. Outbox 라우팅은 Python 발행기와 OutboxWire의 표를, 소비는 Mongo 컨슈머의 `EVENT_TYPES`, Logstash 입력, `lake.py`의 표 정의, Spark 작업의 `subscribe`·`event_type` 조건을 읽었습니다.
4. Kafka·Outbox·큐·WebSocket·`BackgroundTasks`·`asyncio.create_task`·스레드 키워드로 그 밖의 비동기 경로를 찾았습니다.

**누락 가능 영역**

- 이벤트 이름을 실행 중에 조합하는 곳(관리자 숨김의 `f"{target_type}.{change}"`처럼)은 문자열 검색에 잡히지 않습니다. 확인한 조합은 관리자 숨김·복구 하나입니다.
- `tests/`, `simulation/`의 시험용 발행과 운영 스크립트(`scripts/`)의 일회성 Outbox 쓰기는 범위 밖입니다.
- Spark 일별 배치의 표 단위 사용처는 표 이름 검색으로 찾았습니다. 열 단위 사용은 확인하지 않았습니다.
- 운영 서버의 환경 변수(`KAFKA_BOOTSTRAP_SERVERS`, `ACTIVITY_OUTBOX_ENABLED`, CDC 경계)와 실제 켜진 컨슈머·Spark 작업은 확인하지 않았습니다.
