# Outbox 발행기

MariaDB의 `event_outbox`에 쌓인 업무 이벤트를 Kafka로 보냅니다. 동작 기준은 [Kafka 이벤트 명세 §7](../../../docs/design/kafka-event-spec.md#7-fastapi와-outbox-발행기)입니다. 조회·검색 같은 행동 이벤트는 FastAPI가 바로 보내므로 이 프로그램을 거치지 않습니다.

## 보내는 곳

| 이벤트 | 토픽 | 메시지 키 |
| --- | --- | --- |
| `post.*` | `tmi.posts.changed.v1` | `post_id` |
| `comment.*` | `tmi.comments.changed.v1` | `post_id` |
| `message.*` | `tmi.chat.changed.v1` | `room_id` |
| `like.*`, `bookmark.*` | `tmi.activity.recorded.v1` | `user_id` |
| `follow.*` | `tmi.activity.recorded.v1` | `follower_id` |
| `account.*`, `block.*`, `report.*`, `moderation.*` | `tmi.ops.recorded.v1` | `aggregate_id` |

## 동작

- 아직 보내지 않은 행을 번호순으로 최대 200건 읽어 보내고, Kafka가 받았다고 확인한 행만 `published_at`을 채웁니다. 없으면 0.5초 쉽니다.
- **유실은 없고 중복은 있을 수 있습니다.** 보낸 뒤 기록하기 전에 꺼지면 같은 `event_id`로 다시 보냅니다. 받는 쪽이 거릅니다.
- Kafka가 멈추면 돌아올 때까지 기다립니다. 그동안 글쓰기와 채팅은 계속되고 이벤트는 표에 쌓입니다.
- 여러 대에서 켜도 하나만 보냅니다. 나머지는 기다리다가 앞의 것이 꺼지면 이어받습니다.
- 내용이 없는 버전 1 글·댓글 이벤트는 보내지 않습니다. `published_at`을 채우고 `last_error`에 `skipped: schema_version 1`을 남깁니다.
- 권한이나 토픽이 없어 거절되면 이유를 `last_error`에 남기고 5초마다 다시 보냅니다.
- 보낸 행은 7일, 채팅은 1일 뒤에 지웁니다. 보내지 않은 행은 지우지 않습니다.

## 실행

```bash
python data-pipelines/ingestion/kafka/publisher.py
```

백엔드의 가상환경을 그대로 씁니다. 환경 변수는 `DATABASE_URL`과 [백엔드와 같은 `KAFKA_*`](../../../backend/.env.example)입니다. 서버에서는 [systemd 유닛](../../../infra/systemd/tmi-outbox-publisher.service)의 사용자와 경로를 맞춰 등록합니다.

| 계정 | 권한 |
| --- | --- |
| MariaDB | `tmi.event_outbox`의 SELECT, UPDATE, DELETE. 앱 계정과 따로 만듭니다 |
| Kafka | `tmi_publisher`. 토픽 다섯 개에 쓰기([권한 표](../../../infra/kafka/README.md#접근-권한)) |

환경 변수 파일(`/etc/tmi/outbox-publisher.env`)은 실행하는 사용자만 읽게 하고 저장소에 올리지 않습니다.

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

# 파이프라인 감시

`monitor.py`는 발행기와 컨슈머가 멈추거나 밀렸는지를 Prometheus 지표로 보여 줍니다. 발행기나 컨슈머가 죽어도 알 수 있게 따로 켭니다. MariaDB와 Kafka를 조회만 하고 이벤트 내용은 읽지 않습니다.

```bash
python data-pipelines/ingestion/kafka/monitor.py --group tmi-mongo-chat --group tmi-mongo-comments
curl http://127.0.0.1:9464/metrics
```

`--group`에는 **운영에서 켠 컨슈머만** 적습니다. 꺼진 그룹을 적으면 계속 경보가 울립니다. 환경 변수는 발행기와 같고, 서버에서는 [systemd 유닛](../../../infra/systemd/tmi-pipeline-monitor.service)으로 켭니다.

| 지표 | 뜻 |
| --- | --- |
| `tmi_outbox_pending` | Kafka로 보내지 못한 이벤트 수 |
| `tmi_outbox_oldest_seconds` | 그중 가장 오래 기다린 시간(초) |
| `tmi_outbox_rejected` | Kafka가 거절해 이유가 남은 이벤트 수 |
| `tmi_outbox_publisher_up` | 발행기가 켜져 있으면 1 |
| `kafka_consumergroup_members` | 그룹에서 동작 중인 컨슈머 수. 0이면 꺼진 것 |
| `kafka_consumergroup_lag` | 컨슈머가 아직 읽지 않은 메시지 수 |
| `tmi_quarantine_events_total` | 처리하지 못해 격리된 이벤트 수 |
| `tmi_pipeline_source_up` | MariaDB·Kafka를 조회했으면 1. 0이면 위 값이 나오지 않음 |

Kafka 지표 이름은 kafka_exporter와 같습니다. 이미 kafka_exporter를 쓰고 있으면 값이 두 번 더해지지 않게 한쪽만 수집합니다.

경보 규칙은 [`tmi-pipeline.rules.yml`](../../../infra/monitoring/tmi-pipeline.rules.yml), 화면은 [`tmi-pipeline.json`](../../../infra/monitoring/tmi-pipeline.json)에 있습니다. 경보를 받을 채널은 아직 정하지 않았습니다.

| 계정 | 권한 |
| --- | --- |
| MariaDB | `tmi.event_outbox`의 SELECT |
| Kafka | `tmi_monitor`. 토픽과 그룹의 위치 조회(Describe)만 |
