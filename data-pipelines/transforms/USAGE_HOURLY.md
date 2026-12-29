# 시간별 이용 집계 (Spark)

[usage_hourly.py](usage_hourly.py)는 항상 켜 두는 Spark Structured Streaming 작업입니다. Kafka의 행동 기록을 읽어 1분마다 지금 시간의 값을 고쳐 씁니다. 관리자 화면에는 자리가 있지만 채우는 작업이 없어 비어 있던 숫자입니다.

| 표 | 값 | 보이는 곳 (관리자) |
| --- | --- | --- |
| `activity_hourly` | `active_users` 그 시간에 활동한 회원 | 트래픽의 시간별 활동자, 활동 시간대 |
| | `sessions` 그 시간의 방문 | 트래픽의 분석 세션 |
| | `feed_views` 피드에서 글이 보인 횟수 | 트래픽의 피드 조회 |
| | `dau` 한국 시간 0시부터 활동한 회원 | 통계의 DAU, 첫 화면 |
| | `active_5m` 가장 최근에 끝난 5분에 활동한 회원 | 트래픽의 최근 5분 활동자 |
| `search_hourly` | 검색어별 검색 수, 검색한 회원 수, 결과가 없던 검색 수 | 검색어, 첫 화면의 검색 수 |
| `aggregation_freshness` | 마지막 집계 시각 | 모든 화면 위쪽 |

## 세는 기준

- 활동은 글 노출·열람, 동영상 시청, 검색, 광고 열람·클릭·숨기기입니다. 서버가 광고를 내보낸 기록(`ad.served`)은 회원의 행동이 아니라서 뺍니다.
- **글·댓글 작성과 좋아요는 아직 활동으로 세지 않습니다.** 다른 토픽에 있습니다. 화면에서 글을 본 기록이 함께 남으므로 대부분은 이미 세어집니다.
- 회원 수와 방문 수는 어림값입니다. 6만 건으로 시험했을 때 실제와 1% 안팎 차이가 났습니다. 검색 수는 정확합니다.
- `dau`는 마지막 기록이 있는 시간의 행에 적습니다. 그날의 마지막 행이 하루 값입니다.
- `active_5m`은 0분, 5분, 10분처럼 끊은 5분 동안의 회원 수입니다. 끝나고 1분 뒤에 지금 시간의 행을 바꾸고, 아무도 없었으면 0이 됩니다. 밀린 기록을 읽는 동안에는 쓰지 않습니다. 지금 접속해 있는 사람 수가 아닙니다.
- `feed_views`는 추천·최신·팔로잉 피드에서 글이 화면에 나타난 횟수입니다. 같은 글을 두 번 보면 2이고, 로그인하지 않은 사람도 셉니다. 글 상세를 연 것은 세지 않습니다.
- 10분보다 늦게 도착한 기록과 DB에 없는 회원의 시험 기록은 세지 않습니다.
- 검색 결과를 누른 기록은 수집하지 않아 `clicks`는 0입니다.
- 1분마다 쓰는 값은 잠정(`is_provisional`)이고, 다음 날 새벽에 [확정합니다](#다음-날-확정하기).
- WAU, MAU, 가입 뒤 전환, 재방문(`retention_cohort`)은 이 작업이 채우지 않습니다.

## 다음 날 확정하기

[usage_daily.py](usage_daily.py)가 매일 새벽 5시 40분에 어제의 `active_users`, `sessions`, `feed_views`, `search_hourly`를 Kafka에서 다시 세어 바꿉니다. 하루가 끝난 뒤 한꺼번에 세므로 늦게 온 기록도 들어가고, 회원 수와 방문 수도 어림값이 아닙니다. 세는 기준은 1분 집계와 같은 코드입니다. `dau`는 [members_daily](MEMBERS_DAILY.md)가 확정합니다.

- **바꾸기 전 피드 조회나 검색 수가 1%보다 다르면** 품질 검사 `DQ-S08`이 `fail`로 남습니다. 1분 집계가 기록을 빠뜨렸다는 뜻입니다. 값은 이미 고쳐졌으니 원인만 찾습니다.
- 빠진 날은 5일 안에 [다시 계산](../workflows/README.md)합니다. 그 뒤에는 Kafka에서 지워집니다.
- **`usage_hourly.py`의 `CHECKPOINT` 번호를 올리면 지난 날도 잠정값으로 돌아갑니다.** 지난 날을 이 작업으로 다시 확정합니다.
- 권한은 `usage_hourly`와 [lake_daily](LAKE_DAILY.md#켜기)에 준 것이면 됩니다.

## 켜기

VM 준비, 접속 정보, 배포는 [Spark VM 안내](../../infra/spark/README.md)를 따릅니다.

1. DB가 [022_split_databases.sql](../../database/migrations/022_split_databases.sql)까지 적용돼 있어야 합니다. 급증 탐지와 같은 계정에 권한을 더합니다.

   ```sql
   GRANT SELECT, INSERT, DELETE ON tmi_admin.activity_hourly TO 'tmi_spark'@'<VM IP>';
   GRANT SELECT, INSERT, DELETE ON tmi_admin.search_hourly TO 'tmi_spark'@'<VM IP>';
   GRANT SELECT, INSERT, DELETE ON tmi_admin.aggregation_freshness TO 'tmi_spark'@'<VM IP>';
   ```

2. 클러스터의 `gateway`에 설치합니다: [클러스터에서 돌리기](../../infra/spark/README.md#클러스터yarn에서-돌리기)

켜지면 `ready`가 한 번 나오고, 1분마다 `batch 번호: rows 저장한 행 수`가 나옵니다. 세는 방식을 바꾸면 코드의 `CHECKPOINT` 번호를 올립니다.
