# Kafka 이벤트 명세 (초안)

Kafka 이벤트를 발행하거나 소비할 때는 [이벤트별 JSON Schema](../../contracts/events/)와 [메시지 예제](../../contracts/events/examples/)를 기준으로 삼으세요. 새 이벤트의 발생 조건과 기록 단위는 [이벤트 로그](event-log.md)에서 확인하세요.

2026-12-23 초안은 구현 전에 토픽 이름과 메시지 형식을 확정하기 위해 작성했습니다. 아래 [전환 계획](#12-전환-순서)과 [검토 항목](#13-정할-것)은 당시 기록입니다. 이후 결정한 발행 방식과 적용 범위는 다음 절에 구분했습니다.

- 범위: 게시글, 댓글·대댓글, 채팅, 사용자 행동
- Kafka는 ZooKeeper 모드로 브로커 한 대와 ZooKeeper 한 대를 사용합니다. 복제 설정은 [4.1](#41-단일-브로커-운영)에 있습니다.
- 관련: [사용자 행동 이벤트 명세](behavior-events.md), [ERD](erd.md), [검색 구조](search-architecture.md), [팀 가이드라인 §6](../team/guideline.md#6-이벤트데이터-규칙)

## 1. 전체 흐름

[2026-12-29 발행 결정](../../infra/debezium/README.md)과 [2026-12-30 MongoDB 적재 결정](../adr/0001-keep-python-mongodb-consumers.md)을 기준으로 합니다. 실제 전환 상태는 [전환 절차](../handoff/debezium-outbox-cutover.md)에서 따로 확인하세요.

```mermaid
flowchart TD
    F["FastAPI"] -->|"업무 변경과 같은 트랜잭션"| M["MariaDB 업무 표와 event_outbox"]
    M -->|"전환 대상 INSERT"| D["Debezium"]
    M -->|"전환 전 잔여 행"| P["Python 발행기"]
    D --> K["Kafka"]
    P --> K
    F -->|"조회·노출·검색 등 직접 발행"| K
    K -->|"tmi.posts.changed.v1"| L["Logstash"] --> E["Elasticsearch"]
    K --> C["Python 컨슈머"] --> G["MongoDB"]
    K --> S["Spark"]
```

| 구분 | 발행 방식 | 장애 시 확인할 내용 |
| --- | --- | --- |
| 글·댓글·채팅·좋아요·북마크·팔로우·계정·차단·신고·관리 조치 | 업무 변경과 함께 Outbox에 저장합니다. 전환 범위에서는 Debezium이 신규 INSERT를 읽습니다. | Outbox의 `id`가 업무 이벤트의 `event_seq`입니다. 발행 경계와 Kafka 도착 확인을 대조하세요. |
| 조회·노출·동영상·검색·광고 행동 | `ACTIVITY_OUTBOX_ENABLED=0`에서 FastAPI가 직접 보냅니다. 행동 이벤트에는 `event_seq`가 없습니다. | 발행에 실패한 행동은 유실될 수 있습니다. Outbox로 복구할 수 없습니다. |

`ACTIVITY_OUTBOX_ENABLED=1`을 사용하는 별도 환경에서는 행동도 Outbox를 거칩니다. 이때도 메시지의 UUID와 행동 필드는 유지합니다. **토픽만으로 발행 경로를 판단하지 마세요.** 좋아요와 검색은 모두 `tmi.activity.recorded.v1`에 들어갑니다.

아래는 업무 변경 이벤트의 설계 원칙입니다.

| 원칙 | 이유 |
|---|---|
| **MariaDB가 업무 상태의 원본**이고 ES와 MongoDB는 사본 | 현재 상태가 다르면 MariaDB를 기준으로 다시 적재합니다. 직접 발행한 행동 이력은 예외입니다. |
| 저장과 이벤트 기록을 **한 트랜잭션**으로 묶음(Outbox) | FastAPI가 DB와 Kafka에 따로 쓰면 한쪽만 성공할 때 어긋남 |
| 이벤트에 **바뀐 뒤의 내용 전체**를 담음 | Logstash와 컨슈머가 MariaDB를 다시 읽지 않아도 됨 |
| 같은 메시지를 **두 번 받아도 결과가 같게** 만듦 | 장애 뒤에는 같은 메시지가 다시 올 수 있음 |
| Kafka가 멈춰도 **글쓰기와 채팅은 계속됨** | 이벤트는 Outbox에 쌓였다가 복구 뒤 나감 |

채팅의 실시간 전달은 지금처럼 WebSocket이 맡습니다. Kafka는 저장된 메시지를 MongoDB로 옮기는 데 씁니다.

## 2. 처음 상태와 바꾼 것

2026-12-23에 정한 일이고 2026-12-28 기준으로 모두 개발했습니다.

| 처음 | 바꾼 것 |
|---|---|
| `event_outbox`에 쌓기만 하고 보내는 프로그램이 없음 | 발행기 개발 |
| `post.created` 등에 글 번호만 있고 **제목·본문이 없음** | 내용을 담도록 확장(`schema_version` 2) |
| 숨김·복구는 `moderation.action_applied`만 남아, 글 이벤트와 순서를 맞출 수 없음 | `post.hidden`·`post.restored`(댓글도 같음)를 함께 기록 |
| `comment.updated`에 글 번호가 없음 | `post_id` 추가. 파티션 키로 필요 |
| 채팅은 이벤트를 남기지 않음 | `message.created`·`updated`·`deleted` 추가 |
| 검색·광고 노출은 표준 출력에만 남음 | `common/event_log.py`에서 Kafka로 전송 |
| 조회·클릭을 받는 `POST /api/events`가 없음 | 개발 |

## 3. 메시지 형식

값은 UTF-8 JSON입니다. 모든 토픽이 같은 겉모양을 씁니다.

```json
{
  "event_id": "9d4277b0-478c-4e49-be65-6df5847146c9",
  "event_seq": 10482,
  "event_type": "post.updated",
  "schema_version": 2,
  "occurred_at": "2026-12-23T02:05:07.123Z",
  "aggregate_type": "post",
  "aggregate_id": 50605,
  "payload": { }
}
```

| 필드 | 뜻 |
|---|---|
| `event_id` | UUID. 다시 보내도 같은 값. **중복을 거르는 기준** |
| `event_seq` | `event_outbox.id`. 같은 대상 안에서 항상 커짐. **무엇이 최신인지 판단하는 기준**. Outbox를 거치지 않는 행동 이벤트에는 없음 |
| `event_type` | `대상.과거형 동작`. [6장](#6-이벤트-목록) |
| `schema_version` | 필드의 뜻이 바뀌면 올림. 필드 추가만 하면 올리지 않음 |
| `occurred_at` | 일어난 시각(UTC, 밀리초). 집계 기준이며 순서 판단에는 쓰지 않음 |
| `aggregate_type`, `aggregate_id` | 바뀐 대상 |

- 메시지 헤더에도 `event_type`과 `schema_version`을 넣습니다. 본문을 읽지 않고 거를 수 있습니다.
- 모르는 `event_type`이나 필드는 **무시**합니다. 그래야 새 이벤트를 추가해도 기존 컨슈머가 멈추지 않습니다.
- 형식은 `contracts/events/<event_type>.v<N>.json`(JSON Schema)에, 예시는 `contracts/events/examples/`에 두고 CI에서 검사합니다.

## 4. 토픽

토픽은 `tmi.<도메인>.<과거형 동작>.v<버전>`으로 이름을 정합니다. 메시지의 `event_type`으로 도메인 안에서 발생한 개별 동작을 구분합니다.

| 토픽 | 메시지 키 | 파티션 | 보존 | 받는 곳(consumer group) |
|---|---|---:|---|---|
| `tmi.posts.changed.v1` | `post_id` | 6 | 7일 | Logstash(`tmi-es-posts`), 아래 Spark 작업 |
| `tmi.comments.changed.v1` | **`post_id`** | 6 | 7일 | MongoDB(`tmi-mongo-comments`) |
| `tmi.chat.changed.v1` | `room_id` | 6 | **3일** | MongoDB(`tmi-mongo-chat`) |
| `tmi.activity.recorded.v1` | `user_id`(비회원은 키 없음) | 6 | 7일 | MongoDB(`tmi-mongo-activity`) |
| `tmi.ops.recorded.v1` | 회원·신고·조치 번호 | 3 | 7일 | 아래 Spark 작업 |
| `tmi.dlq.quarantined.v1` | 원래 키 | 1 | 14일 | 사람이 확인 |

- **Spark 작업**도 토픽을 읽습니다. 작업별 그룹은 다음과 같습니다. `tmi-spark-surge`, `tmi-spark-usage`, `tmi-spark-search-rank`(행동), `tmi-spark-interest`(행동·댓글), `tmi-spark-content`(글·댓글·행동), `tmi-spark-content-tag-hourly`(글), `tmi-spark-lake`, `tmi-spark-abuse`(글·댓글·행동·운영). 나머지 배치는 Kafka 대신 레이크를 읽습니다. [작업 목록](../../data-pipelines/transforms/README.md)
- **받는 곳마다 consumer group을 따로 씁니다.** 한쪽이 멈추거나 처음부터 다시 읽어도 다른 쪽에 영향이 없습니다.
- 토픽 자동 생성은 끄고 스크립트로 만듭니다. 이름을 잘못 쓰면 바로 오류가 나야 합니다.
- 형식을 호환되지 않게 바꿀 때는 새 토픽(`.v2`)을 만들어 옮깁니다.

### 4.1 단일 브로커 운영

| 항목 | 값 |
|---|---|
| 구성 | ZooKeeper 모드, Kafka 브로커 한 대와 ZooKeeper 한 대 |
| 복제 계수 | 서비스 토픽과 내부 토픽에 1 적용 |
| 최소 동기 복제본 | `min.insync.replicas=1`, 트랜잭션 상태 토픽도 1 적용 |
| 파티션 | §4의 토픽별 파티션 수 적용 |

설치와 토픽·권한 적용은 [Kafka 운영 안내](../../infra/kafka/README.md)를 따릅니다.

- **멈추면:** 글쓰기와 채팅은 계속되고 Outbox에 쌓였다가 복구 뒤 나갑니다. 행동 이벤트는 그동안 잃습니다.
- **디스크를 잃으면:** 발행이 끝난 Outbox 행을 7일(채팅은 1일) 보관하므로, `published_at`을 비워 다시 보냅니다. 그보다 오래됐으면 처음 적재를 다시 실행합니다. 두 경우 모두 받는 쪽이 중복을 거릅니다.

## 5. 순서 보장

Kafka는 **한 파티션 안에서만** 순서를 지킵니다. 그래서 순서가 중요한 것끼리 같은 키를 씁니다.

| 지켜야 하는 순서 | 방법 |
|---|---|
| 한 글의 작성 → 수정 → 숨김 → 삭제 | 키 `post_id` |
| 한 글에 달린 댓글과 대댓글 | 키 `post_id`. `comment_id`를 쓰면 원댓글보다 대댓글이 먼저 올 수 있음 |
| 한 대화방의 메시지 | 키 `room_id`. 화면 표시 순서는 메시지의 `seq` |
| 한 회원의 행동 | 키 `user_id` |
| 서로 다른 글·대화방 사이 | **보장하지 않음.** 필요하지 않음 |
| 토픽 사이(글과 댓글) | **보장하지 않음.** 댓글이 글보다 먼저 와도 저장할 수 있어야 함 |

### 5.1 파티션은 처음부터 6개

- 파티션 수를 바꾸면 같은 키가 다른 파티션으로 갈 수 있어 순서가 깨집니다([Confluent 문서](https://docs.confluent.io/kafka/operations-tools/partition-determination.html)). 그래서 여유 있게 정하고 **늘리지 않습니다.** 꼭 늘려야 하면 새 토픽을 만들어 옮깁니다.
- 지금 규모(하루 글 약 5천 건 가정)에는 1개로도 충분합니다. 6개면 컨슈머를 1·2·3·6대로 늘릴 때 고르게 나뉩니다.
- 사람이 몰리는 대화방 하나는 파티션 하나가 맡습니다. 한 방은 최대 20명이라 문제가 되지 않습니다.
- 키는 숫자를 문자열로 바꾼 값(`"50605"`)입니다. Python 클라이언트의 기본 분배 방식은 Java와 다르므로 `partitioner=murmur2_random`으로 맞춥니다([librdkafka 설정](https://github.com/confluentinc/librdkafka/blob/master/CONFIGURATION.md)). 나중에 Spark 등이 같은 토픽에 써도 같은 파티션으로 갑니다.

### 5.2 파티션만으로는 부족한 경우

다시 보내기, 처음부터 다시 읽기, Logstash의 병렬 처리 때문에 **옛 메시지가 나중에 처리될 수 있습니다.** 그래서 받는 쪽은 `event_seq`를 비교해 더 작으면 버립니다.

| | 역할 |
|---|---|
| 파티션 키 | 평소에 순서대로 오게 함 |
| `event_seq` 비교 | 순서가 바뀌거나 두 번 와도 **마지막 상태가 맞게** 함 |

`event_seq`가 실제 변경 순서와 같으려면, 이벤트를 쓰기 전에 대상 행을 잠가야 합니다. 지금 코드는 글·댓글의 수정·삭제·숨김에서 대상 행을, 채팅에서 대화방 행을 먼저 잠급니다. 임시 MariaDB에서 같은 글과 댓글을 각각 60번 동시에 수정해 `event_seq` 순서와 `version` 순서가 같은 것을 확인했습니다. **새 이벤트를 추가할 때도 잠근 뒤에 `write_event`를 호출합니다.**

`posts.version`은 쓰지 않습니다. 삭제할 때 올라가지 않고, 채팅 메시지에는 버전이 없습니다.

## 6. 이벤트 목록

현재 코드의 발행 지점과 소비처, 이 명세와 구현의 차이(게시글 MongoDB 컨슈머, Spark 그룹 등)는 [이벤트 목록](event-catalog.md#4-별칭버전-차이와-설계에만-남은-항목)에 정리했습니다.

### 6.1 `tmi.posts.changed.v1`

`post.created`, `post.updated`, `post.hidden`, `post.restored`, `post.deleted`, `post.captured`(처음 적재용)

```json
{ "post_id": 50605, "author_id": 16301, "status": "active", "version": 2,
  "title": "제목", "content": "본문", "tags": ["사진"],
  "created_at": "2026-12-23T01:29:26.636Z", "updated_at": "2026-12-23T01:31:02.100Z" }
```
- `status`는 `active`·`hidden`·`deleted`입니다. **`active`가 아니면 `title`과 `content`는 `null`, `tags`는 빈 목록입니다.**
- 좋아요·댓글 수는 넣지 않습니다. 너무 자주 바뀌고, 화면은 MariaDB에서 읽습니다.

### 6.2 `tmi.comments.changed.v1`

`comment.created`, `comment.updated`, `comment.hidden`, `comment.restored`, `comment.deleted`, `comment.captured`

```json
{ "comment_id": 25571, "post_id": 50605, "parent_id": null, "author_id": 16301,
  "status": "active", "version": 1, "content": "댓글",
  "created_at": "…", "updated_at": "…" }
```
- `parent_id`가 `null`이면 원댓글, 아니면 **항상 원댓글의 번호**입니다. 대댓글에 단 답글도 같은 원댓글을 가리킵니다.
- `active`가 아니면 `content`는 `null`입니다.

### 6.3 `tmi.chat.changed.v1`

`message.created`, `message.updated`, `message.deleted`, `message.captured`

```json
{ "message_id": 36, "room_id": 7, "seq": 12, "sender_id": 16301,
  "message_type": "text", "body": "안녕", "ref_id": null, "reply_to_id": null,
  "created_at": "…" }
```
- **채팅 본문을 담습니다.** "본문을 이벤트에 넣지 않는다"는 이전 규칙은 2026-12-23 합의로 바꿨습니다. 이 토픽에만 넣고, **로그에는 계속 남기지 않습니다.**
- 전송을 취소하면 `message_type`은 `deleted`, `body`와 `ref_id`는 `null`입니다.
- 사진·동영상은 파일을 보내지 않고 `ref_id`(미디어 번호)만 보냅니다.
- 공감과 읽음 표시는 이번 범위에 넣지 않습니다.

### 6.4 `tmi.activity.recorded.v1`

| `event_type` | 보내는 곳 | `payload` |
|---|---|---|
| `like.added`, `like.removed` | Outbox | `user_id`, `post_id` |
| `follow.created`, `follow.removed` | Outbox | `follower_id`, `followee_id` |
| `bookmark.added`, `bookmark.removed` | Outbox | `user_id`, `post_id`. 새로 추가 |
| [`feed.served`](../../contracts/events/feed.served.v1.json) | FastAPI | `user_id`, `feed_request_id`, `ranker_version`, `first_position`, `post_ids`, `candidate_sources` |
| [`post.not_interested`](../../contracts/events/post.not_interested.v1.json), [`post.interest_restored`](../../contracts/events/post.interest_restored.v1.json) | [FastAPI](../../services/sns/backend/tmi_sns/modules/posts/hidden.py) | `user_id`, `post_id`. 관심 없음 표시에는 `impression_id`를 추가할 수 있습니다. |
| `search.completed` | FastAPI | `user_id`, `search_id`, `keyword_id`, `scope`, `result_count`, `latency_ms` |
| `search.refined` | FastAPI | `search.completed` 필드와 `change`, `sort` |
| [`search.served`](../../contracts/events/search.served.v1.json) | FastAPI | `user_id=null`, `search_id`, `scope`, `sort`, `rank_basis`, `first_position`, `post_ids` |
| `post.exposed`, `post.viewed`, `video.watched` | `POST /api/events` | [사용자 행동 이벤트 명세](behavior-events.md) |
| `search.result_clicked` | `POST /api/events` | `user_id`, `search_id`, `scope`, `sort`, `object_type`, `object_id`, `rank` |
| `ad.served`, `ad.hidden` | FastAPI가 바로 | `user_id`, `impression_id`, `creative_id`, `campaign_id`, `placement`. 2026-12-29부터 `ad.served`에 `slot_index`(광고 칸), `match_reason`(`interest`, `general`, 검색 문맥은 `context`), `is_personalized`(맞춤형 광고를 켰는지)를 더함. 검색 광고(`placement=search`)를 요청하기 전에 새 계약을 읽는 컨슈머부터 배포합니다. |
| `ad.viewed`, `ad.exposed`, `ad.clicked` | `POST /api/events` | 노출 토큰을 확인한 뒤 `impression_id`, `creative_id`, `campaign_id`, `user_id`를 채워 보냄. 형식은 `contracts/events/` |

- 화면에서 보낸 행동 이벤트의 `event_id`는 화면이 만들고, `session_id`와 `received_at`이 더 있습니다.
- `user_id`는 서버가 로그인 정보로 채웁니다. 비회원은 `null`입니다. 팔로우의 메시지 키는 `follower_id`입니다.
- 검색어 원문은 넣지 않습니다. 완료와 변경은 `keyword_id`를 포함하며 클릭과는 `search_id`로 연결합니다. [행동 명세](behavior-events.md#33-검색-행동)에 따라 서명 검증을 마친 클릭만 발행합니다.
- `search.served`의 `aggregate_type`은 `search`, `aggregate_id`는 0입니다. 회원 여부와 관계없이 메시지 키와 `user_id`는 `null`입니다. 기존 완료·변경 기록과 분리해 응답을 보낸 뒤에 수집하며, 행동 Outbox를 쓰는 경우에도 별도 트랜잭션을 씁니다. 수집 실패 시 예외 종류만 기록하고 검색 응답을 유지합니다.
- FastAPI가 바로 보내는 이벤트는 **유실될 수 있습니다.** 응답을 늦추지 않으려고 전송 대기열에 넣고 바로 응답하며, 잃어버린 수를 지표로 봅니다. 업무 데이터가 아니므로 받아들입니다.

### 6.5 `tmi.ops.recorded.v1`

Outbox의 `account.*`, `block.*`, `report.created`, `moderation.*` 등을 보냅니다. 초안 당시에는 소비자가 없어도 미발행 행이 남지 않도록 발행했습니다. 현재 [데이터 레이크](../../data-pipelines/transforms/LAKE_DAILY.md)와 [반복 활동 탐지](../../data-pipelines/transforms/ABUSE_WATCH.md)가 이 기록을 읽습니다. [안전 관제 배치](../../data-pipelines/transforms/SAFETY_DAILY.md)는 DB 사본을 씁니다.

## 7. FastAPI와 Outbox 발행기

**FastAPI**
- 업무 변경은 지금처럼 `write_event()`를 씁니다. 토픽과 키는 발행기가 정하므로 업무 코드는 Kafka를 몰라도 됩니다.
- 행동 이벤트만 `log_event()`에서 바로 보냅니다. `KAFKA_BOOTSTRAP_SERVERS`가 비어 있으면 지금처럼 표준 출력에 남깁니다.
- `POST /api/events`는 전송 대기열이 가득 차면 503을 줍니다. 화면은 같은 `event_id`로 최대 3번 다시 보냅니다.

**접속 설정** (환경 변수, 형식은 `services/sns/backend/.env.example`)

| 변수 | 값 |
|---|---|
| `KAFKA_BOOTSTRAP_SERVERS` | 운영 중인 단일 브로커의 주소 |
| `KAFKA_SECURITY_PROTOCOL` | `PLAINTEXT`(기본값), `SSL`, `SASL_PLAINTEXT`, `SASL_SSL`. 브로커의 리스너와 같아야 함 |
| `KAFKA_SASL_MECHANISM` | `PLAIN`, `SCRAM-SHA-256`, `SCRAM-SHA-512`(기본값) |
| `KAFKA_USERNAME`, `KAFKA_PASSWORD` | FastAPI는 `tmi_activity_api` 계정을 씀. 비밀번호는 서버에만 둠 |
| `KAFKA_CA_FILE` | 직접 만든 인증서를 쓸 때 CA 파일 경로 |

- 값이 서로 맞지 않으면(예: 계정만 있고 비밀번호가 없음) 서버가 켜지지 않습니다. 이벤트가 조용히 버려지지 않게 하기 위해서입니다.
- 보내지 못하면 1분에 한 번 건수와 이유를 오류 로그에 남깁니다. 권한이 없으면 `TOPIC_AUTHORIZATION_FAILED`, 연결이나 로그인에 실패하면 `_MSG_TIMED_OUT`입니다.
- 브로커가 알려 주는 주소(`advertised.listeners`)에 FastAPI 서버에서 접속할 수 있어야 합니다. 호스트 이름이면 서버에서 그 이름을 찾을 수 있어야 합니다.

**Outbox 발행 경계**

- `OUTBOX_CDC_MIN_ID`부터 지정한 유형을, `OUTBOX_CDC_ALL_MIN_ID`부터 모든 유형을 Debezium이 발행합니다. [커넥터 설정](../../infra/debezium/README.md)의 `TMI_CDC_MIN_ID`와 `TMI_CDC_ALL_MIN_ID`에 각각 대응합니다.
- Python 발행기는 전환되지 않은 유형이나 경계 전의 잔여 행만 보냅니다. 전환한 행은 Kafka 도착 확인 후 `published_at`을 기록하고 보관 기간에 따라 정리합니다. 아래 발행 절차는 Python이 직접 전송할 행에만 적용합니다.

**발행기** ([`data-pipelines/ingestion/kafka/publisher.py`](../../data-pipelines/ingestion/kafka/README.md), 별도 프로세스)
1. `published_at IS NULL`인 행을 `id` 순서로 최대 200건 읽습니다. 없으면 0.5초 쉽니다.
2. 토픽과 키를 정해 보냅니다.
3. Kafka가 받았다고 확인한 행만 `published_at`을 채웁니다.

| 설정 | 값 | 이유 |
|---|---|---|
| 동시 실행 | **하나만.** MariaDB 이름 잠금(`GET_LOCK`) | 둘이 나눠 보내면 같은 글의 순서가 바뀔 수 있음. `SKIP LOCKED`로 나누지 않음 |
| `enable.idempotence` | `true` | 재시도해도 중복·순서 바뀜이 없음 |
| `acks` | `all` | 한 대일 때는 `1`과 같지만, 늘렸을 때 고치지 않아도 됨 |
| `message.timeout.ms` | `0`(제한 없음) | 시간이 다 된 앞의 이벤트만 빠지고 뒤의 것이 먼저 나가면 순서가 바뀜. Kafka가 돌아올 때까지 기다림 |
| 라이브러리 | `confluent-kafka` | Python 3.13 설치 파일 제공, 위 설정 지원 |

- 보내기는 성공했는데 `published_at`을 채우기 전에 멈추면 같은 이벤트를 다시 보냅니다. 받는 쪽이 거릅니다.
- 발행이 끝난 행은 7일 뒤 지웁니다. **채팅 행은 본문이 있으므로 1일 뒤 지웁니다.**

## 8. Logstash → Elasticsearch

`tmi.posts.changed.v1`만 읽습니다. **어떤 이벤트든 문서 전체를 덮어쓰고, 지우지 않습니다.** 숨기거나 지운 글은 `status`가 바뀌고 제목·본문이 비워집니다. 검색은 이미 `status=active`만 찾습니다.

[실행 설정과 시험 절차](../../infra/logstash/README.md)를 기준으로 합니다. 설정 변경 시 아래 파일과 격리 시험을 함께 확인합니다.

| 단계 | 설정 | 동작 |
|---|---|---|
| 입력 | [10-kafka.conf](../../infra/logstash/pipeline/10-kafka.conf) | 개발망에서는 Kafka 계정과 CA 없이 `PLAINTEXT`로 `tmi-es-posts` 그룹에 참여합니다. plain 코덱으로 메시지 경계를 유지하고 Kafka 키·파티션·오프셋을 읽습니다. |
| 변환 | [20-filter.conf](../../infra/logstash/pipeline/20-filter.conf), [post.rb](../../infra/logstash/pipeline/post.rb) | 키와 게시물 ID, 스키마 버전 2, 이벤트 종류와 상태를 검증합니다. 공개 글은 6개 필드, 비공개 글은 제목과 본문을 뺀 4개 필드로 문서를 만듭니다. |
| 출력 | [90-elasticsearch.conf](../../infra/logstash/pipeline/90-elasticsearch.conf) | HTTPS로 `tmi-posts-v2`에 씁니다. 문서 ID는 게시물 ID이고 외부 버전은 Outbox의 `event_seq`입니다. 검색은 읽기 별칭 `tmi-posts`를 사용합니다. |

- **순서와 삭제** — `external_gte`는 이전 버전을 409로 거절하고 같은 버전은 허용합니다. 같은 번호로 재발행할 때는 같은 내용을 보내야 합니다. 숨김·삭제 상태와 버전을 남겨 늦게 온 이벤트가 글을 되살리지 못하게 합니다.
- **실패 문서** — 형식 오류는 원문 없이 오류 코드와 위치 정보를 로컬 거부 파일에 남깁니다. ES의 문서별 400·404 오류는 [전용 DLQ](../../infra/logstash/logstash.yml.example)에 최대 256 MiB, 2일 동안 보관합니다. 409는 DLQ에 쌓지 않습니다.
- **유실 점검** — `enable_auto_commit=false`여도 큐에 들어간 시점에 소비 위치를 기록할 수 있습니다. ES 저장 전에 디스크가 유실될 수 있어 MariaDB와의 일일 대조가 필요합니다([#252](https://github.com/encore-ai-campus/mlo-03-p3-team3/issues/252)).

## 9. Python 컨슈머 → MongoDB

| 컬렉션 | `_id` | 방식 | 인덱스 |
|---|---|---|---|
| `post_history` (**미구현**) | `event_id` | **이력을 모두 쌓음** (작성·수정·숨김·삭제) | `(post_id, event_seq)`, `(author_id, occurred_at)` |
| `comments` | `comment_id` | 마지막 상태만 유지 | `(post_id, parent_id, created_at)`, `author_id` |
| `chat_messages` | `message_id` | 마지막 상태만 유지 | `(room_id, seq)` 유일 |
| `user_activities` | `event_id` | 모두 쌓음 | `(user_id, occurred_at)`, `(event_type, occurred_at)`, **30일** 뒤 자동 삭제 |

**쓰는 방법**
- 쌓는 컬렉션: `_id`가 `event_id`라 두 번 받으면 중복 오류가 나고, 이 오류는 정상으로 봅니다. `post.captured`은 그 글의 이력이 하나도 없을 때만 넣습니다. 그래야 처음 적재를 다시 해도 이력이 늘지 않습니다.
- 마지막 상태만 두는 컬렉션: 번호가 더 클 때만 바꿉니다.

```python
collection.update_one(
    {"_id": comment_id, "event_seq": {"$lt": event_seq}},
    {"$set": {**payload, "event_seq": event_seq}},
    upsert=True,
)  # 이미 더 새로운 값이 있으면 DuplicateKeyError가 난다. 정상으로 보고 넘어간다.
```

**읽은 위치 저장**
1. `enable.auto.commit=false`로 두고, **MongoDB에 저장한 뒤** 위치를 저장합니다. 순서가 반대면 멈췄을 때 메시지를 잃습니다.
2. 최대 200건씩 모아 처리합니다. 한 묶음에 같은 `_id`가 여러 번 있으면 `event_seq`가 가장 큰 것만 씁니다.
3. 파티션을 다른 컨슈머로 넘기기 전에 처리하던 묶음을 끝내고 위치를 저장합니다.

**삭제와 전송 취소:** `comments`와 `chat_messages`는 본문을 비우고 상태만 남깁니다. `post_history`는 삭제 이벤트를 받으면 그 글의 이전 이력에서도 제목과 본문을 비웁니다.

## 10. 실패했을 때

| 상황 | 동작 | 복구 |
|---|---|---|
| Kafka 중단 | 글쓰기·채팅은 정상. Outbox에 쌓임. 행동 이벤트는 유실 | 복구되면 발행기가 이어서 보냄 |
| 발행기 중단 | 해당 발행 경로의 처리가 지연됨 | Debezium과 Python의 담당 범위를 확인합니다. 중단한 발행기를 복구하면 이어서 처리합니다. |
| MongoDB 중단 | 컨슈머가 읽은 위치를 넘기지 않고 다시 시도 | 자동. **보존 기간(3~7일)보다 오래 멈추면** 처음 적재를 다시 실행 |
| ES 중단 | Logstash가 계속 다시 시도 | 자동. Logstash까지 멈췄으면 하루 한 번 대조로 빠진 글을 확인 |
| MariaDB를 백업으로 되돌림 | `event_seq`도 옛 값으로 돌아가 새 변경이 거절될 수 있음 | ES 색인과 MongoDB를 새로 만들고 처음 적재를 실행 |
| Python 컨슈머의 메시지가 잘못됨 | 3번 시도한 뒤 `tmi.dlq.quarantined.v1`에 기록하고 다음으로 진행 | 원인을 고치고 다시 처리 |
| ES·MongoDB를 처음부터 다시 만들기 | - | 처음 적재(`*.captured`)를 다시 실행 |

`tmi.dlq.quarantined.v1`에는 **원래 토픽·파티션·위치와 오류 종류만** 넣고 내용은 넣지 않습니다. 채팅 본문이 더 오래 남지 않게 하기 위해서입니다.

볼 지표는 [파이프라인 대시보드](../../infra/monitoring/README.md)에 있는 이름을 씁니다: `tmi_outbox_pending`(미발행 수), `kafka_consumergroup_lag`(밀린 메시지), `tmi_quarantine_events_total`(DLQ 수). 목표는 저장한 뒤 **5초 안에** 검색과 MongoDB에 반영되는 것입니다(제안).

## 11. 개인정보와 보존

| 데이터 | 규칙 |
|---|---|
| 이메일, 비밀번호, 토큰, IP, 검색어 원문 | 어떤 토픽에도 넣지 않음. `check_payload()`가 막음 |
| 채팅 본문 | `tmi.chat.changed.v1`, 발행 전후의 Outbox(최대 1일), MongoDB `chat_messages`에만 둠. 로그 금지 |
| 전송 취소한 본문 | MongoDB에서는 바로 비워지지만 **Kafka에는 최대 3일, Outbox에는 최대 1일 남음** |
| 삭제·숨김 글과 댓글 | ES와 MongoDB에서는 바로 비워지고, Kafka에는 최대 7일 남음 |

채팅 토픽은 발행기와 MongoDB 컨슈머만 읽고 쓸 수 있게 계정별 권한(ACL)을 나눕니다. Kafka·MongoDB 접속 정보는 환경 변수로만 받습니다.

## 12. 전환 순서

이 절은 초기 파이프라인의 전환 계획입니다. Debezium 적용 순서는 [별도 전환 절차](../handoff/debezium-outbox-cutover.md)를 따릅니다. 2026-12-24 게시물 검색 전환에서는 4단계의 이벤트 발행에 앞서 MariaDB 스냅샷을 ES에 직접 적재했습니다. [실제 대조 결과](../../infra/logstash/README.md#ls06-운영-연동-결과)와 [#247](https://github.com/encore-ai-campus/mlo-03-p3-team3/issues/247)의 최초 적재 범위를 구분합니다.

1. Kafka와 토픽, MongoDB와 컬렉션을 준비합니다.
2. FastAPI를 `schema_version` 2로 바꿔 배포합니다. Kafka가 없어도 동작합니다.
3. 백엔드 두 대가 **모두** 새 버전이 된 것을 확인한 뒤 발행기를 켭니다. 내용이 없는 옛 게시글·댓글 이벤트(버전 1)는 보내지 않고 건너뜀으로 표시합니다.
4. **처음 적재:** 이미 있는 글·댓글·메시지를 한 건씩 잠그고 `*.captured`으로 Outbox에 넣습니다. 적재 중에 수정돼도 `event_seq`가 더 커서 새 값이 남습니다. 운영 DB에 쓰는 작업이므로 승인 후 실행합니다.
5. ES 건수와 내용을 MariaDB와 대조하고 별칭을 옮깁니다. **이때부터 새 글이 검색에 나옵니다.**
6. MongoDB도 같은 방법으로 대조합니다.
7. 같은 도구로 검색 부하 테스트를 다시 합니다.

문제가 생기면 별칭을 이전 색인으로 되돌리고 발행기를 끕니다. FastAPI는 되돌리지 않아도 됩니다.

**완료 기준**
- 글을 쓰고 5초 안에 두 글자 이상 검색에 나옵니다. 수정·숨김·삭제도 반영됩니다.
- 같은 글을 동시에 60번 수정해도 ES와 MongoDB에 마지막 내용이 남습니다.
- 같은 메시지를 두 번 보내거나 처음부터 다시 읽어도 결과가 같습니다.
- 발행기·Logstash·컨슈머를 각각 강제로 끄고 다시 켜도 빠진 글이 없습니다.
- Kafka를 끈 동안에도 글쓰기와 채팅이 되고, 켜면 모두 반영됩니다.

## 13. 정할 것

| 항목 | 초안의 제안 |
|---|---|
| MongoDB에 넣은 데이터를 **어디에 쓸지** | 미정. 화면은 계속 MariaDB에서 읽음. 용도에 따라 인덱스가 달라짐 |
| 글을 지웠을 때 `post_history`의 이전 본문 | 함께 비움 |
| 채팅 보존: Kafka 3일, Outbox 1일 | 제안 |
| 행동 데이터 원본 보존 30일 | 제안. 데이터량 계산은 행동 이벤트 명세 6장 |
| 백엔드 두 대 사이의 실시간 채팅 전달을 Kafka로 할지 | 이번 범위에서 제외. 두 대를 동시에 쓰게 되면 검토 |
