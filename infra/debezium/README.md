# Debezium으로 Outbox 이벤트 발행

MariaDB 커넥터는 `tmi.event_outbox`의 신규 INSERT만 읽습니다. 변환기 `tmi.OutboxWire`가 각 행을 기존 Python 발행기·FastAPI 직접 발행과 **같은 토픽, 키, 값 바이트**로 바꿉니다. [MongoDB 적재용 Python 컨슈머](../../data-pipelines/ingestion/mongodb/README.md), [Logstash](../logstash/README.md), [Spark](../spark/README.md)는 기존 [Kafka 계약](../../docs/design/kafka-event-spec.md)을 그대로 사용합니다.

발행이 지연되면 [Python 발행기](../../data-pipelines/ingestion/kafka/README.md)의 `OUTBOX_CDC_ALL_MIN_ID`와 커넥터의 `all.minimum.id`를 대조하세요. 해당 경계부터 Debezium이 모든 Outbox 유형을 발행하고 Python 발행기는 도착 확인과 보관 정리를 담당합니다. Kafka에 도착한 이벤트가 MongoDB에 보이지 않으면 적재 컨슈머의 그룹과 격리 토픽을 확인하세요.

> **운영 결정(2026-12-29)**: DB 상태 변경 이벤트(글·댓글·채팅·좋아요·북마크·팔로우·계정·차단·신고·관리 조치)는 Outbox와 Debezium으로 보냅니다. 양이 많은 행동 이벤트(조회·노출·동영상·검색·광고 노출/숨김/클릭)는 **FastAPI 직접 발행을 유지**하며 `ACTIVITY_OUTBOX_ENABLED=0`을 바꾸지 않습니다([부하 추정](#부하-추정)). 밀린 행은 A안, `published_at`·보관 정리는 확인 전용 Python 발행기로 처리합니다. 운영 절차는 [전환 런북](../../docs/handoff/debezium-outbox-cutover.md)을 따릅니다.
>
> **결정(2026-12-30)**: Kafka Connect는 Source(Debezium) 전용으로 두고 MongoDB 적재는 Python 컨슈머를 유지합니다([ADR 0001](../../docs/adr/0001-keep-python-mongodb-consumers.md)).

발행 범위는 두 경계로 정합니다. 둘 다 Outbox `id`이며 경계보다 작은 행은 보내지 않습니다.

| 설정 | 범위 | 기본값 |
| --- | --- | --- |
| `transforms.outbox.minimum.id` (`TMI_CDC_MIN_ID`) | 아래 표의 **지정 유형**(행동, 댓글 v2, 채팅, 좋아요·북마크·팔로우) | 필수 |
| `transforms.outbox.all.minimum.id` (`TMI_CDC_ALL_MIN_ID`) | 이 번호부터 **모든 유형**. Python 발행기가 보내던 글 v2·계정·차단·신고·관리 조치와 그 밖의 유형까지 | 비움 = 지정 유형만(1.0.0과 같음) |

| Kafka 토픽 | 이벤트 | 키 | 범위 |
| --- | --- | --- | --- |
| `tmi.activity.recorded.v1` | 화면 측정, 검색, 광고(`activity_event`로 저장한 원래 메시지) | `user_id`의 10진 문자열. 비회원은 Kafka null | 지정 |
| `tmi.activity.recorded.v1` | 좋아요, 북마크 / 팔로우 | `user_id` / `follower_id` | 지정 |
| `tmi.activity.recorded.v1` | 리포스트 | `user_id` | 전체 |
| `tmi.comments.changed.v1` | `comment.*` v2 | `post_id` | 지정 |
| `tmi.chat.changed.v1` | `message.*` | `room_id` | 지정(v1), 전체 |
| `tmi.posts.changed.v1` | `post.*` v2 (`created`, `updated`, `deleted`, `hidden`, `restored`, `captured`) | `post_id` | 전체 |
| `tmi.ops.recorded.v1` | `account.*`, `block.*`, `report.*`, `moderation.*`, 그 밖에 표에 없는 유형 | `aggregate_id` | 전체 |

보내지 않는 행은 Python 발행기와 같습니다: 버전 1 글·댓글(내용 없음), `activity_event`가 없는 예전 검색 기록, 초기 스냅샷 행, `UPDATE`(확인 기록)와 `DELETE`(보관 정리). 업무 이벤트의 `event_seq`는 Outbox `id`입니다. 행동 이벤트는 기존 UUID와 `received_at`, 화면의 `device`·`session_id`를 보존하며 기존 계약대로 `event_seq`가 없습니다.

**같은 바이트로 만드는 방법.** 세 백엔드는 payload를 `json.dumps(ensure_ascii=False, separators=(",", ":"))`로 저장합니다. 변환기는 JSON을 다시 직렬화하지 않고 토큰을 옮기며 Python 규칙(제어 문자 `\u001f` 소문자, 이모지와 한글은 UTF-8 그대로, 숫자는 저장된 표기 그대로)을 적용합니다. 1.0.0은 Jackson으로 다시 직렬화해 `max_ratio` 0.0005가 `5.0E-4`로 나가는 등 실수 표기가 Python과 달랐습니다(값은 같음). 헤더는 Python의 `event_type`, `schema_version`에 전달 확인용 `outbox_id`, `outbox_event_id`를 더합니다. 받는 쪽은 앞의 두 헤더만 읽습니다.

행동 이벤트 표의 첫 행은 `ACTIVITY_OUTBOX_ENABLED=1`일 때만 Outbox를 거칩니다. 운영은 0이므로 FastAPI가 바로 보내며 Debezium에 해당 행이 없습니다. `ACTIVITY_OUTBOX_ENABLED=1`일 때 수집 API는 커밋된 이벤트를 받아들인 것으로 응답합니다. 기본값 0이면 FastAPI가 Kafka로 바로 보냅니다. 브라우저 재전송에는 같은 UUID를 사용합니다. 검색은 응답 전에 기록을 커밋하고 실패 시 503을 반환합니다. 광고 노출 및 숨김 기록은 해당 업무 변경과 함께 커밋합니다. 게시물 피드는 광고 기록이 실패해도 일반 게시물을 반환합니다. 검색 지연, DB 쓰기량과 활성 슬롯별 설정을 전환 시 확인합니다.

## Connect 배포와 등록

### 운영 호스트의 JAR 설치와 비밀 참조

운영 기준은 Java 17, Apache Kafka Connect 3.9.2, Debezium MariaDB 3.2.7.Final입니다. Maven은 Kafka Connect API 3.9.2와 해당 배포판의 Jackson 2.16.2를 사용해 Java 17 JAR을 만듭니다. 의존성은 Connect가 제공하며 JAR에는 변환기와 서비스 등록 파일이 들어갑니다.

[Apache Kafka 3.9 FileConfigProvider](https://kafka.apache.org/39/configuration/configuration-providers/)

```sh
mvn -B -ntp -f infra/debezium/pom.xml clean package
(cd infra/debezium/target && sha256sum outbox-wire-1.4.0.jar > outbox-wire-1.4.0.jar.sha256)
```

빌드 커밋, JAR과 SHA256 파일을 운영 담당자에게 함께 전달합니다. 운영 호스트의 설치 대기 디렉터리에서 `sha256sum -c outbox-wire-1.4.0.jar.sha256`을 실행합니다. 기존 `plugin.path`에서 **MariaDB 3.2.7.Final JAR과 같은 플러그인 디렉터리**에 이 JAR을 배치합니다. 같은 클래스의 이전 JAR은 `plugin.path` 밖으로 옮기고, 디렉터리와 JAR은 Connect 계정에 읽기 권한만 줍니다. 기존 Connect 설정과 플러그인 디렉터리는 배치 전에 백업합니다.

기존 systemd 유닛의 `LoadCredential`, Connect 워커에 등록된 FileConfigProvider의 별칭과 허용 경로를 확인합니다. 아래는 유닛 이름 `kafka-connect.service`, 별칭 `file`을 가정한 예입니다. 기존 credential 항목과 provider는 보존합니다.

```ini
# systemd drop-in
[Service]
LoadCredential=tmi-outbox.properties:/etc/kafka/credentials/tmi-outbox.properties
```

```properties
# 기존 워커 설정에 같은 별칭이 있으면 그 별칭과 허용 경로 목록을 사용한다.
config.providers=file
config.providers.file.class=org.apache.kafka.common.config.provider.FileConfigProvider
config.providers.file.param.allowed.paths=/run/credentials/kafka-connect.service
```

자격 증명 원본은 `root`만 읽을 수 있는 Java properties 파일로 준비합니다. 키는 `TMI_CDC_DB_HOST`, `TMI_CDC_DB_PORT`, `TMI_CDC_DB_USER`, `TMI_CDC_DB_PASSWORD`, `TMI_CDC_SERVER_ID`, `TMI_CDC_MIN_ID`, `TMI_CDC_KAFKA_BOOTSTRAP`입니다. 전체 발행으로 전환할 때 `TMI_CDC_ALL_MIN_ID`를 추가하고 커넥터 설정에 `"transforms.outbox.all.minimum.id": "${env:TMI_CDC_ALL_MIN_ID}"`를 넣습니다. 이 키가 없으면 1.3.0도 지정 유형만 보냅니다. REST 요청용 JSON에는 비밀 대신 참조를 남깁니다. `FileConfigProvider`는 경로에서 systemd 변수를 확장하지 않으므로 실제 유닛의 `/run/credentials/...` 절대 경로를 지정합니다.

```sh
jq --arg provider file \
  --arg credential /run/credentials/kafka-connect.service/tmi-outbox.properties \
  -f infra/debezium/connector-host.jq infra/debezium/connector.json > tmi-outbox-host.json
```

승인된 변경 창에서 유닛을 갱신했다면 `systemctl daemon-reload` 후 Connect를 재시작합니다. 기존 커넥터 상태, `/connector-plugins`의 MariaDB 버전 및 새 커넥터 검증 결과를 점검합니다. 파일의 값이 바뀌면 systemd가 새 사본을 읽도록 승인된 창에 서비스를 재시작합니다. 설치 실패 시 신규 커넥터를 중지하고 이전 JAR과 워커 설정 및 drop-in을 복구한 뒤 같은 유닛을 재시작합니다. 이미 신규 경계에서 쓰기를 재개했다면 아래 Outbox 롤백 순서도 적용합니다. 기존 커넥터의 오프셋·스키마 이력은 보존합니다.

### 별도 컨테이너 검증과 공통 설정

```sh
docker build -t tmi-outbox-connect:3.2.7.Final infra/debezium
```

빌드는 Kafka Connect 4.0.0 이미지에 체크섬을 검증한 Debezium MariaDB 3.2.7.Final 플러그인과 TMI 메시지 변환기 JAR을 넣습니다. 이미 운영 중인 다른 CDC 작업은 별도 워커 또는 격리된 플러그인 경로와 Connect 내부 토픽을 사용합니다. 다른 커넥터의 클래스패스, 이름, `topic.prefix`, `database.server.id`, 이력 또는 오프셋을 재사용하지 않습니다.

[Debezium 3.2 MariaDB 커넥터](https://debezium.io/documentation/reference/3.2/connectors/mariadb.html)

- 원본 MariaDB에서 `log_bin`, `binlog_format=ROW`, `binlog_row_image=FULL` 및 binlog 보존 기간을 확인합니다. 서버와 JDBC 세션의 시각은 UTC로 맞춥니다. 중단 허용 시간보다 binlog 보존 기간을 길게 설정합니다.
- 전용 DB 계정에 `SELECT` on `tmi.event_outbox`와 원본 binlog 접근에 필요한 `RELOAD`, `SHOW DATABASES`, `REPLICATION SLAVE`, `REPLICATION CLIENT`를 준비합니다. 운영 MariaDB에서 단기 스냅샷 메타데이터 잠금에 필요한 권한을 사전 확인합니다. 커넥터에는 업무 테이블 쓰기 권한을 주지 않습니다.
- 별도 컨테이너 검증에서는 같은 `TMI_CDC_*` 키를 환경에 주입하고 `CONNECT_CONFIG_PROVIDERS=env`, `CONNECT_CONFIG_PROVIDERS_ENV_CLASS=org.apache.kafka.common.config.provider.EnvVarConfigProvider`, `CONNECT_CONFIG_PROVIDERS_ENV_PARAM_ALLOWLIST_PATTERN=TMI_CDC_.*`와 원본 `connector.json`을 사용할 수 있습니다. 관리 REST는 내부 접속으로 제한합니다.
- 운영 워커의 `bootstrap.servers` 및 `TMI_CDC_KAFKA_BOOTSTRAP`은 지정된 `.208:9093` PLAINTEXT 리스너를 사용합니다. `schema.history.internal.producer.*`와 `consumer.*`의 인증·암호화 속성은 설정하지 않습니다. 사전에 지정된 Connect 내부 config·offset·status 토픽과 `__debezium-heartbeat.tmi-outbox-cdc`(1파티션)를 준비하고 `tmi-outbox-cdc.schema-history`는 **1파티션, 삭제 보존 무제한(`retention.ms=-1`, `retention.bytes=-1`)**으로 준비합니다. 배포 담당자가 서비스 토픽(전체 발행 시 `tmi.posts.changed.v1`, `tmi.ops.recorded.v1` 포함)과 heartbeat의 `WRITE`·`DESCRIBE`, 내부 토픽과 이력의 읽기·쓰기 및 해당 Connect 그룹 권한 또는 네트워크 한정을 확인합니다. 기존 Python 발행기 계정에는 세 서비스 토픽(전체 발행 시 다섯 토픽) `READ`·`DESCRIBE`와 확인 그룹 `tmi-outbox-cdc-ack` 접근을 추가합니다.

```sh
curl --fail-with-body -sS -X PUT -H 'Content-Type: application/json' \
  --data-binary @tmi-outbox-host.json \
  "$TMI_CONNECT_URL/connectors/tmi-outbox-cdc/config"
curl --fail-with-body -sS "$TMI_CONNECT_URL/connectors/tmi-outbox-cdc/status"
curl --fail-with-body -sS "$TMI_CONNECT_URL/connectors/tmi-outbox-cdc/offsets"
```

카프카 토픽 자동 생성에 의존하지 않습니다. 토픽 파티션 수는 유지합니다. 동일한 이름으로 재시작하면 기존 Connect 오프셋과 스키마 이력을 재사용합니다. `errors.tolerance=none`으로 계약 변환 오류를 표면화하며 이벤트 본문과 암호는 콘솔이나 로그에 남기지 않습니다. 운영 담당자는 커넥터 태스크 실패, binlog 지연, 확인 그룹 lag와 Outbox 잔량을 관찰합니다.

## 전환 순서

검색 행동과 반환 목록 수집(#408, #459)은 기본 설정인 `ACTIVITY_OUTBOX_ENABLED=0`에서 FastAPI가 직접 발행합니다. 행동을 Outbox로 보내는 환경에서는 1.2.0의 `search.refined`, `search.result_clicked`에 이어 1.3.0에 키가 없는 `search.served`가 추가되므로 SNS 백엔드 적용 전에 Python 발행기와 OutboxWire 1.3.0을 먼저 반영합니다. 이 변경으로 운영 발행 방식이나 전환 경계를 바꾸지 않습니다.

아래는 #373(지정 유형) 최초 전환 기록입니다. 5단계의 `ACTIVITY_OUTBOX_ENABLED=1`은 운영 결정에 따라 적용하지 않습니다.

1. 새 백엔드와 Python 발행기를 배포하고 플래그는 기본값(`ACTIVITY_OUTBOX_ENABLED=0`, `OUTBOX_CDC_MIN_ID=0`)으로 둡니다. 양쪽 발행기 슬롯에 같은 코드와 환경을 적용할 수 있는지 확인합니다. Kafka 토픽과 소비 그룹이 기존 브로커와 동일한 데이터 경로인지 확인합니다.
2. 짧은 전환 창을 잡고 SNS·관리자·기타 배치의 Outbox 쓰기 요청을 차단합니다. 검색 GET과 광고를 끼우는 피드 GET도 포함합니다. 이미 실행 중인 트랜잭션 및 배경 작업의 종료를 확인합니다. 기존 발행기의 잔량을 비우고, 구형 검색·댓글의 스킵 건수는 발행 성공과 구분합니다. 이 구간에서 요청이 재시도 가능한 점검 응답을 받도록 운영 라우팅을 구성합니다.
3. 쓰기가 멈춘 상태에서 `information_schema.TABLES`의 `tmi.event_outbox` 다음 `AUTO_INCREMENT`를 기록합니다. 이 값을 Connect의 `TMI_CDC_MIN_ID`와 모든 발행기 슬롯의 `OUTBOX_CDC_MIN_ID`에 같은 값으로 적용합니다. 경계보다 작은 ID는 Python의 소유이고, 경계부터 지정된 이벤트 타입은 Debezium의 소유입니다. 기타 이벤트는 ID와 관계없이 Python이 발행합니다.
4. 커넥터를 등록합니다. `snapshot.mode=no_data`로 테이블 데이터는 복사하지 않고 스키마와 binlog 시작 위치를 기록합니다. 태스크 `RUNNING`, MariaDB 스냅샷 완료 및 스트리밍 시작, Connect `/offsets`에 영속화된 시작 위치를 확인합니다. Heartbeat에는 업무 데이터가 없습니다. 시작 위치가 아직 비어 있다면 워커의 `offset.flush.interval.ms`만큼 기다리며 쓰기 차단을 유지합니다. 오프셋이 기록되지 않으면 전환을 진행하지 않습니다. 서버에 쓰기를 다시 열기 전에 발행기 확인 그룹도 정상 소비 중이어야 합니다.
5. SNS 서버의 `ACTIVITY_OUTBOX_ENABLED=1`을 적용하고 두 슬롯의 적용 상태를 확인한 뒤 요청을 다시 엽니다. 토픽별 집계와 오프셋, 확인 그룹 위치, `published_at IS NULL` 잔량 및 MongoDB 컨슈머 지연으로 검증합니다. 본문이나 사용자 데이터 조회 없이 확인합니다. Kafka에 도착한 메시지는 Python 확인 루프가 `outbox_id`와 `outbox_event_id` 헤더를 대조해 `published_at`을 기록한 뒤 Kafka 그룹 오프셋을 커밋합니다. 이 방식으로 기존 7일과 채팅 1일 보관 정책을 적용합니다.

## 전체 발행 전환 (`all.minimum.id`)

2026-12-29 02:19Z 이후 운영 커넥터(경계 64144)는 지정 유형만 보내고 Python 발행기는 멈춰 있습니다. 그래서 `id >= 64144`인 글 v2·계정·차단·신고·관리 조치 행은 아무도 보내지 않은 상태입니다. 순서는 [전환 런북](../../docs/handoff/debezium-outbox-cutover.md)에 있습니다. 요약하면 1.1.0 JAR을 설정 변경 없이 먼저 설치하고, 쓰기를 막은 창에서 경계 B를 정해 커넥터에 `all.minimum.id=B`를 넣고, `OUTBOX_CDC_MIN_ID=64144`, `OUTBOX_CDC_ALL_MIN_ID=B`인 Python 발행기로 밀린 행을 보낸 뒤 그대로 확인 전용으로 둡니다.

```sql
-- 경계 사이에서 아직 아무도 보내지 않은 행(런북 5·7단계에서 확인)
SELECT event_type, schema_version, COUNT(*), MIN(id), MAX(id) FROM event_outbox
WHERE id >= 64144 AND published_at IS NULL
GROUP BY event_type, schema_version;
```

되돌릴 때는 커넥터 설정에서 `all.minimum.id`를 빼고 다시 등록한 뒤, 커넥터가 멈춘 위치 이후의 글·운영 행을 `OUTBOX_CDC_ALL_MIN_ID=0`인 Python 발행기로 보냅니다. 1.0.0 JAR로 돌아가도 지정 유형 출력은 같습니다.

### 이미 건너뛴 행(`64144 <= id < B`) 처리안

| 안 | 방법 | 중복 위험 | 순서 위험 |
| --- | --- | --- | --- |
| **A. Python 발행기 1회 실행(채택)** | 런북 7단계. `published_at IS NULL`이고 지정 유형이 아닌 행만 번호순으로 보냄. 같은 코드라 바이트가 같음 | 보낸 뒤 `published_at` 기록 전에 꺼지면 같은 `event_id`·`event_seq`로 재전송. 기존과 같은 수준 | 쓰기 차단 중 B 전에 끝내면 같은 글의 이벤트는 번호순. 다른 토픽의 지정 유형과의 상대 순서는 원래도 보장하지 않음 |
| B. Debezium 증분 스냅샷 | 신호 테이블에 `execute-snapshot`(`additional-conditions`로 id·유형 제한) | 스냅샷 창과 스트리밍이 겹치면 중복 | 스냅샷 행이 이후 스트리밍보다 늦게 나올 수 있음 |
| C. 오프셋 되감기 | Connect `PATCH /offsets`로 02:19Z binlog 위치로 이동 | 그 뒤의 지정 유형을 **모두 다시 보냄**. MongoDB는 `event_id`·`event_seq`로 거르지만 Spark 원본·집계는 중복 | binlog 순서는 유지 |

B는 신호 테이블 생성(DB 변경 승인), 커넥터의 `op=r` 처리 추가, 쓰기 권한이 필요합니다. C는 02:19Z 이후 binlog가 남아 있어야 하고 중복 범위가 가장 큽니다. 받는 쪽 방어: Logstash는 `event_seq`를 문서 버전으로 써서 늦게 온 이전 이벤트를 무시하고, MongoDB 컨슈머는 `event_id`·`event_seq`로 재처리를 거릅니다.

### `published_at`과 보관 정리

Debezium은 `published_at`을 쓰지 않으며 `UPDATE`·`DELETE`를 보내지 않습니다. Python 발행기가 멈춘 동안 Outbox는 줄지 않습니다.

| 안 | 내용 | 위험 |
| --- | --- | --- |
| **1. 확인 전용으로 Python 발행기 재가동(채택)** | `OUTBOX_CDC_ALL_MIN_ID=B`이면 B 이후 행은 보내지 않고, 다섯 토픽의 `outbox_id`·`outbox_event_id` 헤더로 `published_at`을 기록한 뒤 7일(채팅 1일) 지난 행을 지웁니다 | 확인 소비자는 값을 읽지 않음. 새 토픽 두 개의 `READ` 권한 필요 |
| 2. 시간 기준 정리만 | `occurred_at`이 7일 지난 행을 별도 작업으로 삭제 | 커넥터가 7일 넘게 멈추면 보내지 않은 행을 지움 |
| 3. 정리하지 않음 | 그대로 둠 | 아래 증가량만큼 계속 늘어남 |

## 부하 추정

행동 이벤트를 Outbox로 옮길 경우의 추정입니다. 이 양 때문에 행동 이벤트는 직접 발행을 유지합니다. `tests/binlog_load.py`로 MariaDB 10.11.14(ROW, FULL)에서 잰 값입니다(이 PC, 2026-12-29, 5,000건). 행동 이벤트 `post.exposed` 예시(payload 588바이트)를 수집 API처럼 한 건씩 커밋했습니다.

| 동작 | binlog/건 | 테이블/건 |
| --- | ---: | ---: |
| INSERT(건마다 커밋) | 1,824바이트 | 데이터 947 + 색인 102바이트 |
| `published_at` UPDATE(200건씩) | 1,381바이트 | - |
| 보관 DELETE(1,000건씩) | 696바이트 | - |

이용자 수와 이벤트 수는 [행동 이벤트 설계 §6](../../docs/design/behavior-events.md#6-데이터량과-성능)의 **가정**입니다(하루 이용자 5,000명 = 60만 건/일, 최대 초당 50건).

| 하루 이용자 | INSERT binlog/일 | 확인·정리 포함 binlog/일 | 정리 없을 때 Outbox 증가 | 최대 커밋/초 |
| ---: | ---: | ---: | ---: | ---: |
| 5,000 | 약 1.1GB | 약 2.4GB | 약 0.63GB/일(30일 19GB) | 50 |
| 10,000 | 약 2.2GB | 약 4.7GB | 약 1.3GB/일 | 100 |

Debezium은 UPDATE·DELETE도 binlog에서 읽고 버립니다. 수집 API는 이벤트마다 커밋하므로 커밋 수가 이벤트 수와 같습니다. 이 PC에서 한 연결로 초당 약 365건을 커밋했으나 운영 디스크의 fsync 성능은 재지 않았습니다. binlog 보존 기간과 디스크 여유를 이 양에 맞춰 확인합니다.

## 실패 및 롤백

- 전환 중 준비 단계가 실패하면 쓰기 차단을 유지하고 커넥터를 중지합니다. 두 설정을 기본값으로 되돌린 뒤 기존 발행기 상태를 확인하고 요청을 다시 엽니다.
- 쓰기를 재개한 뒤 롤백할 때는 다시 쓰기를 차단하고, **먼저 Connect 태스크를 중지**한 뒤 세 토픽의 종료 오프셋을 기록합니다. 현재 경계 설정을 유지한 상태에서 `tmi-outbox-cdc-ack` 그룹이 그 위치에 도달했는지 확인합니다. 이미 Kafka에 도달한 행의 DB 확인을 마친 뒤 두 슬롯의 `OUTBOX_CDC_MIN_ID=0`으로 전환합니다. 새 발행기가 아직 미발행인 행동·댓글·채팅을 같은 UUID와 순번으로 이어서 보냅니다. `ACTIVITY_OUTBOX_ENABLED=1`은 유지할 수 있으며 커넥터가 다시 준비될 때 새 경계를 정합니다.
- 브로커 단절 등으로 확인 그룹의 위치를 확인할 수 없으면 Connect와 Python의 동시 발행을 피하고 복구 시점까지 Outbox를 보존합니다. 원본 오프셋을 잃었거나 Kafka 보존 기간이 지나면 정확히 어떤 행이 발행됐는지 증명할 수 없습니다. 유실 방지를 우선해 미확인 행을 동일 UUID로 다시 보낼지 운영 담당자가 결정합니다. MongoDB는 행동 `event_id`, 댓글·채팅 `event_seq`로 재처리를 방어합니다. Debezium 3.2의 중단·재시작 경계에서는 Kafka 레코드의 중복 가능성이 있습니다.
- Connect 오프셋이나 스키마 이력을 삭제하거나 강제로 초기화하지 않습니다. 롤백 뒤 CDC를 다시 켤 때는 기존 구간을 건너뛰는 새 ID 경계를 정하고, 쓰기를 멈춘 상태에서 초기 스트리밍 위치를 다시 검증합니다.

## 격리 검증

MariaDB 10.11.14에 신규 설치 SQL을 적용하고, Kafka 4.0.1, Debezium 3.2.7.Final, MongoDB 8.0을 별도 네트워크에서 실행했습니다. 기존 Outbox 행이 있는 상태에서 커넥터를 등록해 이전 행이 CDC로 재발행되지 않는 것을 확인했습니다. 실제 FastAPI API로 만든 합성 이벤트 16건을 기존 MongoDB 소비 코드에 전달했습니다. 브라우저 행동과 비회원 키, 검색, 광고 노출·숨김·클릭, 좋아요·북마크·팔로우, 댓글 생성·수정·삭제, 채팅 REST·WebSocket 및 수정·취소를 포함합니다. 커넥터 중지 중 커밋한 이벤트를 재시작 후 이어서 받아 DB에 완료를 기록했고, 다시 중지한 뒤 남아 있던 이벤트를 Python 발행기로 보냈습니다.

쓰기 중단 상태에서 새로 등록한 커넥터의 초기 위치가 heartbeat 이후 영속화되는 것을 확인했습니다. Kafka 브로커를 중지한 동안에도 행동 수집 API는 DB 커밋 이후 202를 반환했고, 브로커 재시작 후 같은 UUID의 Kafka 전달과 MongoDB 저장 및 완료 기록을 확인했습니다.

운영 버전 조합은 격리된 Linux에서 Java 17, Kafka Connect·브로커 3.9.2, Debezium MariaDB 3.2.7.Final과 systemd `LoadCredential`로 재현했습니다. 호스트 배포판의 `connect-distributed.sh`로 시작하고 변환기 JAR을 MariaDB 플러그인 디렉터리에서 로드했습니다. FileConfigProvider로 등록한 뒤 쓰기 재개 전 초기 오프셋을 확인했고, 같은 버전 조합에서 실제 API 합성 이벤트 16건의 기존 MongoDB 적재, systemd 서비스 중단 중 저장한 행의 재시작 후 발행, 미발행 행의 Python 롤백 발행을 확인했습니다.

전체 발행(1.1.0)은 `tests/isolated.py`로 확인했습니다(2026-12-29, Java 17.0.20.1, Kafka Connect·브로커 3.9.2, Debezium MariaDB 3.2.7.Final, MariaDB 10.11.14). Kafka는 Apache 공식 `kafka_2.13-3.9.2.tgz`(SHA-512 공지값 일치), Debezium은 위 Dockerfile과 같은 SHA-256 플러그인을 사용했습니다. 같은 소스를 빈 Maven 캐시와 기존 캐시에서 빌드한 `outbox-wire-1.1.0.jar`의 SHA-256은 모두 `63f79772dad9711d6ca6d9a660082198da22ee9bedd4139b2ebe508d76395755`였습니다. 기준 행 31건을 백엔드 ORM으로 저장하고 다시 읽어 Python `message()`를 적용한 값과 Connect 출력을 비교했습니다. 28건이 토픽·키·헤더·값 바이트까지 같았고(`activity` 13, `ops` 9, `posts` 4, `comments` 1, `chat` 1), 행동 13건은 FastAPI 직접 발행 값과도 같았습니다. 버전 1 글·댓글과 예전 검색 3건, 경계 전 행, `published_at` UPDATE와 DELETE는 발행되지 않았습니다.

```sh
KAFKA_HOME=<kafka_2.13-3.9.2> DEBEZIUM_PLUGIN=<debezium-connector-mariadb 3.2.7.Final> \
  tests/backend/.venv/bin/python infra/debezium/tests/isolated.py
```

기준 바이트는 `src/test/resources/tmi/wire-cases.json`입니다. `mvn package`의 `OutboxWireTest`가 Java 출력과, `tests/backend/tests/events/test_outbox_wire_cases.py`가 Python 발행기·FastAPI 직접 발행 출력과 비교합니다.

운영 표본 검사는 `verify_wire.py`(읽기 전용)를 씁니다. 격리 검증에서 같은 31건이 모두 OK였습니다. 사용법은 [전환 런북](../../docs/handoff/debezium-outbox-cutover.md) 7·9단계에 있습니다.
