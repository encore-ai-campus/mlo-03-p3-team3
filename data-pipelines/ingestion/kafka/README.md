# Outbox 발행기

MariaDB의 `event_outbox`에 저장한 업무 이벤트를 Kafka로 전달합니다. 조회·검색처럼 FastAPI가 직접 보내는 행동 이벤트에는 아래 행 번호 기준이 적용되지 않습니다. 발행 경로는 [Kafka 이벤트 명세 §7](../../../docs/design/kafka-event-spec.md#7-fastapi와-outbox-발행기)에서 확인하세요.

| 설정 | Debezium이 보내는 행 | Python이 맡는 일 |
| --- | --- | --- |
| 전환 번호 없음 | 없음 | 대상 행을 읽어 발행하고 Kafka 응답을 확인합니다. |
| `OUTBOX_CDC_MIN_ID` | 지정한 번호부터 행동·댓글·채팅 | 이전 잔량과 나머지 유형을 발행하고 Kafka 도착을 확인해 DB에 기록합니다. |
| `OUTBOX_CDC_ALL_MIN_ID` | 지정한 번호부터 모든 유형 | 전환 전 잔량을 처리하고 다섯 토픽의 도착 확인과 보관 정리를 계속합니다. |

두 경계가 함께 있으면 각 행의 번호와 유형을 함께 확인하세요. [Debezium 설정](../../../infra/debezium/README.md)과 [전환·복구 기록](../../../docs/handoff/debezium-outbox-cutover.md)에서 대상 환경의 적용 범위를 확인할 수 있습니다. `published_at`만으로 MongoDB 적재나 검색 색인 완료를 판단할 수 없습니다.

## 보내는 곳

| 이벤트 | 토픽 | 메시지 키 |
| --- | --- | --- |
| `post.*` | `tmi.posts.changed.v1` | `post_id` |
| `comment.*` | `tmi.comments.changed.v1` | `post_id` |
| `message.*` | `tmi.chat.changed.v1` | `room_id` |
| `like.*`, `bookmark.*`, `repost.*` | `tmi.activity.recorded.v1` | `user_id` |
| `follow.*` | `tmi.activity.recorded.v1` | `follower_id` |
| `account.*`, `block.*`, `report.*`, `moderation.*` | `tmi.ops.recorded.v1` | `aggregate_id` |

## 동작

- 아직 보내지 않은 행을 번호순으로 최대 200건 읽어 보내고, Kafka가 받았다고 확인한 행만 `published_at`을 채웁니다. 없으면 0.5초 쉽니다.
- **같은 이벤트가 두 번 도착할 수 있습니다.** 보낸 뒤 기록하기 전에 꺼지면 같은 `event_id`로 다시 보냅니다. 받는 쪽이 거릅니다.
- Kafka가 멈추면 돌아올 때까지 기다립니다. 그동안 글쓰기와 채팅은 계속되고 이벤트는 표에 쌓입니다.
- 여러 대에서 켜도 하나만 보냅니다. 나머지는 기다리다가 앞의 것이 꺼지면 이어받습니다.
- 내용이 없는 버전 1 글·댓글 이벤트는 보내지 않습니다. `published_at`을 채우고 `last_error`에 `skipped: schema_version 1`을 남깁니다.
- 예전에 `event_outbox`에 쌓인 검색 기록(`search.completed`)도 보내지 않습니다. 지금은 FastAPI가 바로 보냅니다(#147).
- `activity_event`로 저장한 행동(`ACTIVITY_OUTBOX_ENABLED=1`)은 버전 1 글 종류(`post.viewed` 등)여도 건너뛰지 않고 원래 메시지를 보냅니다.
- 권한이나 토픽이 없어 거절되면 이유를 `last_error`에 남기고 5초마다 다시 보냅니다.
- 보낸 행은 7일, 채팅은 1일 뒤에 지웁니다. 보내지 않은 행은 지우지 않습니다.

## 실행

저장소 루트에서 실행합니다. 발행기는 SNS 백엔드의 DB·Outbox 매핑을 사용합니다.

```bash
python -m pip install -r services/sns/backend/requirements.txt
python data-pipelines/ingestion/kafka/publisher.py
```

환경 변수는 `DATABASE_URL`과 [백엔드와 같은 `KAFKA_*`](../../../services/sns/backend/.env.example)입니다. 서버에서는 [systemd 유닛](../../../infra/systemd/tmi-outbox-publisher.service)을 등록해 켭니다. 실행 계정, 가상환경, 코드 폴더는 [컨슈머와 함께 씁니다](../mongodb/README.md#서버에서-켜기).

| 계정 | 권한 |
| --- | --- |
| MariaDB | `tmi.event_outbox`의 SELECT, UPDATE, DELETE. 앱 계정과 따로 만듭니다 |
| Kafka | `tmi_publisher`. 토픽 다섯 개에 쓰기([권한 표](../../../infra/kafka/README.md#접근-권한)) |

환경 변수 파일(`/etc/tmi/outbox-publisher.env`)은 `root:tmi-ingest` 소유, `640`으로 두고 저장소에 올리지 않습니다.

**처음 켜기 전에 확인합니다.** 켜는 순간 그동안 쌓인 이벤트를 모두 보냅니다. 토픽과 권한이 준비돼 있어야 하고, 몇 건이 나갈지 먼저 셉니다.

```sql
SELECT event_type, schema_version, COUNT(*) FROM event_outbox
WHERE published_at IS NULL GROUP BY event_type, schema_version;
```

## 상태 확인

```sql
-- 밀린 수와 가장 오래된 이벤트. 평소에는 0이거나 1초 이내
SELECT COUNT(*), MIN(occurred_at) FROM event_outbox WHERE published_at IS NULL;
-- 거절된 이유
SELECT last_error, COUNT(*) FROM event_outbox WHERE published_at IS NULL AND last_error IS NOT NULL GROUP BY last_error;
```
