# 검색어와 시간별 검색 품질

[검색 품질 배치](search_quality_hourly.py)는 [요청서 2의 SRC-D2](../../docs/planning/data-requests/02-search-content-gap.md)를 위해 검색을 시작한 **UTC 정각과 검색어 번호**마다 한 행을 저장합니다. 일별 Gold를 시간별로 나누므로 실시간 지표가 아닙니다. 오늘 값은 [낮의 잠정값](#낮의-잠정값)으로 먼저 보여 줍니다. 품질 표에는 검색어 원문, 검색 번호, 회원 번호를 저장하지 않습니다.

## 표 결정과 실행 순서

| 표 | 결정 | 담당 작업과 역할 |
| --- | --- | --- |
| [`mart.fact_search`](../../docs/data/gold-dictionary.md#martfact_search) | 활용 | #449의 `search_daily`가 재전송을 제거하고 클릭과 반응을 검색 한 건에 연결합니다. |
| `tmi_admin.search_hourly` | 기존 유지 | [`usage_hourly`, `usage_daily`](USAGE_HOURLY.md)가 검색량과 순위용 값을 관리합니다. 두 작업이 기록하는 `clicks=0`은 검색 품질 계산에 쓰지 않습니다. |
| [`tmi_admin.search_quality_hourly`](../../docs/design/erd.md) | 신규 | `search_quality_hourly`만 씁니다. 기존 검색량 집계가 날짜를 다시 쓰더라도 이 표의 클릭·반응은 그대로 남습니다. |

1. [신규 설치 SQL](../../database/schema/install.sql) 또는 [기존 DB용 변경 SQL](../../database/migrations/027_add_search_quality_hourly.sql) 적용 여부를 확인합니다. Spark 계정에는 `tmi_admin.pipeline_runs`의 조회·등록·수정 권한과 품질 표의 조회·등록·삭제 권한이 필요합니다.
2. [정식 예약](README.md#검색-배치-예약)은 매일 한국 시간 07:28에 어제 날짜를 지정합니다. [공용 실행기](run_batch.sh)가 배치 잠금을 얻은 뒤 해당 날짜의 `search_daily` 최신 실행이 성공했는지 확인합니다.
3. 수동 실행에서 날짜를 생략하면 어제를 처리하고, 지연 허용 기간 7일과 자정 직전 하루 안에서 Gold를 새로 썼거나 품질 집계가 빠진 날도 처리합니다. `pipeline_runs`의 날짜별 최신 Gold 실행 번호와 최근 품질 집계 성공 번호를 비교합니다. 과거 날짜는 개별 실행으로 기록되므로 날짜별 실패도 확인합니다.

```bash
bash data-pipelines/transforms/run_batch.sh search_quality_hourly
```

정기 실행에서는 이전에 성공한 날짜 중 검색별 Gold가 갱신된 날도 [예약 범위](README.md#자정을-넘긴-행동과-지연-입력) 안에서 다시 계산합니다. [관리자 화면](../../docs/design/search-freshness.md)에서 계산 시각과 비교 가능 여부를 확인하세요.

수동 실행에서 날짜를 지정하면 한국 시간 해당 날짜만 교체합니다. 자정 뒤 늦은 클릭이 들어오면 전날의 검색별 Gold부터 다시 만들고 **검색을 시작한 날짜**를 지정합니다. 더 오래된 날이나 여러 날을 직접 복구할 때는 두 작업에 같은 `--from`, `--to` 범위를 사용합니다.

```bash
bash data-pipelines/transforms/run_batch.sh search_daily --date 2026-12-28
bash data-pipelines/transforms/run_batch.sh search_quality_hourly --date 2026-12-28
```

## 낮의 잠정값

[today_search.py](today_search.py)는 09·12·15·18·21시 20분에 오늘 0시부터 **끝난 시간까지**의 검색을 다시 셉니다. 오늘 받은 이벤트를 정리하고 검색별로 이은 뒤 같은 표에 저장합니다. 계산은 새벽 배치와 같은 코드를 씁니다.

| 구분 | 새벽 확정 | 낮의 잠정값 |
| --- | --- | --- |
| 대상 | 어제까지 | 오늘만 |
| 표시 | 관찰이 끝나면 `is_provisional=0` | 모든 행이 `is_provisional=1` |
| 파일 | `raw`, `clean`, `mart` | `/user/tmi-spark/today`. 실행할 때마다 지우고 다시 씀 |
| 실행 이력 | `lake_daily`, `search_daily`, `search_quality_hourly` | `today_search` |
| 품질 검사 이력 | 남김 | 남기지 않음. 중복, 건수, 검색어 번호가 맞지 않으면 저장하지 않음 |

- 다음 날 07:28의 `search_quality_hourly`가 그날 행을 확정값으로 모두 바꿉니다. 낮 실행이 없었거나 실패했어도 결과는 같습니다.
- 다른 배치가 돌고 있으면 건너뛰고, 20분이 지나면 멈춥니다. 다음 회차가 같은 범위를 다시 계산합니다.
- 21시 20분 뒤의 검색은 다음 날 새벽에 나옵니다.
- 확정 자료가 필요한 배치와 [Hive 등록](HIVE_CATALOG.md)은 `/user/tmi-spark/today`를 읽지 않습니다.

## 지표 해석

최초 검색의 결과가 있는지를 기준으로 나눕니다. 회원·검색어별 1분 제한은 적용하지 않습니다. 기간별 비율은 아래 열을 각각 합산한 뒤 나눕니다. 분모가 0이면 비율은 NULL입니다.

| 지표 | 분자 | 분모 |
| --- | --- | --- |
| 무결과율 | `zero_results` 최초 결과 0건 | `searches` 정상 검색 |
| 클릭률 | `clicked_searches` 최초 결과가 있고 10분 안에 한 번 이상 클릭한 검색 | `searches - zero_results` |
| 검색 후 반응률 | `reacted_searches` 위 검색 중 클릭 후 30분 안에 같은 글에 반응한 검색 | `clicked_searches` |

- `clicks`는 유효 클릭 횟수 합계입니다. 한 검색에서 두 번 눌러도 클릭한 검색은 한 건입니다. 최초 결과가 없어 탭을 바꾼 뒤 누른 경우도 횟수에는 포함하지만 클릭률·반응률 계산에서 제외합니다.
- 검색 10건, 무결과 2건, 클릭 5회, 클릭한 검색 4건, 반응한 검색 1건이면 각각 20%, 50%, 25%입니다.
- 같은 시간·검색어에 관찰이 끝나지 않은 검색이 하나라도 있으면 `is_provisional=1`입니다. 자정 직전 검색은 다음 날 Gold 재계산 후 확정할 수 있습니다. `computed_at`은 UTC 계산 시각입니다.
- 품질 행이 없으면 수치를 추정하지 않습니다. 기준 검색량과 연결할 때는 두 키로 왼쪽 조인하고 누락을 0으로 채우지 않습니다. 분모가 양수인 확정 행의 분자 0은 실제 0%입니다.

## 검증과 복구

대상일 `search_daily` 마지막 실행이 성공하고 Gold에 `_SUCCESS`가 있어야 합니다. 실행 이력과 Gold가 모두 0건이고 기존 품질 행도 없을 때만 정상 0건으로 기록합니다. 입력이 실행 이력의 검색 수와 다르거나 중복·날짜 오류·분자와 분모의 모순이 있으면 저장하지 않습니다. 잠정 행이 포함된 날짜는 기존 확정 키가 모두 확정 상태로 남아야 합니다. 하루 삭제와 재삽입은 하나의 트랜잭션으로 묶습니다. 실패 시 기존 결과가 남으므로 `pipeline_runs`와 계산 시각을 함께 확인합니다.

운영 대조 시 한국 시간 하루를 UTC 반개방 구간으로 바꿉니다. 예를 들어 2026-12-28은 UTC 2026-12-27 15시부터 다음 15시 직전입니다. 같은 날짜의 Gold를 `date_trunc('hour', searched_at), keyword_id`로 묶어 다음 결과와 비교합니다. 차이가 나면 Gold 갱신 이후 재실행 여부, 누락된 키, 관찰 상태를 확인합니다.

```sql
SELECT bucket_start, keyword_id, searches, zero_results, clicks,
       clicked_searches, reacted_searches, is_provisional
FROM tmi_admin.search_quality_hourly
WHERE bucket_start >= '2026-12-27 15:00:00' AND bucket_start < '2026-12-28 15:00:00'
ORDER BY bucket_start, keyword_id;
```

로컬에서는 Python 3.12, Java 17, PySpark 3.5.8과 백엔드 테스트 환경에서 임시 Parquet·SQLite로 확인합니다.

```bash
PYSPARK_SUBMIT_ARGS="--master local[2] --conf spark.ui.enabled=false pyspark-shell" \
  python -m pytest tests/backend/tests/events/test_search_quality_hourly.py
```

## 검색 품질 경고와 복구 (#466)

품질 게시 전에 Gold 입력 건수, 중복 번호, 사전 참조, 분자와 분모를 확인합니다. Spark에 [품질 검사](LAKE_DAILY.md) 기록 권한과 `tmi.search_keywords.id` 조회 권한이 필요합니다. 검사가 실패하면 기존 자료는 유지하고 검색어·회원·검색 번호 없이 오류 건수만 저장합니다. 새 결과와 통과 기록은 같은 트랜잭션에서 저장합니다. #471의 Grafana 검색 품질 패널에서 날짜별 과거 실패와 최근 결과를 비교합니다.

분석가와 관리자의 `GET /api/admin/keywords` 응답에 아래 항목이 추가됩니다.

- `quality_checks`는 미실행 unchecked, 일부만 검사 partial, 통과 pass, 실패 fail, 확인 불가 error를 구분합니다.
- `quality_warning`은 실패가 없으면 null입니다. 실패 시 대표 check_id, since와 affected 배열에 한국 날짜, 검사 번호, 검사 시각(UTC), 영향 지표를 제공합니다. 같은 날짜와 검사 번호에서 가장 최근 id만 판정합니다.
- 검색어 참조 DQ-R05와 집계 대조 DQ-S13은 검색량·품질, #449의 DQ-U08·C08 및 #450의 DQ-U09·C09·R07·S14는 품질에만 적용합니다. 비교 기간에는 검색량 관련 검사만 반영합니다. 여러 서비스의 값을 합치는 DQ-U03과 DQ-S08은 검색 단독 실패를 구분할 수 없어 관제 화면에서만 보여 줍니다.
