# 통합 관제 시안의 시스템 모니터링

Grafana에서 서버·API·DB와 데이터 파이프라인을 나누어 확인하세요. [검색 지연 진단](SEARCH_PIPELINE.md)에서 색인 지연과 이용 집계 지연을 구분하고, 일별 결과가 비어 있으면 [검색 배치 실행 이력](#검색-배치-실행-이력)을 확인하세요.

## 확인한 환경과 시안의 범위

2026년 12월 28일 팀 관제 서버에는 Grafana, Prometheus, Loki, Alloy가 있었고 데이터 서버의 CPU·메모리·디스크, 서비스 상태와 로그를 수집했습니다. 아래 두 JSON은 당시 그 서버에 적용하지 않은 가져오기용 초안입니다. 저장소에 파일을 추가해도 서비스나 알림이 자동으로 실행되지는 않습니다.

1. 개인 검증용 Grafana의 대시보드 가져오기에서 각 JSON을 선택합니다. 동일 UID의 기존 대시보드를 덮어쓰지 않습니다.
2. 상단 메트릭 저장소에서 Prometheus를 선택합니다. 권한은 Grafana 폴더 단위로 설정합니다.
3. 실제 수집기의 이름과 라벨을 대조합니다. 서버는 node_exporter 계열, DB는 mysqld_exporter 계열, Kafka는 kafka_exporter 계열, API는 status 라벨이 있는 요청 카운터와 초 단위 지연 히스토그램을 가정합니다. HAProxy는 proxy와 state 라벨을 사용합니다. 전체 P95는 히스토그램 버킷을 합친 뒤 계산합니다.
4. [검색 경로별 관제](SEARCH_PIPELINE.md)에서 게시물 색인과 검색 행동 통계를 나누어 확인합니다. 기존 Kafka·경보 지표를 재사용하며 `tmi_search_*`는 선택 수집기를 구성한 경우에만 보입니다. 개발 Compose에는 Grafana, Prometheus와 수집기를 포함하지 않습니다.

누락 지표와 대상 중단을 구별합니다. 예를 들어 `up == 0`과 `absent(up{job="api"})`를 실제 job 이름에 맞춰 별도 규칙으로 검증합니다. 미수집 구간을 0으로 채우지 않습니다. 운영 경보 수신처, 재알림 주기 및 재처리 승인은 운영 환경에서 별도로 정합니다.

## 이벤트 파이프라인 경보

[경보 규칙](tmi-pipeline.rules.yml)과 [Alertmanager 설정](alertmanager.yml)을 적용하면 발행기, Debezium, 컨슈머가 멈추거나 밀릴 때 디스코드로 알립니다(#252). 기존 kafka_exporter와 node_exporter(systemd)의 값만 사용하므로 추가 수집 프로그램이나 DB·Kafka 계정이 필요하지 않습니다. API 경보는 HAProxy와 blackbox_exporter의 값을, 가상 사용자 경보는 실행기 PC가 1분마다 보내는 `tmi_sim_*` 값을 씁니다.

| 경보 | 울리는 때 | 먼저 볼 곳 |
| --- | --- | --- |
| `KafkaDown` | Kafka 값을 2분 동안 읽지 못함 | Kafka, kafka_exporter |
| `DebeziumStopped` | 커넥터의 생존 신호가 약 3분 끊김 | 커넥터 상태, `tmi-kafka-connect` 로그 |
| `OutboxPublisherDown` | 발행기가 약 2~3분 꺼져 있거나 계속 다시 켜짐 | `journalctl -u tmi-outbox-publisher`, DB 계정 잠금 |
| `ConsumerDown` | 검색·댓글·채팅·행동 컨슈머가 2분 동안 꺼짐 | 그 컨슈머의 로그 |
| `ConsumerDelayed` | 5분 전 메시지를 아직 읽지 못함 | 받는 쪽 DB, 컨슈머 로그 |
| `EventsQuarantined` | 격리 토픽에 새 메시지가 들어옴 | `tmi.dlq.quarantined.v1` |
| `SparkStreamStopped`, `SparkStreamStuck` | Spark 실시간 작업이 10분 꺼져 있거나, 이벤트가 오는데 처리하지 않음 | `journalctl -u tmi-spark-cluster@<작업>` |
| `SparkBatchFailed`, `SparkBatchLate` | 배치가 실패하거나 예약 시각에 돌지 않음 | `journalctl -u <경보에 나온 이름>`, 그 결과를 읽는 뒤 배치. API 서버의 `tmi-daily@`는 실패만 알립니다 |
| `HdfsUnhealthy` | 저장 서버가 꺼지거나 블록을 읽지 못함 | `hdfs dfsadmin -report` |
| `ClusterMetricsMissing` | Spark·HDFS 값이 10분 끊김 | 모니터링 서버의 `cluster` 수집기 |
| `ServerDown`, `DiskLow` | 서버가 5분 응답하지 않거나 디스크가 15%보다 적음 | 그 서버 |
| `DiskFillingSoon` | 지난 하루의 속도면 3일 안에 디스크 여유가 15%보다 적어짐 | 그 서버에서 커지는 폴더. HDFS 워커는 `/spark-logs` |
| `ApiServerErrors`, `ApiSlow` | 5분 안에 API가 5xx로 답하거나, 응답이 3분 동안 느림 | HAProxy 기록, API 로그 |
| `ApiBackendDown` | HAProxy가 API나 화면 서버 하나를 5분 동안 쓰지 못함 | 그 서버의 API, Nginx 서비스 |
| `SimulationStopped`, `SimulationMetricsMissing` | 돌아야 할 가상 사용자 실행기가 멈추거나 값이 끊김 | 실행기 PC의 `STOP` 파일과 `watch.log` |
| `ExporterDown` | 수집기가 10분 꺼져 그 서버의 다른 경보도 울리지 않음 | 그 서버의 exporter 서비스 |

- 발행기의 완료 확인 그룹 `tmi-outbox-cdc-ack`도 밀림을 봅니다. 발행기를 처음 켜면 지난 기록을 훑는 10여 분 동안 한 번 울릴 수 있습니다.
- 켜져 있지만 Kafka가 거절해 못 보낸 이벤트는 잡지 못합니다. `event_outbox.last_error`에서 확인합니다.
- 모니터링 서버가 꺼지면 알림도 오지 않습니다.
- 새 Spark 작업은 따로 적지 않습니다. gateway에서 켜면 수집기가 예약 시각을 읽어 화면과 경보에 넣고, 끄면 뺍니다.

설치(모니터링 서버, Prometheus 2.45와 Alertmanager 0.26에서 시험):

1. [`tmi-pipeline.rules.yml`](tmi-pipeline.rules.yml)을 `/etc/prometheus/tmi/`에 두고 `prometheus.yml`에 더합니다.

   ```yaml
   rule_files: [/etc/prometheus/tmi/tmi-pipeline.rules.yml]
   alerting:
     alertmanagers:
       - static_configs: [{targets: ["127.0.0.1:9093"]}]
   ```

2. [`alertmanager.yml`](alertmanager.yml)을 서버에 복사해 웹훅 주소를 넣고, Alertmanager 계정만 읽게 권한을 줄입니다. 주소는 저장소에 넣지 않습니다.
3. `promtool check config`와 `amtool check-config`로 확인한 뒤 두 서비스를 다시 읽힙니다.

규칙을 고치면 `promtool test rules infra/monitoring/tests/tmi-pipeline.test.yml`을 통과해야 합니다.

## 검색 배치 실행 이력

[검색 배치 대시보드](tmi-search-runs.json)는 MariaDB의 실행 기록을 읽습니다. 정기 실행과 재처리를 같은 대상일에 모아 보여 줍니다. 배치 실행 버튼이나 관리자 API는 없습니다.

1. 검증용 Grafana에서 MySQL 데이터 소스를 연결하세요. `tmi_admin`의 `pipeline_runs`, `dq_checks`, `dq_check_runs`에만 SELECT 권한이 있는 계정을 씁니다. 데이터 소스와 대시보드의 접근 대상은 관제 담당자로 제한하세요.
2. JSON을 가져오고 **조회 전용 DB**를 선택하세요. 기존 UID `tmi-search-runs`가 있으면 덮어쓰기 전에 확인하세요.
3. **대상일**은 실행 시각과 무관한 한국 시간의 `partition_dt`입니다. 오늘과 직전 30일, 그 이전에 실행 기록이 있는 날짜를 선택할 수 있습니다. 이용 집계 확정(`usage_daily`), 트렌드(`trend_daily`), 레이크(`lake_daily`)와 [검색 예약 7개](../../data-pipelines/transforms/README.md#검색-배치-예약)를 조회합니다. 검색 예약은 정식 일별 집계 시작일(2026-12-30)부터 표시합니다. 그 전에 실행한 작업은 각 작업의 첫 기록일부터 표시합니다.
4. **시도 상태**에서 실패를 선택하세요. 같은 날의 최종 상태와 마지막 성공 시각은 필터 전 기준입니다. 재처리 결과까지 모두 보려면 시도 상태를 전체로 바꾸세요. 실패가 이어지면 아래의 검색 품질 검사와 [재처리 절차](../../data-pipelines/workflows/README.md)를 확인하세요.

- 화면에는 예약 이름을 보여 줍니다. `rank_recent`와 `hourly_tags`의 DB 이력 이름은 각각 `search_rank_hourly_recent`와 `content_tag_hourly`입니다.
- 잠정 순위(`rank_recent`)와 태그(`hourly_tags`)의 대상일은 최근 완료된 두 시간 중 마지막 시간의 한국 날짜입니다. 자정 직후 실행은 전날에 표시됩니다. 같은 대상일의 최종 상태는 가장 최근 시도를 가리킵니다. 이전 시간의 실패가 복구됐는지 확인하려면 시작 시각과 재처리 범위를 대조하세요.
- 일별 확정 순위(`search_rank_hourly`)는 잠정 순위와 별개입니다. 검색 Gold, 품질, 확정 순위, 재검색어, 수요·공급 비교는 다음 날 실행되므로 오늘을 선택하면 아직 기록이 없을 수 있습니다.
- 미실행은 해당 작업과 대상일의 기록이 없다는 뜻입니다. 예약 시각 전이나 실행 기록 저장 전의 실패도 포함할 수 있습니다. 진행 중이 오래 지속되면 실제 프로세스와 작업 로그를 확인하세요.
- 기록 건수는 작업이 성공했을 때 저장한 행의 수입니다. 정상 0건과 집계 미완료(—)를 구분합니다. 지연 자료의 자동 재계산과 날짜를 지정한 재실행은 재처리로 표시합니다. 변경 전의 자동 재계산 기록은 소급해 바꾸지 않습니다.
- 품질 패널은 선택한 대상일의 검색 관련 검사만 보여 줍니다. 작업·시도 필터는 적용되지 않습니다. 검색 관련 검사는 이전 실패와 재검사 결과를 모두 보존합니다. 같은 날짜·규칙에서 번호가 가장 큰 결과가 현재 상태입니다. 배치 실행 번호와 직접 연결하지 않습니다.

### 검증

`tests/backend`에서 `python -m pytest tests/events/test_search_run_history.py tests/events/test_late.py`로 조회문과 자동 재처리 표시를 검사합니다. 실제 연동은 격리된 MariaDB와 Grafana에서 합성 자료로 확인하세요. 하루의 정기 실패와 이틀 뒤의 재처리 성공을 넣고 대상일로 조회합니다. 실패만 선택해도 최종 상태는 성공이어야 합니다. 조회 권한 오류나 연결 실패를 미실행으로 판정하지 않습니다.

## 검색 API 실패율 경보 (N04)

[회원별 반복 검색](../../data-pipelines/transforms/ABUSE_WATCH.md#n04-반복-검색)은 검색을 완료한 회원의 행동을 살핍니다. `SearchApiHighFailureRate`는 서비스 전체의 HTTP 응답으로 판단하고 기존 Alertmanager로만 보냅니다. 회원 사건을 만들지 않습니다.

- **분모**는 SNS Uvicorn이 직접 응답한 `GET /api/search`의 2xx와 5xx 합계입니다. 무결과 200, 탭 변경, 이어 받기, 같은 경로의 사용자 제안도 API의 응답에 포함합니다. 다른 경로, 잘못된 입력(422), 요청 제한(429) 등 4xx는 제외합니다.
- **분자**는 그중 5xx 응답입니다. ES 시간 초과를 처리한 503을 포함합니다. 요청이 SNS까지 도달하기 전에 발생한 HAProxy 오류나 연결 중단은 서버와 프록시 생존 지표로 따로 확인하세요.
- 최근 5분의 인스턴스별 카운터 증가량을 합산합니다. 응답 50건 이상, 실패율 10% 이상이 2분 동안 이어지면 경고합니다. 50건 중 5건 수준의 실패부터 확인하고 한두 건의 일시 오류는 걸러내기 위한 시험 기준입니다. Prometheus의 구간 경계 보간으로 증가량은 추정값입니다. 실제 트래픽과 정상 시간대의 오류 분포를 확인해 조정하세요.

### 격리 환경에서 수집 확인

기존 수집 설정은 자동으로 변경되지 않습니다. [예시 로그 설정](search-uvicorn.json)은 Uvicorn 접근 로그를 [응답 집계기](../../data-pipelines/transforms/search_http_metrics.py)로 대체하므로 다른 경로의 접근 로그도 출력하지 않습니다. 기존 접근 로그를 보존해야 하는 환경에서는 바로 적용하지 않습니다. SNS 백엔드 의존성을 설치한 뒤 저장소 최상위에서 실행하세요.

```bash
export PYTHONPATH="$PWD/services/sns/backend:$PWD/data-pipelines/transforms"
export SEARCH_HTTP_METRICS_FILE="$(mktemp -d)/search-api.prom"
python -m uvicorn tmi_sns.main:app --host 127.0.0.1 --port 18000 --workers 1 --log-config infra/monitoring/search-uvicorn.json
```

1. 요청 원문·토큰·주소를 기록하지 않고 Uvicorn 0.58의 응답 인자에서 경로·메서드·HTTP 상태만 검사합니다. 15초마다 `tmi_search_api_requests_total`, `tmi_search_api_failures_total`, `tmi_search_api_collected_timestamp_seconds`만 원자적으로 씁니다. 테스트에서 200 두 건, 503과 500 각 한 건, 422와 429 각 한 건을 반환하면 분모 4건, 분자 2건입니다.
2. 한 호스트의 수집 경로마다 단일 프로세스만 씁니다. 자동 재시작 개발 모드와 여러 워커가 같은 경로를 공유하면 카운터가 섞입니다. 적용 시 node_exporter의 전용 textfile 디렉터리를 사용하고 인스턴스별 세 지표의 수집 시각과 값이 맞는지 먼저 대조하세요. 90초 이상 오래된 자료는 제외합니다. 수집 누락이나 분모 0은 정상 판정 근거가 아닙니다.
3. `promtool check rules infra/monitoring/tmi-pipeline.rules.yml`과 `promtool test rules infra/monitoring/tests/tmi-pipeline.test.yml`로 경보·복구와 소량 표본을 확인하세요. 중단할 때는 기존 로그 설정을 복구하고 해당 수집이 중지됐는지 확인하세요.
