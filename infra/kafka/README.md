# Kafka 토픽과 권한

[#238](https://github.com/encore-ai-campus/mlo-03-p3-team3/issues/238)과 [Kafka 이벤트 명세 §4](../../docs/design/kafka-event-spec.md#4-토픽)를 기준으로 ZooKeeper 한 대와 Kafka 3.9 브로커 한 대를 사용합니다. 토픽 이름은 `tmi.<도메인>.<과거형 동작>.v<버전>` 형식으로 정합니다. 예를 들어 `tmi.posts.changed.v1`의 메시지에는 `post.created`, `post.updated`처럼 개별 동작을 `event_type`으로 기록합니다.

[토픽 생성 스크립트](create-topics.sh)에서 파티션·보존 기간을, [ACL 스크립트](apply-acls.sh)에서 인증 주체별 토픽·그룹 권한을 확인하세요. 이벤트 발생 조건, 메시지 키와 필드, 버전 호환 규칙은 [Kafka 이벤트 명세](../../docs/design/kafka-event-spec.md)를 기준으로 합니다.

아래 절차는 인증·인가를 사용하는 브로커를 전제로 합니다. 적용 전에 대상 리스너와 authorizer 설정을 확인하세요. [Outbox 전환 당시의 설정](../../docs/handoff/debezium-outbox-cutover.md#cutover-before)과 [인가를 다시 켤 때 필요한 권한](../../docs/handoff/debezium-outbox-cutover.md#12-나중-단계-sasl_ssl과-authorizer를-다시-켤-때의-acl)을 구분하세요.

## 브로커 준비

- Kafka와 ZooKeeper에 각각 영속 데이터 경로를 사용합니다. 각 노드의 서비스 관리자에서 부팅 시 자동 실행을 켜고 Kafka보다 ZooKeeper가 먼저 연결을 받을 수 있게 구성합니다.
- 기존 브로커 설정을 대조한 후 [공통 설정 예시](server.properties.example)의 자동 토픽 생성, 복제, 인가 설정을 적용합니다. 내부 토픽이 이미 있다면 실제 복제 계수를 따로 확인합니다. 브로커 기본값 변경은 이미 만들어진 토픽의 복제본을 옮기지 않습니다.
- 브로커에 TLS가 적용된 인증 리스너를 사용하고, ZooKeeper는 브로커에만 접근을 허용합니다. 서비스마다 아래의 별도 인증 주체를 발급합니다. 브로커와 관리자 인증 주체가 예시와 다르면 `super.users`를 실제 브로커·관리자 주체와 맞춥니다. 애플리케이션 주체에는 관리자 권한을 주지 않습니다. 접속 주소와 인증 파일은 서버 설정으로 관리합니다.

## 토픽 생성

| 토픽 | 파티션 | 보존 기간 |
| --- | ---: | ---: |
| `tmi.posts.changed.v1` | 6 | 7일 |
| `tmi.comments.changed.v1` | 6 | 7일 |
| `tmi.chat.changed.v1` | 6 | 3일 |
| `tmi.activity.recorded.v1` | 6 | 7일 |
| `tmi.ops.recorded.v1` | 3 | 7일 |
| `tmi.dlq.quarantined.v1` | 1 | 14일 |

Kafka 관리 호스트에서 `KAFKA_HOME`, `KAFKA_BOOTSTRAP_SERVERS`, `KAFKA_ADMIN_CONFIG`를 환경 변수로 지정합니다. `KAFKA_ADMIN_CONFIG`는 관리자 인증과 TLS 설정을 담은 Kafka 클라이언트 properties 파일 경로입니다. 저장소 루트에서 아래를 실행합니다.

```bash
bash infra/kafka/create-topics.sh
bash infra/kafka/apply-acls.sh
```

생성 스크립트는 Kafka Admin API에 연결해 토픽별 설정을 확인합니다. 이미 존재하는 토픽은 그대로 조회하고 명세와 다르면 오류를 반환합니다. Kafbat UI에서 직접 만들 때는 **Topics → Add a Topic**에서 표의 파티션 수와 보존 기간을 입력합니다. 보존 기간(밀리초)은 7일 `604800000`, 3일 `259200000`, 14일 `1209600000`입니다. 모든 토픽의 복제 계수와 최소 동기 복제본은 1, 정리 정책은 `delete`입니다.

## 접근 권한

| 인증 주체 | 권한 |
| --- | --- |
| `tmi_publisher` | 게시글, 댓글, 채팅, 행동, 운영 토픽 쓰기 |
| `tmi_activity_api` | 행동 토픽 쓰기 |
| `tmi_logstash` | 게시글 토픽과 `tmi-es-posts` 그룹 읽기 |
| `tmi_mongo_posts` | 게시글 토픽과 `tmi-mongo-posts` 그룹 읽기, DLQ 쓰기 |
| `tmi_mongo_comments` | 댓글 토픽과 `tmi-mongo-comments` 그룹 읽기, DLQ 쓰기 |
| `tmi_mongo_chat` | 채팅 토픽과 `tmi-mongo-chat` 그룹 읽기, DLQ 쓰기 |
| `tmi_mongo_activity` | 행동 토픽과 `tmi-mongo-activity` 그룹 읽기, DLQ 쓰기 |
| `tmi_dlq_reader` | DLQ 토픽과 `tmi-dlq-review` 그룹 읽기 |

ACL 스크립트는 이 표의 권한을 추가합니다. 기존 클러스터에 적용할 때는 아래 조회로 채팅 토픽에 적용되는 리터럴·접두사·와일드카드 ACL을 함께 확인합니다. 공용 컨슈머에는 채팅 권한을 부여하지 않고, DLQ에는 원본 본문 대신 오류 위치와 종류만 기록합니다.

```bash
"$KAFKA_HOME/bin/kafka-acls.sh" --bootstrap-server "$KAFKA_BOOTSTRAP_SERVERS" \
  --command-config "$KAFKA_ADMIN_CONFIG" --list \
  --topic tmi.chat.changed.v1 --resource-pattern-type match
```

## 기존 토픽 전환

Kafka에서 토픽 이름을 바꾸려면 새 토픽을 생성해야 합니다. 기존 `tmi.<도메인>.v1` 토픽에서 파티션별 메시지와 소비 위치를 확인하고, 새 토픽에 ACL을 적용한 뒤 발행자와 소비자의 설정을 함께 전환합니다. 메시지가 있으면 같은 키와 키별 순서를 유지해 옮기고 새 토픽에서 처리 건수를 검증합니다. 기존 토픽은 전환을 검증할 때까지 보존합니다. [Apache Kafka 토픽 관리](https://kafka.apache.org/39/operations/multi-tenancy/)

## 확인

1. 토픽 생성 스크립트를 다시 실행해 실제 파티션, 보존 기간, 복제 계수를 검증합니다. 브로커 한 대가 보이고 각 파티션의 리더와 동기 복제본이 그 브로커인지 확인합니다.
2. 격리 환경에서 같은 키와 일련번호를 넣은 합성 메시지 100개를 전송하고, 컨슈머에서 모두 같은 파티션에 번호순으로 들어오는지 확인합니다.
3. 발행기와 채팅 컨슈머가 각자 쓰기·읽기를 수행하고, Logstash로 채팅 토픽을 읽으면 인가 오류가 나는지 확인합니다.
4. 재시작이 허용된 점검 시간에 재시작 후 자동 기동 상태를 확인합니다. 이전에 보낸 합성 메시지가 남아 있는지 조회합니다.

## 여러 브로커에서 한 대로 전환

서비스 토픽과 내부 토픽의 기존 파티션 배치, 오프셋, 설정과 데이터 백업을 확보합니다. 남길 브로커가 모든 파티션의 동기 복제본을 보유한 상태에서 토픽의 최소 동기 복제본을 1로 조정하고, [Kafka 파티션 재할당 도구](https://kafka.apache.org/39/operations/basic-kafka-operations/)로 각 파티션을 그 브로커 한 대에 할당합니다. 파티션 수와 토픽 이름은 유지합니다.

재할당이 끝나면 모든 파티션의 리더·복제본·동기 복제본이 남긴 브로커인지 확인한 뒤 다른 브로커의 서비스를 종료합니다. Kafka 기본값, 발행기, 컨슈머, Kafbat의 브로커 연결 주소를 단일 브로커에 맞추고 메시지를 다시 조회합니다.
