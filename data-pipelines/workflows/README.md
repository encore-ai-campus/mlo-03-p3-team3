# 재처리와 원인 찾기

집계가 비었거나 DB와 다를 때 보는 문서입니다. 작업마다 세는 기준은 [transforms](../transforms/README.md)의 안내에 있습니다.

## 검색 통계가 비어 있을 때

먼저 [예약 이름과 이력 이름](../transforms/README.md#검색-배치-예약)을 맞추세요. 아래는 12월 30일 검색을 조사할 때의 읽기 전용 조회입니다. 날짜 범위에는 전날과 다음 날을 포함합니다.

```sql
SELECT id, job, partition_dt, status, is_backfill, rows_written, started_at, ended_at
FROM tmi_admin.pipeline_runs
WHERE partition_dt BETWEEN '2026-12-29' AND '2026-12-31'
  AND job IN ('lake_daily', 'usage_daily', 'trend_daily', 'search_daily',
              'search_quality_hourly', 'search_rank_hourly', 'search_rank_hourly_recent',
              'content_tag_hourly', 'search_reformulations_daily', 'keyword_gap_daily')
ORDER BY partition_dt, job, id DESC;
```

1. **이력이 없으면** 대상 날짜와 실행 시각을 확인하세요. [실행기](../transforms/run_batch.sh)는 잠금을 최대 600초 기다린 뒤 [예약 조건](../transforms/search_schedule.py)을 검사합니다. 시간별 작업은 현재 UTC 정각부터 다음 정각 전까지의 정기 실행 이력을 봅니다. 일별 예약은 한국 시간 어제(D)가 2026년 12월 30일 이후인 경우에만 제출합니다. 시작일을 포함합니다.
2. **선행 작업을 확인하세요.** `search_daily`는 D−1과 D의 `lake_daily`, 나머지 네 일별 예약은 D의 `search_daily`가 필요합니다. `keyword_gap_daily`는 D의 `trend_daily`도 확인합니다. 날짜별로 가장 큰 `id`의 상태가 `success`여야 합니다.
3. **실패하거나 실행 중이면** `journalctl -u tmi-search-batch@<예약 이름>`에서 해당 시각을 확인하세요. 일별 예약은 같은 작업과 날짜에 실패·실행 중·수동 실행을 포함한 이력이 있으면 같은 날을 다시 제출하지 않습니다. 누락·실패 복구는 원인 확인 후 별도 승인을 받아 진행하세요.
4. **성공했지만 수치가 다르면** [자정 전후의 입력](../transforms/SEARCH_DAILY.md#자정-전후에-확인할-날짜)과 [검색 통계 최신성](../../docs/design/search-freshness.md)을 확인하세요. 예약의 첫 처리는 `is_backfill=0`입니다. 같은 예약에서 앞선 성공분을 다시 계산한 이력도 `is_backfill=1`이므로 이 값만 보고 수동 실행으로 단정할 수 없습니다.

## 다시 계산하기

승인된 작업만 `gateway`에서 실행하세요. 먼저 대상일의 원본 보존 여부와 작업별 인자를 확인하세요. 같은 날짜라도 지연 입력이 추가되면 결과가 달라질 수 있습니다. `rank_recent`는 예약 이름입니다. 이 이름을 수동 실행할 Python 작업명으로 사용하지 마세요.

```bash
again() {
  sudo systemd-run --pipe --wait -p User=tmi-spark -p EnvironmentFile=/etc/tmi-spark/spark.env \
    -p WorkingDirectory=/opt/tmi-spark/current bash data-pipelines/transforms/run_batch.sh "$@"
}
again members_daily --date 2026-12-27
again lake_daily --from 2026-12-25 --to 2026-12-27
```

- 여러 날은 앞에서부터 하루씩 합니다. 실패하면 그날에서 멈추므로 원인을 고친 뒤 그날부터 다시 시작합니다.
- 수동으로 날짜를 주고 실행한 기록은 `pipeline_runs.is_backfill`이 1입니다.
- 예약된 배치가 돌고 있으면 끝날 때까지 기다립니다.

| 작업 | 다시 계산할 수 있는 날 | 원본 |
| --- | --- | --- |
| `content_hourly` | 최근 5일 | Kafka |
| `members_daily`, `trend_daily`, `usage_daily` | `clean`이 있는 날(최대 180일). 그날의 `lake_daily`가 먼저 성공해야 합니다 | HDFS의 `clean` |
| `lake_daily` | 최근 30일. Kafka에서 지워졌으면 HDFS의 `raw`로 정리와 분석 표만 다시 만듭니다 | Kafka, HDFS |
| `ad_mart` | 최근 180일. 그날부터 앞의 9일을 함께 만듭니다. 소재 정보는 복사해 둔 것을 씁니다 | HDFS의 `clean`, 거래 기록은 DB |
| `post_dwell`, `ad_performance` | 최근 29일 | MongoDB. 실행은 [하루 단위 집계](../transforms/README.md#서버에서-켜기) |
| `usage_hourly`, `post_surge` | 날짜를 지정하지 않습니다. 지난 이용은 `usage_daily`로 고칩니다 | 멈춘 곳부터 이어서 읽습니다 |

[DB 사본](../transforms/db_daily.py)과 [안전 관제](../transforms/SAFETY_DAILY.md)는 과거 DB 상태를 날짜 인자로 복원할 수 없습니다. 완성된 사본을 재사용하는 조건을 먼저 확인하세요. 검색 복구 시에는 [검색별 결과](../transforms/SEARCH_DAILY.md)를 확인한 뒤 같은 검색일의 [품질](../transforms/SEARCH_QUALITY_HOURLY.md)과 [재검색어](../transforms/SEARCH_REFORMULATIONS_DAILY.md) 결과를 대조하세요.

## 늦게 도착한 기록

발행기가 멈췄다 켜지면 글, 댓글, 좋아요가 몇 시간 뒤에 한꺼번에 옵니다. 2026-12-28 밤에는 약 11시간 늦었습니다. 잃은 기록은 없지만, 이미 계산한 날에는 빠져 있습니다. 아래 작업은 지연 입력을 찾아 다시 계산합니다. 검색 작업의 갱신 범위는 [검색 예약](../transforms/README.md#자정을-넘긴-행동과-지연-입력)에서 따로 확인하세요.

| 작업 | 하는 일 |
| --- | --- |
| `members_daily`, `trend_daily`, `usage_daily` | 마지막으로 센 뒤 `lake_daily`가 다시 만든 날(최근 7일)도 계산합니다. 그제는 매일 다시 셉니다 |
| `content_hourly` | 지난번 성공한 뒤에 도착한 가장 오래된 기록의 시간부터 셉니다 |
| `lake_daily` | 새로 받은 기록이 일어난 날을 모두 다시 만듭니다 |

- 다시 계산한 날은 `pipeline_runs`에 한 줄 더 남습니다. 로그에는 `입력이 바뀌어 다시 계산합니다`가 나옵니다.
- `content_hourly`는 Kafka에 남은 최근 5일까지만 합니다. `--date`로 날짜를 정하면 그날만 계산합니다.
- 늦게 온 원인은 `event_outbox`의 보내지 않은 행과 발행기에서 찾습니다.

## 값이 DB와 다를 때

DB에서 결과 쪽으로 한 단계씩 내려가며 처음 달라지는 곳을 찾습니다.

| 순서 | 볼 것 | 다르면 |
| ---: | --- | --- |
| 1 | 실행했는지: `SELECT * FROM tmi_admin.pipeline_runs WHERE job = '...' ORDER BY id DESC LIMIT 5` | 실패했으면 `journalctl -u tmi-spark-batch@<작업>` |
| 2 | DB에서 그날 만든 수. 한국 시간 하루는 UTC 전날 15시부터입니다 | 기준이 되는 값입니다 |
| 3 | 품질 검사 `DQ-S01`~`S04` | 이벤트가 덜 왔습니다. `event_outbox`에 보내지 않은 행과 발행기를 봅니다 |
| 4 | `raw`의 행 수와 `DQ-C02` | Kafka에서 덜 읽었습니다. 다시 실행합니다 |
| 5 | `clean/excluded_rows`의 이유 | 형식이 바뀌었으면 [lake.py](../transforms/lake.py)를 `contracts/events`에 맞춥니다 |
| 6 | `mart`의 값 | 여기까지 같으면 화면이나 API의 계산을 봅니다 |

HDFS의 표는 `gateway`에서 조회합니다.

```bash
sudo -u tmi-spark env HADOOP_CONF_DIR=/etc/hadoop /opt/spark/bin/spark-sql --master 'local[1]' \
  --conf spark.sql.catalogImplementation=in-memory -e "
  SELECT rule_id, count(*) FROM parquet.\`/clean/excluded_rows/dt=2026-12-27\` GROUP BY rule_id"
```
