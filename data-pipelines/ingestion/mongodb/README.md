# Kafka 행동 이벤트 MongoDB 적재

`tmi-mongo-activity` 그룹이 `tmi.activity.recorded.v1`을 읽어 `tmi.user_activities`에 적재합니다. 행동 직접 발행 코드는 FastAPI에 있고, 좋아요·북마크·팔로우는 업무 트랜잭션의 Outbox에 기록됩니다. 기준 브랜치에는 별도 Outbox 발행기가 없어 해당 유형은 계약 예시와 합성 Kafka 입력으로 확인합니다. [이벤트 기록](../../../docs/design/event-log.md) · [Kafka 이벤트 명세](../../../docs/design/kafka-event-spec.md) · [행동 이벤트 명세](../../../docs/design/behavior-events.md)

## 실행

저장소 루트에서 Python 가상환경을 활성화한 뒤 실행합니다. 아래 주소는 격리 로컬 실행 예시입니다.

```sh
python -m pip install -r data-pipelines/ingestion/mongodb/requirements.txt
export KAFKA_BOOTSTRAP_SERVERS=127.0.0.1:19092
export KAFKA_SECURITY_PROTOCOL=PLAINTEXT
export MONGODB_URI=mongodb://127.0.0.1:27017
PYTHONPATH=data-pipelines/ingestion python -m mongodb.activity
```

Kafka 인증 환경에서는 기존과 같이 `KAFKA_SECURITY_PROTOCOL`, `KAFKA_SASL_MECHANISM`, `KAFKA_USERNAME`, `KAFKA_PASSWORD`, 필요시 `KAFKA_CA_FILE`을 환경변수로 제공합니다. MongoDB 인증과 TLS 설정은 `MONGODB_URI`로 전달합니다. 작업 계정에는 행동 토픽과 소비 그룹 읽기, 격리 토픽 쓰기, `tmi.user_activities` 조회·삽입 권한이 필요합니다. 토픽과 컬렉션은 사전에 준비합니다. MongoDB에는 기본 유일 `_id` 인덱스와 `expires_at`의 TTL(Time to Live) 인덱스(`expireAfterSeconds: 0`), `(user_id: 1, occurred_at: -1, _id: -1)` 및 `(event_type: 1, occurred_at: -1, _id: -1)` 조회 인덱스를 사용합니다. [Kafka 토픽 및 권한 설정](../../../infra/kafka/README.md)

## 이벤트 및 장애 처리

- [이벤트별 JSON Schema](../../../contracts/events)의 계약이 있는 행동 15종을 검사합니다. `search.result_clicked`는 Kafka 초안에 있지만 배포 기준의 계약에는 없어 후속 유형으로 취급합니다. 모르는 유형과 추가 필드는 명세대로 무시합니다. 알려진 유형의 미지원 버전, 계약 위반, Kafka 키나 제공된 이벤트 헤더의 불일치는 격리합니다.
- 비회원의 키는 Kafka null이고, 회원의 키는 `user_id`의 10진 문자열입니다. 팔로우는 행위자인 `follower_id`를 키와 최상위 `user_id`에 사용합니다. 숫자 ID와 `event_seq`는 JSON 정수에서 바로 BSON Decimal128로 변환하며, 시각은 UTC 밀리초 단위의 BSON Date입니다.
- `expires_at = (received_at 또는 occurred_at) + 30일`이며, 만료 시각에 도달한 레코드는 삽입을 건너뜁니다. UUID가 같고 행위자·이벤트 유형·대상 식별자가 같으면 최초 문서를 유지합니다. 그 식별자들이 다르면 `event_id_conflict`로 격리합니다. 최초 문서가 TTL 또는 별도 정리로 삭제된 뒤에는 기존 UUID를 조회할 수 없습니다.
- 자동 오프셋 저장·커밋을 끄고 최대 200건씩 읽습니다. 확인된 쓰기, 정상 중복, 만료, 미지원 유형의 무시 또는 격리 완료 후 파티션의 연속 처리 구간만 동기 커밋합니다. MongoDB에 일시 장애가 나면 그 파티션을 실패 위치에서 다시 읽습니다. 읽기·커밋 또는 격리 발행 확인에 실패해 프로세스가 종료되면 커밋된 위치에서 재시작합니다.
- 잘못된 레코드는 처리 루프에서 세 번 시도한 뒤 Dead Letter Queue(DLQ)에 발행합니다. DLQ에는 토픽·파티션·오프셋·고정 오류 코드만 담습니다. DLQ 발행이 확인된 뒤 커밋 전에 중단되면 격리 메타데이터가 재발행될 수 있으며 출처의 세 필드로 같은 레코드를 식별할 수 있습니다.

## 검증

단위 테스트는 저장소의 계약 예시 및 Kafka·MongoDB 테스트 대역을 사용합니다.

```sh
PYTHONPATH=data-pipelines/ingestion python -m unittest discover -s data-pipelines/ingestion/mongodb/tests -v
```

통합 시험은 로컬 Docker의 `apache/kafka:3.9.1` 및 `mongo:8.0` 이미지를 사용합니다. 스크립트가 임의 포트에서 새 컨테이너와 토픽을 만들고 종료 시 정리합니다. 동일 UUID 재전송, 쓰기 확인 직후 격리 컨슈머의 강제 종료와 재시작, 만료, MongoDB 중단 중 오프셋 보존, DLQ 발행 실패와 복구, TTL 삭제를 합성 데이터로 관측합니다.

```sh
PYTHONPATH=data-pipelines/ingestion python data-pipelines/ingestion/mongodb/tests/isolated_activity.py
```
