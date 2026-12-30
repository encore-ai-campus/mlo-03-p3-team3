# 작성자 주간 성장 (Spark)

[creator_weekly.py](creator_weekly.py)는 [요청서 6](../../docs/planning/data-requests/06-creator-growth.md)의 작성자 주간 지표를 만들 배치입니다. 설계는 [creator-growth-pipeline.md](../../docs/design/creator-growth-pipeline.md)에 있습니다. **지금은 제재 기록의 하루 사본만 뜹니다.** 주간 팩트(`mart.fact_creator_week`)는 Phase 4에서 더합니다.

| 저장하는 곳 | 한 행 | 폴더 날짜 | 보존 |
| --- | --- | --- | --- |
| `/raw/db_moderation_actions` | `tmi_admin.moderation_actions`의 조치 한 건. `id`, `action_type`, `target_type`, `target_id`, `created_at` | 조치한 날(한국 시간) | 30일 |

- 조치는 추가만 되고 고치지 않습니다(되돌리기도 새 행). 그래서 지난 날도 같은 값으로 다시 뜰 수 있고, [광고 거래 사본](AD_MART.md)처럼 날짜별로 그날 만든 행만 담습니다.
- 실행마다 마지막 날을 포함한 7일 중 아직 없는 날을 뜹니다. 다 뜬 날은 바꾸지 않습니다. 작업이 일주일 넘게 멈췄다면 `--date`로 지난 날을 다시 돌립니다.
- 사유 문장(`reason`), 운영자, 멱등 키, 만료 시각은 읽지 않습니다. 정지가 풀렸는지는 `clean.users`의 상태로 봅니다.
- 이 표는 이 작업만 씁니다. [요청서 3](../../docs/planning/data-requests/03-safety-review.md)의 안전 관제도 이 표를 읽습니다.

## 켜기

매일 06:30(한국 시간)에 [tmi-spark-batch@creator_weekly.timer](../../infra/systemd/tmi-spark-batch@creator_weekly.timer)가 실행합니다(담당자 승인, 2026-12-30). `feed_daily`(06:20) 뒤, `feed_ranking`(월요일 06:40) 앞이고, 배치는 한 번에 하나만 돌아 앞의 것이 늦으면 기다립니다. 지금은 DB만 읽지만 주간 표를 더하면 `lake_daily`(05:20)와 `db_daily`(05:50) 뒤여야 합니다.

1. Spark 작업의 DB 계정에 읽기 권한을 더합니다. 사유 문장은 열 단위로 막습니다. 실행 기록(`pipeline_runs`) 권한은 다른 Spark 작업과 같습니다.

   ```sql
   GRANT SELECT (id, action_type, target_type, target_id, created_at) ON tmi_admin.moderation_actions TO 'tmi_spark'@'<VM IP>';
   ```

2. [배포](../../infra/spark/README.md#배포)하면 `install_spark.sh`의 `batches`에 있어 06:30에 예약됩니다. 권한이 없으면 이 작업만 실패하고 다른 작업에는 영향이 없습니다.

## 시험

```bash
cd tests/backend && python -m pytest tests/events/test_creator_weekly.py
```

사본을 실제로 뜨는 시험은 pyspark와 Java가 있을 때만 돕니다.
