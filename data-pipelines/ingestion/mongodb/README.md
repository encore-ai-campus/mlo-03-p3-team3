# Kafka 이벤트 MongoDB 적재

> **결정(2026-12-30)**: MongoDB 적재는 이 Python 컨슈머를 유지하고 Kafka Sink 커넥터로 바꾸지 않습니다([ADR 0001](../../../docs/adr/0001-keep-python-mongodb-consumers.md)).

| 입력 토픽 | 컬렉션 | 재전송 처리 |
| --- | --- | --- |
| [댓글](#댓글-최신-상태) · `tmi.comments.changed.v1` | `tmi.comments` | 댓글 번호별로 더 큰 `event_seq`만 반영합니다. |
| [채팅](CHAT.md) · `tmi.chat.changed.v1` | `tmi.chat_messages` | 메시지 번호별로 최신 상태를 유지합니다. 같은 순번은 내용도 비교합니다. |
| [행동](#행동-이벤트) · `tmi.activity.recorded.v1` | `tmi.user_activities` | 이벤트 UUID와 내용을 대조해 중복과 충돌을 구분합니다. |

## 댓글 최신 상태

`tmi-mongo-comments` 그룹이 키가 `payload.post_id`의 10진 문자열인 `tmi.comments.changed.v1`을 읽고 `tmi.comments`를 갱신합니다. 댓글 v2 계약은 `created`, `updated`, `hidden`, `restored`, `deleted`, `captured` 6종입니다. [댓글 이벤트 기록](../../../docs/design/event-log.md#52-댓글과-대댓글) · [Kafka 이벤트 명세](../../../docs/design/kafka-event-spec.md)

```mermaid
flowchart LR
    A["FastAPI 댓글·관리자 작업"] --> B["MariaDB Outbox"]
    B -->|발행기| C["Kafka 댓글 토픽"]
    C --> D["댓글 컨슈머"]
    D --> E["MongoDB tmi.comments"]
    D --> F["Kafka 격리 토픽"]
```

행동 실행 안내의 의존성 및 접속 환경변수를 동일하게 사용합니다. 저장소 루트에서 `PYTHONPATH=data-pipelines/ingestion python -m mongodb.comments`로 실행합니다. Kafka 접속 계정에는 댓글 토픽 및 `tmi-mongo-comments` 그룹 읽기와 격리 토픽 쓰기가 필요합니다. MongoDB 계정에는 `tmi.comments` 조회·삽입·갱신 권한이 필요합니다. 댓글 토픽 6개 파티션과 컬렉션을 준비하고 `(post_id: 1, parent_id: 1, created_at: 1, _id: 1)` 조회 인덱스를 적용합니다.

- `comment_id`와 `aggregate_id`가 일치해야 합니다. `_id`, `post_id`, `author_id`, 선택적 `parent_id`, `event_seq`는 부호 없는 64비트 JSON 정수에서 BSON Decimal128로 변환합니다. `created_at`, `updated_at`, `occurred_at`은 UTC 밀리초의 BSON Date입니다.
- `parent_id: null`은 원댓글입니다. 대댓글의 `parent_id`에는 FastAPI가 결정한 같은 게시글의 원댓글 번호를 보존하며 자기 참조는 격리합니다. 대댓글은 원댓글이 적재되기 전에도 저장할 수 있습니다.
- `_id`로 원자적 삽입 또는 비교 갱신을 수행합니다. 더 큰 `event_seq`일 때만 입력 스냅샷을 리터럴로 저장합니다. 첫 삽입에서 `_id` 충돌을 받으면 기존 문서에 같은 비교를 다시 수행합니다. 숨김·삭제 이벤트는 `content: null`과 관계 및 순번을 남깁니다. 더 작은 순번의 복원·수정을 받으면 현재 스냅샷을 유지합니다.
- 같은 최신 순번은 이전 스냅샷과 최신 이벤트 메타데이터(`event_id`, `event_type`, `occurred_at`)까지 비교합니다. 정규화된 값이 같으면 정상 재전송으로 처리하고 다르면 `event_seq_conflict`로 격리합니다. 최신 스냅샷과 그 메타데이터만 보관합니다.
- 알 수 없는 유형과 추가 필드는 Kafka 명세에 따라 무시합니다. 알려진 유형의 미지원 버전, 키·헤더 불일치, 계약 위반은 공통 루프에서 격리합니다. 격리 토픽에는 출처 토픽·파티션·오프셋과 오류 코드만 보냅니다. MongoDB 일시 오류 시 실패 위치에 머물고, 확인된 연속 처리 구간의 다음 위치만 동기 커밋합니다.

원격 `develop`의 `6cf2f64a4b01a4e9935bf6ae12abf73b64f1d2af`에서 댓글 계약 6종과 예시, 이벤트 문서, 댓글·관리자 Outbox 기록 코드 및 토픽 규칙을 행동 작업 기준 `d86dd3322f39948b406d008795c4cdc8d1550358`과 대조했습니다. 해당 범위의 계약은 동일합니다. 원격 댓글 경로는 Outbox 기록까지 구현되어 있어 통합 시험은 합성 발행으로 시작합니다.

로컬 Docker에 `apache/kafka:3.9.1`, `mongo:8.0` 이미지가 준비된 상태에서 아래 명령으로 재현합니다. 매 실행에 별도 네트워크와 두 컨테이너를 만들고 종료 시 정리합니다. 출력에서 MongoDB 문서 상태·순번과 Kafka 그룹의 다음 오프셋을 확인할 수 있습니다.

```sh
PYTHONPATH=data-pipelines/ingestion python -m unittest discover -s data-pipelines/ingestion/mongodb/tests -v
PYTHONPATH=data-pipelines/ingestion python data-pipelines/ingestion/mongodb/tests/isolated_comments.py
```

### 격리 시험 관측값

Kafka 3.9.1 단일 KRaft 브로커와 MongoDB 8.0.34 단일 인스턴스에서 합성 이벤트를 사용했습니다. 커밋은 소비 그룹이 다음에 읽을 위치입니다.

| 시험 | Kafka 위치 | MongoDB 관측 |
| --- | --- | --- |
| 저장 확인 후 커밋 전 `SIGKILL`과 재시작 | 파티션 0 미커밋(`-1001`) 유지 → 재처리 `1` → 동일 이벤트 재전송 `2` | 생성 순번 `37` 문서 1건 |
| 수정·숨김·이전 복원·복원·삭제·이전 수정 | 파티션 0 커밋 `3`~`8` | 순번 `38`의 `$status`와 복원 `40`의 `$$ROOT`를 문자열 그대로 저장. 숨김 `39` 및 삭제 `42`에서 본문 `null`. 더 늦은 시각의 수정 `41` 이후에도 삭제 `42` 유지 |
| 같은 순번 충돌 및 대댓글 적재 | 파티션 0 레코드 `8`을 메타데이터만 격리. `captured`·숨김·삭제 뒤 커밋 `10`·`11`·`12` | 댓글과 대댓글 2건. 대댓글 최종 순번 `18446744073709551615`, 원댓글 ID `18446744073709551614`, 본문 `null`, 수정 시각 `2026-12-23T02:05:07.123Z` |
| MongoDB 일시 중단 | 파티션 1에서 실패 위치 `1`과 후속 위치 `2` 대기. 두 차례 이상 재시도 중 커밋 `1`, 복구 후 `3` | 복구 뒤 순번 `52`·`53`의 문서 확인 |
| MongoDB 동시 갱신 | 저장 계층에 합성 이벤트 직접 전달 | 신규 `_id` 동시 쓰기 16건 중 최종 순번 `75` 문서 1건. 같은 순번 동시 쓰기는 반영 1건·충돌 1건. 조건부 삽입 경쟁 재현에서 MongoDB `E11000`을 받은 뒤 `90` → `91` 갱신 |

단위 시험 19건과 댓글·행동 격리 시험 각 1건을 통과했습니다. 실제 Outbox 발행 연동, 기존 MariaDB 데이터 이관, 운영 인증·권한, MongoDB 8.0.40 및 복제본 장애 전환은 이번 시험 범위 밖입니다.

## 행동 이벤트

`tmi-mongo-activity` 그룹이 `tmi.activity.recorded.v1`을 읽어 `tmi.user_activities`에 적재합니다. 행동 직접 발행 코드는 FastAPI에 있고, 좋아요·북마크·팔로우는 업무 트랜잭션의 Outbox에 기록됩니다. Outbox에 기록한 이벤트는 [발행 경로](../kafka/README.md)에 따라 Kafka로 전달합니다. 초기 적재 검증에서는 별도 발행기 없이 계약 예시와 합성 Kafka 입력을 사용했습니다. [이벤트 기록](../../../docs/design/event-log.md) · [Kafka 이벤트 명세](../../../docs/design/kafka-event-spec.md) · [행동 이벤트 명세](../../../docs/design/behavior-events.md)

### 실행

저장소 루트에서 Python 가상환경을 활성화한 뒤 실행합니다. 아래 주소는 격리 로컬 실행 예시입니다.

```sh
python -m pip install -r data-pipelines/ingestion/mongodb/requirements.txt
export KAFKA_BOOTSTRAP_SERVERS=127.0.0.1:19092
export KAFKA_SECURITY_PROTOCOL=PLAINTEXT
export MONGODB_URI=mongodb://127.0.0.1:27017
PYTHONPATH=data-pipelines/ingestion python -m mongodb.activity
```

Kafka 인증 환경에서는 기존과 같이 `KAFKA_SECURITY_PROTOCOL`, `KAFKA_SASL_MECHANISM`, `KAFKA_USERNAME`, `KAFKA_PASSWORD`, 필요시 `KAFKA_CA_FILE`을 환경변수로 제공합니다. MongoDB 인증과 TLS 설정은 `MONGODB_URI`로 전달합니다. 작업 계정에는 행동 토픽과 소비 그룹 읽기, 격리 토픽 쓰기, `tmi.user_activities` 조회·삽입 권한이 필요합니다. 토픽과 컬렉션은 사전에 준비합니다. MongoDB에는 기본 유일 `_id` 인덱스와 `expires_at`의 TTL(Time to Live) 인덱스(`expireAfterSeconds: 0`), `(user_id: 1, occurred_at: -1, _id: -1)` 및 `(event_type: 1, occurred_at: -1, _id: -1)` 조회 인덱스를 사용합니다. [Kafka 토픽 및 권한 설정](../../../infra/kafka/README.md)

### 이벤트 및 장애 처리

- [이벤트별 JSON Schema](../../../contracts/events)의 계약이 있는 행동 20종을 검사합니다. 검색 완료·범위 및 정렬 변경·결과 반환·결과 클릭은 `payload.search_id`로 연결하고 각 `event_id`별로 저장합니다. `search.served`의 키와 회원 번호는 항상 `null`입니다. 모르는 유형과 추가 필드는 명세대로 무시합니다. 알려진 유형의 미지원 버전, 계약 위반, Kafka 키나 제공된 이벤트 헤더의 불일치는 격리합니다.
- `search.served`를 제외하면 비회원의 키는 Kafka null이고, 회원의 키는 `user_id`의 10진 문자열입니다. 팔로우는 행위자인 `follower_id`를 키와 최상위 `user_id`에 사용합니다. 숫자 ID와 `event_seq`는 JSON 정수에서 바로 BSON Decimal128로 변환하며, 시각은 UTC 밀리초 단위의 BSON Date입니다.
- `expires_at = (received_at 또는 occurred_at) + 30일`이며, 만료 시각에 도달한 레코드는 삽입을 건너뜁니다. UUID가 같고 행위자·이벤트 유형·대상 식별자가 같으면 최초 문서를 유지합니다. 그 식별자가 다르거나 `search.served`의 반환 조건·순서가 바뀌면 `event_id_conflict`로 격리합니다. 최초 문서가 TTL 또는 별도 정리로 삭제된 뒤에는 기존 UUID를 조회할 수 없습니다.
- 자동 오프셋 저장·커밋을 끄고 최대 200건씩 읽습니다. 확인된 쓰기, 정상 중복, 만료, 미지원 유형의 무시 또는 격리 완료 후 파티션의 연속 처리 구간만 동기 커밋합니다. MongoDB에 일시 장애가 나면 그 파티션을 실패 위치에서 다시 읽습니다. 읽기·커밋 또는 격리 발행 확인에 실패해 프로세스가 종료되면 커밋된 위치에서 재시작합니다.
- 잘못된 레코드는 처리 루프에서 세 번 시도한 뒤 Dead Letter Queue(DLQ)에 발행합니다. DLQ에는 토픽·파티션·오프셋·고정 오류 코드만 담습니다. DLQ 발행이 확인된 뒤 커밋 전에 중단되면 격리 메타데이터가 재발행될 수 있으며 출처의 세 필드로 같은 레코드를 식별할 수 있습니다.

### 검증

단위 테스트는 저장소의 계약 예시 및 Kafka·MongoDB 테스트 대역을 사용합니다.

```sh
PYTHONPATH=data-pipelines/ingestion python -m unittest discover -s data-pipelines/ingestion/mongodb/tests -v
```

통합 시험은 로컬 Docker의 `apache/kafka:3.9.1` 및 `mongo:8.0` 이미지를 사용합니다. 스크립트가 임의 포트에서 새 컨테이너와 토픽을 만들고 종료 시 정리합니다. 동일 UUID 재전송, 쓰기 확인 직후 격리 컨슈머의 강제 종료와 재시작, 만료, MongoDB 중단 중 오프셋 보존, DLQ 발행 실패와 복구, TTL 삭제를 합성 데이터로 관측합니다.

```sh
PYTHONPATH=data-pipelines/ingestion python data-pipelines/ingestion/mongodb/tests/isolated_activity.py
```

## 서버에서 켜기

FastAPI 서버 두 대에서 백엔드와 별도 프로세스로 돌립니다. 접속을 받지 않으므로 포트는 열지 않습니다. 두 대에 모두 켜면 같은 그룹의 컨슈머가 파티션을 나눠 읽고, 한쪽이 꺼지면 다른 쪽이 이어받습니다.

서버에 한 번만 준비해 두면, 그 뒤의 코드 교체는 Jenkins가 [install_data_pipelines.sh](../../../infra/jenkins/install_data_pipelines.sh)로 합니다. 코드는 `/opt/tmi/releases/current`에 있고 발행기도 같은 폴더와 가상환경을 씁니다.

1. **실행 계정과 가상환경을 만듭니다.** `pymongo`와 `jsonschema`는 백엔드 의존성에 없으므로 백엔드와 따로 만듭니다.

   ```bash
   sudo useradd --system --no-create-home tmi-ingest
   sudo mkdir -p /opt/tmi/releases
   sudo python3 -m venv /opt/tmi/.venv
   sudo /opt/tmi/.venv/bin/pip install -r services/sns/backend/requirements.txt \
     -r data-pipelines/ingestion/mongodb/requirements.txt
   ```

2. **환경 변수 파일을 만듭니다.** 비밀번호가 들어 있으므로 폴더와 파일은 `root:tmi-ingest` 소유, 폴더 `750`, 파일 `640`으로 두고 저장소에 올리지 않습니다.

   | 파일 | Kafka 계정 |
   | --- | --- |
   | `/etc/tmi/mongo-comments.env` | `tmi_mongo_comments` |
   | `/etc/tmi/mongo-chat.env` | `tmi_mongo_chat` |
   | `/etc/tmi/mongo-activity.env` | `tmi_mongo_activity` |

   세 파일에 모두 `KAFKA_BOOTSTRAP_SERVERS`, `KAFKA_SECURITY_PROTOCOL`, `KAFKA_SASL_MECHANISM`, `KAFKA_USERNAME`, `KAFKA_PASSWORD`, `KAFKA_CA_FILE`, `MONGODB_URI`를 넣습니다. 인증서(`KAFKA_CA_FILE`)도 `tmi-ingest`가 읽을 수 있어야 합니다.

3. **[유닛 파일](../../../infra/systemd/tmi-mongo@.service)을 등록하고 코드를 설치한 뒤 켭니다.** 파일 하나로 세 개를 켭니다.

   ```bash
   sudo cp "infra/systemd/tmi-mongo@.service" /etc/systemd/system/
   sudo systemctl daemon-reload
   sudo systemctl enable --now tmi-mongo@comments tmi-mongo@chat tmi-mongo@activity
   systemctl status 'tmi-mongo@*'
   journalctl -u tmi-mongo@chat -n 50
   ```

[발행기](../kafka/README.md)보다 먼저 켭니다.
