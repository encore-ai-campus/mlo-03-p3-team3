# 하루 트렌드 (Spark)

[trend_daily.py](trend_daily.py)는 하루에 한 번 도는 Spark 배치입니다. 어제 공개된 글의 태그와 검색어를 세어 무엇이 늘었는지 남깁니다. 규칙은 [기획서](../../docs/planning/tmi-service-spec.md) §4.6과 §4.13을 따릅니다.

| 표 | 값 |
| --- | --- |
| `trend_keywords_hourly` | 태그(`content`)와 검색어(`search`)별 하루 건수, 고유 회원 수, 증가율, 점수. `bucket_start`는 그날 한국 시간 0시입니다. |
| `trend_cooccurrence_daily` | 같은 글에 3번 이상 함께 달린 태그 |

**이 값을 읽는 화면은 아직 없습니다.** `trend_topics`는 운영자가 심사하는 화면과 저장할 곳이 정해지지 않아 채우지 않습니다.

## 세는 기준

- **글은 태그만 봅니다.** 제목과 본문에서 말을 뽑으려면 형태소 분석기가 필요합니다. 본문에 쓴 `#태그`는 글을 저장할 때 태그가 되므로 함께 셉니다.
- 계산할 때 공개된 글만 셉니다. 그 뒤에 숨기거나 지운 글은 빠집니다.
- 같은 회원이 같은 말을 1분 안에 다시 검색하면 한 번입니다. 운영자가 뺀 검색어(`rejected`, `excluded`)는 넣지 않습니다.
- **작성자나 검색한 회원이 5명보다 적은 말은 저장하지 않습니다.** 전화번호처럼 숫자가 7자리 넘게 이어지는 말, 이메일, 주소도 버립니다. 개인 이름은 가려내지 못하므로, 회원에게 보여 주려면 심사를 거쳐야 합니다.
- `growth_rate`는 전날보다 늘어난 비율입니다. 0.5는 50% 증가입니다. 전날이 10건보다 적으면 비워 둡니다.
- `tfidf_score`는 건수에 드문 정도를 곱한 값입니다. 앞의 4일에도 매일 나온 말은 건수 그대로이고, 처음 나온 말은 2.6배입니다.
- `pmi`는 0보다 크면 우연보다 자주 함께 달린 태그입니다.
- 시뮬레이터 이벤트의 검색은 뺍니다.

## 켜기

준비와 설치는 [클러스터에서 돌리기](../../infra/spark/README.md#클러스터yarn에서-돌리기)를 따릅니다. 이 작업에는 아래가 더 필요합니다.

1. 다른 Spark 작업과 같은 DB 계정에 권한을 더합니다.

   ```sql
   GRANT SELECT (id, normalized, review_status) ON tmi.search_keywords TO 'tmi_spark'@'<VM IP>';
   GRANT SELECT, INSERT, DELETE ON tmi_admin.trend_keywords_hourly TO 'tmi_spark'@'<VM IP>';
   GRANT SELECT, INSERT, DELETE ON tmi_admin.trend_cooccurrence_daily TO 'tmi_spark'@'<VM IP>';
   GRANT SELECT, INSERT, UPDATE ON tmi_admin.pipeline_runs TO 'tmi_spark'@'<VM IP>';
   ```

2. Kafka 계정에 `tmi.posts.changed.v1`, `tmi.activity.recorded.v1`의 읽기와 `tmi-spark-trend` 그룹의 읽기 권한을 더합니다.

실행 기록은 `tmi_admin.pipeline_runs`에 `trend_daily`로 남습니다. [지난 날짜를 다시 계산](../../infra/spark/README.md#준비)할 수 있지만, 며칠 지나면 비교할 앞의 날이 Kafka에서 지워져 증가율과 점수가 달라집니다. 건수와 회원 수는 그 뒤에 숨기거나 지운 글만큼만 줄어듭니다.
