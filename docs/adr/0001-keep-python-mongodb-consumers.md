# ADR 0001: MongoDB 적재는 Python 컨슈머를 유지하고 Kafka Sink로 바꾸지 않는다

- 상태: 승인(소유자 결정)
- 날짜: 2026-12-30
- 관련: [이슈 #488](https://github.com/encore-ai-campus/mlo-03-p3-team3/issues/488) · [MongoDB 적재](../../data-pipelines/ingestion/mongodb/README.md) · [Debezium 발행](../../infra/debezium/README.md) · [Debezium 전환 런북](../handoff/debezium-outbox-cutover.md)
- 표기: **[관측]** 저장소 코드·문서로 확인, **[문서]** MongoDB 공식 문서·릴리스 노트 기반(운영 JAR로 미검증), **[가정]** 미확인.

## 배경

- [관측] 2026-12-29 Debezium Source 전환으로 DB 상태 변경 이벤트는 .208 Kafka Connect 3.9.2의 `tmi-outbox-cdc` 커넥터가 발행한다.
- 이어서 MongoDB 적재 컨슈머 3개(`tmi-mongo@activity`·`tmi-mongo@chat`·`tmi-mongo@comments`)를 MongoDB Kafka Sink 3.1.3으로 바꾸는 안을 읽기 전용으로 분석했다.
- [관측] 운영 컨슈머는 .204와 .205에서 같은 소비 그룹(`tmi-mongo-activity`·`tmi-mongo-chat`·`tmi-mongo-comments`)으로 돌고, 지연(lag)은 0이다. 쓰기는 멱등이다(행동 `event_id`, 댓글·채팅 `event_seq` 가드).

## 결정

Python MongoDB 컨슈머를 유지한다. MongoDB Kafka Sink 커넥터로 전환하지 않는다. Kafka Connect는 Source(Debezium) 전용으로 둔다.

## 이유

1. [문서] 내장 Sink 설정만으로는 현재 규칙을 재현할 수 없다. Decimal128 ID(2^64 범위 검사), 중첩 필드의 BSON Date 변환, `event_seq` 가드 교체, 계약 검증, 행동 `expires_at` 계산과 만료분 건너뛰기가 모두 빠진다.
2. 재현하려면 커스텀 Java JAR(SMT 3개 + WriteModel 전략 2개)이 필요하다. 검증 로직은 사실상 Python 코드를 Java로 옮기는 일이다.
3. [문서] 충돌 격리를 잃는다. bulkWrite는 BEFORE 문서를 돌려주지 않아 `event_id_conflict`, `event_seq_conflict`를 탐지할 수 없고, `room_seq_conflict`는 같은 `_id` 경합과 다른 메시지 점유를 구분하지 못한다.
4. [문서] Connect DLQ는 원본 키·값 전체를 복사한다. 댓글·채팅 본문을 넣지 않는 메타데이터 전용 DLQ 원칙(`{topic, partition, offset, error_type}`)과 맞지 않고, 내장 기능으로 본문을 지울 수 없다.
5. [문서] 재시도를 소진한 태스크는 FAILED가 되고 Kafka Connect 3.9에는 자동 재시작이 없다. 외부 재시작 감시가 필요하다. 현재 Python은 실패 위치에서 무한 재시도한다.
6. [관측] Connect는 .208 단일 노드다. Debezium과 MongoDB 적재 전체가 한 호스트에 몰린다.
7. 기능상 얻는 것이 없고 운영 구조만 바뀐다. 불필요한 기술 도입을 피한다는 프로젝트 규칙(AGENTS.md 3절)에 따른다.

## 검토한 대안

| 대안 | 내용 | 판단 |
| --- | --- | --- |
| A. 전체 Sink 전환 | 커스텀 JAR(`TmiActivityWire`·`TmiCommentWire`·`TmiChatWire` SMT, `InsertIfAbsentStrategy`, `SeqGuardedReplaceStrategy`)로 세 컨슈머를 모두 교체 | 채택 안 함. 위 이유 1–7 전부 해당 |
| B. activity만 먼저 Sink | 규칙이 가장 단순한 행동 적재(insert-if-absent)만 전환하고 결과를 보고 댓글·채팅 결정 | 채택 안 함. `event_id_conflict` 탐지 상실, JAR·DLQ·재시작 감시 비용은 그대로 들고 Python 컨슈머 2개가 남아 운영 일원화도 안 된다 |
| C. Python 유지 | 현재 컨슈머와 시험을 유지 | **채택** |

## 영향

- Python 컨슈머(`data-pipelines/ingestion/mongodb/`)와 단위·격리 시험을 계속 유지보수한다. 계약이 바뀌면 이 코드와 시험을 함께 고친다.
- Kafka Connect는 Source 전용(Debezium `tmi-outbox-cdc`)으로 남는다. MongoDB Sink 플러그인, 커스텀 Sink JAR, Sink용 DLQ 토픽은 만들지 않는다.
- 분석 문서의 2·3단계(설정 설계·격리 검증, 전환 방식 비교)는 진행하지 않는다.
- [가정] 운영 Connect의 플러그인 목록과 워커 설정(`connector.client.config.override.policy`, `offset.flush.interval.ms` 등)은 확인하지 않았다. 이 결정에는 필요하지 않다.

## 재검토 조건

다음 중 하나가 생기면 이 결정을 다시 검토한다.

- MongoDB 외의 Sink 대상이 늘어 Connect로 일원화할 이득이 생긴다.
- Kafka Connect가 다중 노드 클러스터가 된다.
- Python 컨슈머의 유지보수 비용이 커진다.
