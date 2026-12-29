# 재처리와 원인 찾기

집계가 비었거나 DB와 다를 때 보는 문서입니다. 작업마다 세는 기준은 [transforms](../transforms/README.md)의 안내에 있습니다.

## 다시 계산하기

`gateway`에서 실행합니다. 같은 날짜를 여러 번 돌려도 결과가 같습니다.

```bash
again() {
  sudo systemd-run --pipe --wait -p User=tmi-spark -p EnvironmentFile=/etc/tmi-spark/spark.env \
    -p WorkingDirectory=/opt/tmi-spark/current bash data-pipelines/transforms/run_batch.sh "$@"
}
again members_daily --date 2026-12-27
again lake_daily --from 2026-12-25 --to 2026-12-27
```

- 여러 날은 앞에서부터 하루씩 합니다. 실패하면 그날에서 멈추므로 원인을 고친 뒤 그날부터 다시 시작합니다.
- 날짜를 주고 실행한 기록은 `pipeline_runs.is_backfill`이 1입니다.
- 예약된 배치가 돌고 있으면 끝날 때까지 기다립니다.

| 작업 | 다시 계산할 수 있는 날 | 원본 |
| --- | --- | --- |
| `members_daily`, `content_hourly`, `trend_daily`, `usage_daily` | 최근 5일 | Kafka |
| `lake_daily` | 최근 30일. Kafka에서 지워졌으면 HDFS의 `raw`로 정리와 분석 표만 다시 만듭니다 | Kafka, HDFS |
| `post_dwell`, `ad_performance` | 최근 29일 | MongoDB. 실행은 [하루 단위 집계](../transforms/README.md#서버에서-켜기) |
| `usage_hourly`, `post_surge` | 날짜를 지정하지 않습니다. 지난 이용은 `usage_daily`로 고칩니다 | 멈춘 곳부터 이어서 읽습니다 |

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
