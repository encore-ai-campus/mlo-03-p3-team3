# 게시글 색인과 이용 통계 지연 구분

[파이프라인 대시보드](tmi-pipeline.json)의 왼쪽은 **게시글 변경 → Kafka → Logstash → Elasticsearch**, 오른쪽은 **검색을 포함한 행동 → Kafka → Spark 이용 집계**를 보여 줍니다. 상단 두 값의 단위는 초입니다. 아래 표에서 증상에 맞는 경로를 선택하고 입력량과 수집 시각을 함께 확인하세요.

두 값이 모두 0이어도 전날 검색 품질 결과가 비어 있다면 [대상일별 실행 이력](README.md#검색-배치-실행-이력)과 [검색 배치 예약](../../data-pipelines/transforms/README.md#검색-배치-예약)을 확인하세요.

| 색인 대기 | 이용 집계 지연 | 먼저 확인할 곳 |
| --- | --- | --- |
| 증가 | 0 | [게시물 변경과 색인](#index) |
| 0 | 증가 | [검색 행동과 Spark](#spark) |
| 증가 | 증가 | Kafka 입력·기존 경보·두 경로의 마지막 관측 |
| 0 | 0 | 색인 표본이 반영됐고 Spark가 따라잡은 상태입니다. 전체 일치 여부는 별도 대조에서 확인한다 |
| 공란 | 어느 값이든 | [수집 상태](#collect)를 먼저 확인합니다. 통계 쪽만 비어 있을 때도 같다 |

## 기존 수집 범위

저장소의 [기존 경보](tmi-pipeline.rules.yml), [Logstash 설정](../logstash/README.md), [이용 집계](../../data-pipelines/transforms/USAGE_HOURLY.md)를 기준으로 대조했습니다. 실제 운영 서버의 연결 여부나 수집 주기는 확인하지 않았습니다.

- 기존 `kafka_consumergroup_lag`와 경보 6종을 재사용합니다. 기존 시안의 `tmi_quarantine_events_total`은 격리 토픽 오프셋 증가량으로 대체합니다.
- `tmi_outbox_pending`, `tmi_outbox_retries_total`, `tmi_reconciliation_difference`의 생산자는 확인되지 않았습니다. 이 수치들은 제외했습니다. 발행기와 Debezium은 기존 경보를 보고, 일일 대조·복구는 #252의 절차를 따릅니다. 이 기능은 발행, 재처리, 색인 수정, 경보 추가를 하지 않습니다.
- 기존 `tmi_spark_processed_rows_per_second`, `tmi_spark_checkpoint_timestamp_seconds`, `tmi_aggregation_lag_seconds`도 직접 수집되지 않았습니다. [선택 수집기](../../data-pipelines/transforms/search_metrics.py)가 실제 스트리밍 진행 보고, 커밋 파일과 기존 집계 지연 값을 읽습니다.
- Kafka만으로는 Logstash 큐 이후의 결과가 보이지 않습니다. 로컬 통계와 검색 별칭에서 확인한 최근 표본만 보완했습니다.

<a id="index"></a>

## 게시물 변경과 색인

1. 색인 표본 건수와 미반영 건수를 확인합니다. 원장의 마지막 번호에서 1천 번호 이내, 그중 최근 게시물 변경 최대 100건을 봅니다. 스키마 2의 작성·수정·숨김·복구·삭제만 포함합니다. 조회, 좋아요, 초기 적재는 제외합니다.
2. [검색 별칭 `tmi-posts`](../elasticsearch/README.md)에서 문서 번호로 `_search`를 수행해 본문 없이 외부 버전을 확인합니다. `_version`이 `event_outbox.id` 이상이면 해당 변경은 반영됐습니다. 한 글의 수정이 여러 번이면 변경마다 판정합니다. 대기 시간은 **아직 검색되지 않는 표본의 가장 오래된 변경 시각부터 관측까지**입니다. 완료된 요청의 지연 분포나 전체 원장 누락률을 뜻하지 않습니다. 오래된 변경은 표본에서 벗어날 수 있습니다.
3. Kafka가 밀리면 [그룹·파티션 상태](../logstash/README.md#ls03--kafka-연결과-소비-지연-확인)를 확인합니다. Kafka가 0이어도 큐에 이벤트가 남아 있을 수 있습니다. [Logstash 확인 절차](../logstash/README.md#장애-확인과-롤백)에서 큐, Bulk 오류, 문서별 오류, 버전 충돌, 거부 건수와 로컬 DLQ를 구별합니다. 로그나 DLQ 원문은 대시보드로 보내지 않습니다.

아래 표의 `index_`와 `logstash_` 지표 앞에는 `tmi_search_`가 붙습니다. 두 수집기는 각 1분 간격으로 관측하도록 설계했습니다.

| 지표 | 출처·단위 | 공란 해석 |
| --- | --- | --- |
| `index_sample_events` | 원장 표본 수, 건 | 수집 실패. 대상이 없으면 0건 |
| `index_pending_events` | 문서가 없거나 버전이 낮은 표본 수, 건 | 표본 없음 또는 조회 실패 |
| `index_oldest_pending_seconds` | 미반영 변경의 최대 대기, 초 | 표본 없음 또는 조회 실패. 표본이 전부 반영되면 0초 |
| `kafka_consumergroup_lag` | kafka_exporter의 `tmi-es-posts` 그룹과 `tmi.posts.changed.v1` 토픽, 오프셋 차이 합계 | 음수·미수집 파티션은 제외합니다. 일부만 남으면 합계가 작아질 수 있다 |
| `logstash_queue_events` | 로컬 9600 포트의 `tmi-posts.queue.events_count`, 건 | 통계 API나 큐 필드 누락 |
| `logstash_document_failures_total` | `posts_output.documents.non_retryable_failures`, 재시도 불가 문서 수 | 플러그인이 누계를 제공하지 않거나 5분 창의 표본 부족 |
| `logstash_bulk_failures_total` | `posts_output.bulk_requests.failures`, 실패한 요청 수 | 위와 같음. 문서 오류와 합산하지 않는다 |

두 실패 누계는 최근 5분 증가량을 추정합니다. ES에서 시간 초과나 일부 샤드 실패를 반환하면 표본 전체를 실패로 처리합니다.

<a id="spark"></a>

## 검색 행동과 Spark

1. `tmi.activity.recorded.v1` 유입량과 Spark 처리율을 비교합니다. 둘 다 **전체 행동** 기준입니다. 이 스트림은 `search.completed` 외의 활동도 처리합니다.
2. Spark는 체크포인트에서 읽을 위치를 관리하므로 Kafka 소비 그룹의 커밋 지연으로 추정하지 않습니다. 가장 밀린 파티션과 마지막 처리·커밋 시각을 확인합니다. 입력이 없는 밤에는 두 시각이 오래돼도 정상일 수 있습니다.
3. 입력이 있는데 처리와 커밋이 멈췄다면 [Spark 운영 확인](../spark/README.md)에서 `tmi-spark-cluster@usage_hourly`와 YARN 실행 상태, 실행 중인 [usage_hourly.py](../../data-pipelines/transforms/usage_hourly.py)의 `CHECKPOINT` 아래 `commits` 접근 권한을 확인합니다. 배치 실행 이력은 스트리밍 진행과 구분합니다.

아래 `spark_` 앞에 `tmi_search_`가 붙습니다. 1분 트리거의 진행 보고를 읽어 대기 중인 집계 작업이 약 1분마다 기록합니다. 긴 처리 중에는 갱신이 늦을 수 있습니다.

| 지표 | 출처·단위 | 공란 해석 |
| --- | --- | --- |
| `kafka_topic_partition_current_offset` | kafka_exporter가 읽는 행동 토픽의 5분 평균 유입량, 건/초 | 토픽 누락 또는 표본 부족 |
| `spark_rows_per_second` | 최근 `processedRowsPerSecond`, 행/초 | 진행 보고 없음 |
| `spark_max_offsets_behind` | Kafka 소스의 `maxOffsetsBehindLatest`, 파티션별 오프셋 차이의 최댓값 | 소스 지표 없음 |
| `spark_lag_seconds` | `aggregation_freshness`에 기록하는 지연, 초. 밀려 있을 때 마지막 처리 이벤트부터 현재까지 | 소스 지표가 없거나 밀렸는데 처리한 이벤트가 아직 없음 |
| `spark_processed_timestamp_seconds` | 마지막으로 집계 행을 저장한 시각, 유닉스 초 | 이번 실행에서 아직 저장한 집계가 없음 |
| `spark_checkpoint_timestamp_seconds` | HDFS의 완료된 숫자 이름 `commits` 파일 중 가장 최근 수정 시각, 유닉스 초 | 커밋 전 또는 HDFS 확인 실패 |

시각은 Grafana에서 밀리초로 변환해 한국 시간으로 표시합니다. 체크포인트 경과 시간도 초 단위로 별도 표시합니다.

<a id="collect"></a>

## 수집 상태 확인

Grafana는 1분마다 새로 읽습니다. Kafka·경보는 기존 Prometheus 수집 및 규칙 평가 주기를 따릅니다. 검증 환경의 권장 수집 간격은 30초입니다. `ALERTS`는 발생 중인 기존 경보 수, 격리는 `tmi.dlq.quarantined.v1`의 5분 오프셋 증가량(건)입니다. 경보가 비어 있어도 수집기가 정상이라는 보장은 없습니다.

1. Prometheus 대상 상태와 `node_textfile_scrape_error`부터 확인합니다. 각 `tmi_search_{index,logstash,spark}_collected_timestamp_seconds`는 마지막 수집 성공 시각(유닉스 초)입니다. 180초 이상 지난 파일은 해당 경로의 수치에서 제외합니다. 수집 실패 뒤에도 마지막 관측 시각은 남습니다.
2. 선택 수집기는 node_exporter의 textfile 디렉터리에 서로 다른 `.prom` 파일을 원자적으로 교체합니다. 이 디렉터리를 쓰는 계정과 읽는 계정을 제한합니다. 수집기는 원문, 회원·게시물 번호, 검색어, 동적 라벨을 내보내지 않습니다.
3. Logstash 호스트에서 `search_metrics.py logstash <경로.prom>`은 루프백 통계만 읽습니다. 색인 확인 호스트에서는 SNS 백엔드 의존성과 `PYTHONPATH=services/sns/backend`를 사용해 `search_metrics.py index <경로.prom>`을 실행합니다. 별도 읽기 전용 `TMI_SEARCH_MONITOR_DATABASE_URL`에는 원장의 번호·종류·버전·대상 번호·발생 시각 조회 권한만, `ELASTICSEARCH_URL`·`ELASTICSEARCH_CA_CERT`·`ELASTICSEARCH_API_KEY`에는 검색 별칭 읽기만 필요합니다. 두 작업은 한 번 실행하고 종료합니다. 자동 등록하지 않습니다.
4. Spark는 `USAGE_METRICS_FILE`이 없으면 파일을 쓰거나 체크포인트를 조회하지 않습니다. 지정할 경우 gateway에서 쓰기 가능한 경로를 사용합니다. 이 설정은 스트리밍 작업에만 적용합니다.

## 격리 검증

저장소 루트에서 `promtool`을 PATH에 두고 다음을 실행합니다. 2.53.3에서 기존 경보와 실제 패널 PromQL을 검사했습니다.

```bash
promtool check rules infra/monitoring/tmi-pipeline.rules.yml
promtool test rules infra/monitoring/tests/tmi-pipeline.test.yml
python -m pytest tests/backend/tests/events/test_search_metrics.py
```

테스트는 색인만 360초 지연, 통계만 420초 지연, 둘 다 0초, 수집 전과 3분 만료를 구분합니다. 격리 Grafana에 JSON을 불러올 때 Prometheus 데이터 소스를 선택합니다. 실제 운영 DB, ES, Kafka에 접속하거나 운영 대시보드를 수정하지 않습니다.
