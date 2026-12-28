# 하루·주간·월간 활동 회원과 재방문율 (Spark)

[members_daily.py](members_daily.py)는 하루에 한 번 어제 것을 계산하는 Spark 배치입니다. 관리자 화면에는 자리가 있지만 채우는 작업이 없어 비어 있던 숫자입니다.

| 표 | 값 | 보이는 곳 (관리자) |
| --- | --- | --- |
| `activity_hourly` | `dau`, `wau`, `mau` 기준일을 포함한 1일, 7일, 30일 동안 활동한 회원 | 통계의 DAU, WAU, MAU, DAU / MAU |
| `retention_cohort` | 가입한 날별로 1일, 7일, 30일 뒤에 다시 활동한 회원 | 전환·리텐션의 가입일별 재방문율 |

## 세는 기준

- [기획서의 지표 정의](../../docs/planning/tmi-service-spec.md)를 따릅니다. 날짜는 한국 시간이고, 일별 회원 수를 더하지 않고 기간 전체에서 한 사람을 한 번만 셉니다.
- 활동은 글 노출·열람, 동영상 시청, 검색, 광고 열람·클릭·숨기기입니다. 서버가 광고를 내보낸 기록(`ad.served`)과 시뮬레이터 이벤트는 뺍니다.
- **글·댓글 작성과 좋아요는 아직 활동으로 세지 않습니다.** 다른 토픽에 있습니다. 화면에서 글을 본 기록이 함께 남으므로 대부분은 이미 세어집니다.
- 재방문의 대상은 그날 가입한 `member`입니다. 운영자 계정은 뺍니다.
- 그날의 값은 한국 시간 23시 자리에 적습니다. 어림값이 아니라 정확한 수입니다.
- 앞의 날짜가 모자라면 있는 날로만 세고 잠정(`is_provisional`)으로 표시합니다. 처음 켠 뒤 WAU는 7일째, MAU는 30일째부터 확정됩니다.

## 회원 번호를 따로 남기는 이유

행동 원본은 Kafka에 7일, MongoDB에 30일만 있습니다. MAU는 30일 전 0시부터 필요한데, 다음 날 새벽에는 그 첫날이 이미 지워지기 시작했습니다. 그래서 그날 활동한 회원 번호만 `MEMBER_DAYS_DIR`에 하루에 한 폴더(`dt=2026-12-27`)씩 남기고 이것을 합쳐 셉니다. 무엇을 했는지는 남기지 않습니다. 오래된 폴더를 지우는 작업은 아직 없습니다.

## 켜기

VM 준비와 접속 정보는 [Spark VM 안내](../../infra/spark/README.md)를 따릅니다. **자동 실행은 아직 등록하지 않았습니다.** 아래를 마친 뒤 한 번 실행해 보고 정합니다.

1. DB가 [022_split_databases.sql](../../database/migrations/022_split_databases.sql)까지 적용돼 있어야 합니다. Spark 계정에 권한을 더합니다.

   ```sql
   GRANT SELECT (id, role, created_at) ON tmi.users TO 'tmi_spark'@'<VM IP>';
   GRANT SELECT, INSERT, DELETE ON tmi_admin.activity_hourly TO 'tmi_spark'@'<VM IP>';
   GRANT SELECT, INSERT, DELETE ON tmi_admin.retention_cohort TO 'tmi_spark'@'<VM IP>';
   GRANT SELECT, INSERT, UPDATE ON tmi_admin.pipeline_runs TO 'tmi_spark'@'<VM IP>';
   ```

2. Kafka 계정에 `tmi.activity.recorded.v1` 토픽과 `tmi-spark-members` 그룹의 읽기 권한을 더합니다.
3. `spark.env`에 저장할 곳을 적습니다.

   ```ini
   MEMBER_DAYS_DIR=hdfs:///clean/member_days
   ```

4. 다른 Spark 작업과 같은 환경 변수로 실행합니다. 날짜를 주지 않으면 어제입니다.

   ```bash
   spark-submit --driver-memory 700m data-pipelines/transforms/members_daily.py --date 2026-12-27
   ```

## 확인과 다시 계산

실행 기록은 `tmi_admin.pipeline_runs`에 `members_daily`로 남습니다. 여러 번 실행해도 결과가 같습니다.

- **빠진 날은 6일 안에 채웁니다.** 그 안에는 Kafka에서 다시 뽑고, 그 뒤에는 남겨 둔 폴더로만 계산합니다. 폴더도 없으면 거절합니다.
- 빠진 날을 채웠으면 그 뒤의 날짜도 차례로 다시 실행해야 WAU와 MAU에 들어갑니다.
- 그날 기록이 하나도 없으면 실패로 보고, 저장된 결과와 폴더를 바꾸지 않습니다.
