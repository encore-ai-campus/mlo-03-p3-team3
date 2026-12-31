# 안전 관제 일 배치

기존 `lake_daily`가 Kafka의 `tmi.activity.recorded.v1`과 `tmi.ops.recorded.v1` 등을 받아 `raw/events`와 `clean/post_exposures`, `clean/safety_events`를 만듭니다. 신고·조치·이의제기 이벤트에는 사건 번호가 없습니다. 대상 번호만으로 여러 사건을 합치지 않도록 DB의 사건 연결을 사용합니다. 기존 스트리밍과 Kafka 구독은 유지합니다.

| 단계 | 출력 | 기준 |
| --- | --- | --- |
| 브론즈 | `raw/db_moderation_incidents`, `raw/db_reports`, `raw/db_appeals` | 동일 트랜잭션에서 필요한 열만 읽습니다. 사건에는 정책, 글·댓글 작성자, 최초 원조치 번호와 시각을 붙입니다. 별도 조치 사본은 만들지 않습니다. |
| 실버 | `clean/safety_cases_db` | Bronze의 후보 열 가운데 우선순위가 높은 이름을 표준 열로 맞춘 뒤, 사건 번호별 신고 수, 고유 신고자 수, 최초 신고 사유와 시각, 원조치에 연결된 이의제기 상태와 시각을 붙입니다. 신고자 번호는 결과에 남기지 않습니다. |
| 골드 | `mart/fact_safety_case` | 한국 시간 탐지일별 사건 한 행입니다. 글에 한해 보관 중인 노출에서 최초 조치와 전날 마감 중 이른 시각 미만의 고유 이벤트와 회원을 셉니다. |
| 관리자 | `tmi_admin.incident_summary` | 탐지일의 한국 자정을 UTC로 저장합니다. 규칙과 심각도별 사건 수, 적중 합계, 조치·유지, 기각·번복을 집계합니다. 정책 없는 사건은 팩트에만 남고 심각도 누락은 `unknown`입니다. |

## 실행과 재실행

배치 서버에서 기존 Spark 환경 변수 `ANALYTICS_DATABASE_URL`, `LAKE_DIR`와 DB 읽기 권한, `pipeline_runs`와 `incident_summary` 쓰기 권한이 필요합니다. 타이머는 한국 시간 06시 50분입니다. `lake_daily` 완료 후 배치 디렉터리에서 실행합니다.

```bash
bash run_batch.sh safety_daily
```

- 브론즈 날짜는 어제이며 실제 DB 상태는 `captured_at` 시점입니다. 오늘 탐지한 사건은 다음 배치에 들어갑니다. 완성한 세 사본은 당일 재실행에서 재사용합니다. 과거 DB 상태를 재현하는 날짜 인수는 지원하지 않습니다.
- 브론즈 30일, 실버 180일, 골드 365일을 보존합니다. 최초 실행 시 실버 보존 범위 이전의 노출은 복원할 수 없습니다. 조치 후 지연 도착 허용 기간이 지나면 기존 집계를 유지하고 변경된 이의제기 결과는 반영합니다.
- 사건이 비었거나 번호가 중복되거나 노출 실버의 마지막 날 또는 중간 날짜가 빠지면 요약 갱신을 중단합니다. 날짜별 팩트가 완성된 뒤 365일 범위 요약을 한 트랜잭션에서 교체합니다. HDFS와 DB 사이에 분산 트랜잭션은 없어 실패 시 같은 날 다시 실행합니다.
- Silver는 `safety_daily.py`의 `SILVER_CANDIDATES`에서 열 후보를 순서대로 찾습니다. `id`/`incident_id`, `report_id`/`id`, `moderation_incident_id`/`incident_id`, `user_id`/`reporter_id`, `reason`/`reason_code`, `appeal_status`/`status` 같은 구형·표준 이름을 표준 열로 바꿉니다. 필수 사건 키·상태·탐지 시각·적중 수가 없으면 잘못된 Silver를 쓰지 않고 즉시 실패합니다.
- 검증은 저장소 루트에서 `python -m pytest tests/backend/tests/events/test_safety_daily.py tests/backend/tests/admin/test_console_appeals.py`로 합니다. Spark 검증에는 로컬 PySpark와 Java가 필요합니다.
