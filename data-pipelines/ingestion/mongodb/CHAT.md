# Kafka 채팅 이벤트 MongoDB 적재

`tmi-mongo-chat` 그룹이 `tmi.chat.changed.v1`을 읽어 `tmi.chat_messages`에 메시지의 최신 상태를 저장합니다. Kafka 키는 `payload.room_id`의 10진 문자열입니다. FastAPI의 REST와 WebSocket 채팅 변경은 기존 MariaDB 트랜잭션에서 Outbox에 기록됩니다. Outbox에서 Kafka까지는 [발행기와 Debezium의 분담](../kafka/README.md)을 따릅니다. 발행기 연결 전에 작성한 로컬 검증은 합성 Kafka 레코드를 사용합니다. 채팅방·멤버·읽음·권한은 FastAPI와 MariaDB가 관리합니다. [이벤트 로그](../../../docs/design/event-log.md) · [Kafka 이벤트 명세](../../../docs/design/kafka-event-spec.md) · [채팅 이벤트 기록](../../../services/sns/backend/tmi_sns/modules/chat/events.py)

```mermaid
flowchart LR
    A["FastAPI 채팅"] --> B["MariaDB 메시지와 Outbox"]
    B -->|"Python 또는 Debezium"| C["Kafka 채팅 토픽"]
    C --> D["채팅 컨슈머"] --> E["MongoDB 최신 사본"]
```

## 로컬 실행

격리 Kafka에 `tmi.chat.changed.v1`과 `tmi.dlq.quarantined.v1`을 준비합니다. 격리 MongoDB에 `tmi.chat_messages`와 `(room_id: 1, seq: 1)` 유일 인덱스를 준비합니다. 컨슈머에 필요한 권한은 채팅 토픽과 그룹 읽기, 격리 토픽 쓰기, 채팅 컬렉션 조회·삽입·갱신입니다. [Kafka 토픽과 권한](../../../infra/kafka/README.md)

저장소 루트에서 Python 가상환경을 활성화하고, 예시 주소를 격리 환경의 주소로 바꿔 실행합니다.

```sh
python -m pip install -r data-pipelines/ingestion/mongodb/requirements.txt
export KAFKA_BOOTSTRAP_SERVERS=127.0.0.1:19092
export KAFKA_SECURITY_PROTOCOL=PLAINTEXT
export MONGODB_URI=mongodb://127.0.0.1:27017
PYTHONPATH=data-pipelines/ingestion python -m mongodb.chat
```

## 적재와 재처리

- `message.created`, `message.updated`, `message.deleted`, `message.captured`의 v1 계약과 Kafka 키, `aggregate_id`와 `message_id`의 일치를 검사합니다. 알려진 유형의 미지원 버전이나 계약 위반은 격리합니다. 명세에 따라 새 유형과 추가 필드는 건너뜁니다. [이벤트별 JSON Schema](../../../contracts/events)
- `_id`는 `message_id`입니다. 모든 숫자 ID와 방 순번 `seq`, 이벤트 순번 `event_seq`는 BSON Decimal128로 저장합니다. `created_at`과 `occurred_at`은 밀리초 단위의 BSON Date입니다. `event_id`, `event_type`, `occurred_at`은 현재 상태의 재전송을 식별하는 데 사용합니다. 이 필드가 없는 기존 사본은 저장된 메시지 상태로 비교합니다.
- `_id`로 문서를 한 건 찾아 `event_seq`가 더 클 때만 원자적으로 갱신합니다. 이전 문서와 순번이 같고 내용도 같으면 재전송으로 처리합니다. 순번이 같고 내용이 다르면 `event_seq_conflict`로 격리합니다. `(room_id, seq)`를 다른 메시지가 점유했다면 `room_seq_conflict`로 격리합니다. 같은 메시지의 동시 최초 삽입은 같은 원자 연산을 재시도합니다.
- 전송 취소는 계약의 방 순번·답장 ID와 함께 `message_type=deleted`, `body=null`, `ref_id=null`을 저장합니다. 이후 도착한 더 작은 순번은 이 상태를 바꿀 수 없습니다. MongoDB에 전달하는 메시지 문서는 집계 표현식에서 리터럴로 취급합니다. [MongoDB 갱신 메서드](https://www.mongodb.com/docs/v8.0/reference/method/db.collection.findOneAndUpdate/) · [리터럴 표현식](https://www.mongodb.com/docs/v8.0/reference/operator/aggregation/literal/)
- 공통 수신 루프는 적재·정상 재전송·오래된 이벤트 처리 또는 격리 발행을 확인한 다음, 파티션별 연속 처리 구간의 다음 위치를 동기 커밋합니다. 격리 메시지와 관련 로그에는 원인 분류와 출처 토픽·파티션·오프셋만 기록합니다. 접속 오류는 정해진 안내 문구로 기록합니다.

## 검증 반복

단위 테스트는 행동·댓글·채팅 계약과 공통 수신 루프를 함께 검사합니다. 통합 시험은 로컬 Docker의 `apache/kafka:3.9.1`, `mongo:8.0` 이미지를 사용해 루프백에 임의 포트로 새 컨테이너를 실행하고 종료 시 정리합니다. 채팅 회귀 시험은 합성 입력으로 실제 그룹 오프셋, BSON 타입, 격리 메시지와 동시 갱신을 확인합니다.

```sh
PYTHONPATH=data-pipelines/ingestion python -m unittest discover -s data-pipelines/ingestion/mongodb/tests -v
PYTHONPATH=data-pipelines/ingestion python -u data-pipelines/ingestion/mongodb/tests/isolated_chat.py
```

`IsolatedChatTest.test_three_consumers_share_kafka_and_mongodb`는 `mongodb.activity`, `mongodb.comments`, `mongodb.chat`을 같은 브로커와 DB에 각각 실행합니다. 토픽마다 합성 이벤트 두 건과 격리 대상 한 건을 보내고, 그룹별 실제 커밋 위치와 컬렉션별 문서 및 공용 격리 토픽의 메타데이터를 확인합니다.
