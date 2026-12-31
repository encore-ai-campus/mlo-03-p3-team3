# 작성자 주간 성장 (Spark)

[creator_weekly.py](creator_weekly.py)는 [요청서 6](../../docs/planning/data-requests/06-creator-growth.md)의 작성자 주간 지표를 만드는 배치입니다. 설계는 [creator-growth-pipeline.md](../../docs/design/creator-growth-pipeline.md)에 있습니다.

| 저장하는 곳 | 한 행 | 폴더 날짜 | 보존 |
| --- | --- | --- | --- |
| `/raw/db_moderation_actions` | `tmi_admin.moderation_actions`의 조치 한 건. `id`, `action_type`, `target_type`, `target_id`, `created_at` | 조치한 날(한국 시간) | 30일 |
| `/mart/fact_creator_week` | 글을 썼거나 활동을 받았거나 팔로워가 바뀐 회원 한 명의 한 주 | 그 주의 월요일(한국 시간) | 365일 |

- 조치는 추가만 되고 고치지 않습니다(되돌리기도 새 행). 그래서 지난 날도 같은 값으로 다시 뜰 수 있고, [광고 거래 사본](AD_MART.md)처럼 날짜별로 그날 만든 행만 담습니다.
- 실행마다 마지막 날을 포함한 7일 중 아직 없는 날을 뜹니다. 다 뜬 날은 바꾸지 않습니다. 작업이 일주일 넘게 멈췄다면 `--date`로 지난 날을 다시 돌립니다.
- 사유 문장(`reason`), 운영자, 멱등 키, 만료 시각은 읽지 않습니다. 정지가 풀렸는지는 `clean.users`의 상태와 만료 시각으로 봅니다.
- 이 표는 이 작업만 씁니다. [요청서 3](../../docs/planning/data-requests/03-safety-review.md)의 안전 관제도 이 표를 읽습니다.

## 한 주를 작성자에게 붙이기 (`week()`, Phase 3)

`week(spark, lake, monday)`는 월~일 한 주의 작성자별 수(`dt`=월요일, `author_id`, 4.1의 횟수 열, `follower_count`, `lost_follower_count`, `is_suspended`, `is_virtual`)와 품질 기록을 줍니다. 새 표를 만들지 않고 아래를 읽기만 합니다.

| 읽는 것 | 쓰는 곳 |
| --- | --- |
| `clean.posts`의 가장 최근 사본(그 주 일요일 이후) | 글 → 작성자, 광고 글(`post_status = 'ad'`). 작성자는 바뀌지 않고 지운 글도 남음 |
| `clean.post_exposures`, `post_views`, `video_watches`, `reactions`, `comment_changes` 7일 | 노출·열람(작성자 붙이기와 DQ-CR03). 동영상은 비율만 잼 |
| `mart.received()` | 받은 좋아요·북마크·댓글·새 팔로워(요청서 5와 같은 함수) |
| `clean.follows` 그 주 일요일과 지난 일요일 사본 | 주말 팔로워 수, 잃은 팔로워 = 지난주 + 새 팔로워 − 이번 주. 지난 사본이 없으면 NULL |
| `clean.post_changes` 7일 | 쓴 글(`post.created`), 숨긴 글(`post.hidden`, 고유 글) |
| `raw.db_moderation_actions` 7일, `clean.comment_changes` 180일 | 경고·숨김·정지를 회원·글·댓글의 작성자에게 붙임 |
| `clean.users` 일요일 사본(**꼭 있어야 함**) | 운영자 제외, `is_virtual`(명단이 늦은 날 NULL), `is_suspended`(만료 시각 권한 전 NULL). 없으면 운영자를 거를 수 없어 그 주를 멈춤 |

- 빼는 이유는 앞의 것부터 하나만 붙습니다: 작성자를 못 찾음 → 비회원 → 피드가 아닌 노출(`post_detail`) → 광고 글 → 운영자 → 자기 글. 품질 기록 `acts`와 `received`에 이유별 수가 있습니다.
- 가상 회원은 거르지 않습니다. 시험 회원(`fake()`)은 `acts()`와 같게 처음부터 뺍니다.
- 원천 하나라도 그 주의 날이 비면 `ValueError`로 멈춥니다. 회원 사본도 마찬가지입니다.
- `monday`가 월요일이 아니면 `ValueError`입니다. 다른 요일부터 7일을 읽으면 두 달력 주가 섞여 같은 (`dt`, `author_id`)가 생깁니다.
- `is_suspended`는 일요일 24:00(한국 시간)에 유효한 정지인지입니다. `status = 'suspended'`인 회원의 `suspended_until` 값이 NULL이거나 마감보다 뒤면 true입니다. 옛 사본에 열 자체가 없으면 정지 상태 회원은 NULL(판정 못 함)입니다. 사본 시각(월요일 새벽)까지 사이에 걸리거나 풀린 정지는 구분하지 못합니다.
- `DQ-CR02`: 붙이기 전 활동 수가 같은 주 `acts()`와 같음. `DQ-CR03`: 작성자를 못 찾은 활동 비율 ≤ 1%.

## 주간 Gold 저장 (Phase 4)

- 월요일 06:30에 제재 사본을 먼저 뜬 뒤 전전 주를 확정하고 직전 주를 잠정으로 쓴다. 월요일 이외에는 제재 사본만 뜬다. `--date`는 마감일이므로 일요일을 주면 두 주를 재처리한다.
- 일별 중요 검사, 마지막 수신일 `raw.events`의 완료 표시, 마감 뒤 시작한 해당 수신일의 최신 `lake_daily` 실행을 확인한다. 확정 주가 멈추면 그 주를 참조하는 잠정 주도 기존 게시본을 유지한다. 과거 일요일 정정은 이미 게시한 후속 주를 달력 순서로 다시 계산한다. 원천 보존 기간이 지난 주는 남아 있는 게시본을 계속 사용한다.
- 광고 글과 그 댓글을 대상으로 한 제재와 회원이 아닌 계정의 수신 활동을 제외한다. 댓글 작성자는 확인되지만 부모 글이 사본에 없을 때는 자체 귀속을 보존하며 광고 여부는 알 수 없다. 직전 확정 주와 최근 확정 이력으로 반응률 변화·연속 상승·꾸준함을 계산한다. [데이터 사전](../../docs/data/gold-dictionary.md#martfact_creator_week)

### Gold 완료 정보

주별 최신 결과는 `creator_publication.publication(lake, monday)`로 찾고, 반환한 완료 정보를 `read_published(lake, manifest)` 또는 Phase 5에 전달한다. 완료 정보가 없으면 미게시 주다. 주 라벨 `dt`와 `is_final`은 작성자마다 같으며, 0행 주의 확정 여부는 문서의 `is_final`에 남는다.

각 게시본은 `dt=<월요일>/_generations/<publication_id>/`에 `data/`의 Parquet·`_SUCCESS`와 `_publication.json`을 함께 둔다. 쓰는 동안에는 같은 파일시스템의 임시 경로에서 행 수·키·합계·NULL·정규화한 행 지문을 대조한다. 완료한 디렉터리를 번호 경로로 한 번에 이름을 바꾼다. 독자는 번호 하나를 고정해 읽으므로 재게시 중에도 직전 게시본을 사용할 수 있다. 중단된 임시 폴더는 게시 번호 탐색 대상에서 빠진다.

완료 정보에는 `week_start`, `publication_id`, `is_final`, `metric_version`, `computed_at`(UTC), `cutoff_utc`, `receive_through_utc`, `partition`, `row_count`, `source_versions`, `source_fingerprint`, `contents`, `checks`, `quality_warning`가 있다. 소스 버전은 원천 파일 식별 정보, 최근 일별 실행과 검사 ID, 확정 주 지문을 담는다. `contents`에는 행의 정규화 지문, 주요 합계와 NULL 건수가 있고 `activity`에는 원시 활동의 제외 분류와 좋아요·북마크 중복 제거 수가 있다. 소스와 데이터 지문이 같은 재실행은 기존 번호와 계산 시각을 유지한다.

`DQ-CR03`과 `DQ-CR04`의 경고는 해당 게시본에 저장한다. 기존 MariaDB 품질 표는 Gold 게시 후 그 결과를 반영한다. SQL 기록이 실패한 경우 같은 번호를 유지한 채 재시도로 품질 표를 다시 동기화할 수 있다. [품질 기준](../../docs/design/creator-growth-pipeline.md#43-작성자-주간-품질-검사)

## 관리자 제공 표에 게시 (Phase 5)

[creator_weekly_serving.py](creator_weekly_serving.py)는 `run_day`가 주마다 Gold를 쓴 직후 그 주의 완료 정보를 받아 `tmi_admin.creator_weekly`와 `creator_weekly_publications`에 넣습니다. 설계는 [Phase 5 제공 표](../../docs/design/creator-growth-admin-serving.md#3-게시-재처리와-심사-연결)입니다.

- 받는 조건: 월요일 주, 완료 7일(`clean/events`)과 마지막 수신일의 `raw/events`, 일요일 `clean/users` 사본, 7일·수신일의 `lake_daily` 중요 검사(DQ-U03·C03·C04) 번호, UTC 계산 시각이 수신 마감 뒤, 확정 주는 일요일 + 7일까지 수신, CR01~04 결과가 모두 있고 CR01·02 통과. 하나라도 어긋나면 그 주를 멈추고 이전 게시를 그대로 둡니다.
- 쓰기 전에 Gold 행을 작성자 순으로 읽어 행 수·합계·NULL 수·행 지문·`source_fingerprint`를 완료 정보와 대조합니다. 범위를 넘는 횟수(JavaScript 안전 정수), 소수 4자리를 넘는 비율, 노출 100 미만인데 반응률이 있는 행은 잘라 넣지 않고 멈춥니다. `follower_net`은 여기서 `received_follow_count - lost_follower_count`로 만듭니다.
- 한 주가 한 트랜잭션입니다. 게시 상태 행을 잠그고 주 전체 DELETE → 1,000행씩 INSERT → MariaDB 행 지문 대조 → `dq_check_runs`·게시 상태 순으로 쓰고 커밋합니다. `aggregation_freshness`에는 쓰지 않습니다. 관리자 상단 바가 그 표의 모든 행 중 가장 큰 지연으로 상태를 정하므로 주 단위 행이 있으면 화면 전체가 늘 '지연'으로 보입니다(v0.29.0 슬롯도 같음). 주의 계산·게시 시각은 `creator_weekly_publications`에 있습니다. 같은 번호와 같은 지문은 아무것도 바꾸지 않고 0을 돌려주며, 같은 번호에 다른 지문, 낮은 번호, 확정 → 잠정은 거부합니다.
- Gold가 바뀌지 않은 주도 매번 다시 넘깁니다. MariaDB 쓰기만 실패했다면 다음 실행에서 Gold 번호를 그대로 두고 그 주만 채웁니다. 실패는 `pipeline_runs`의 `creator_weekly_serving`에 남습니다.
- DQ-CR03·04 경고는 `quality_warning`에 `{check_id, severity, status}` 목록으로 남고 화면에 함께 보입니다.
- 주 종료 뒤 365일이 지난 주는 지표와 게시 상태를 함께 지웁니다. 심사와 감사 기록은 지우지 않습니다(730일, 승인된 보존 작업).

## 마감 전 잠정 주 미리 보기 (`--preview-week-end`, 손 실행 전용)

정기 실행(옵션 없음, `--date`)은 그대로 일요일 마감 주만 게시합니다. 타이머와 `run_batch.sh`의 날짜 범위 실행에는 이 옵션을 넣지 않습니다. 원천이 아직 한 달력 주를 채우지 못했을 때 화면을 미리 보려고 손으로 한 번 실행합니다.

```bash
bash run_batch.sh creator_weekly --preview-week-end 2026-12-31
```

- 그날까지 7일(예: 12-25~12-31)을 **그날이 든 달력 주의 월요일**(`dt`·`week_start`=12-28)로 셉니다. DB의 월요일 검사(`WEEKDAY(week_start)=0`)와 게시 번호·지문·롤백 규칙은 정기 주와 같습니다. `is_final`은 늘 `false`입니다.
- 정기 경로와 다른 점(옵션 경로에서만): 일요일 대신 **마감일**의 `clean.users`·`clean.follows`·`clean.posts`(마감일 이후) 사본을 씁니다. 지난주 팔로우 사본을 읽지 않아 `lost_follower_count`·`follower_net`은 NULL입니다. 이전 확정 주와 비교하지 않아 `engagement_change_ratio`는 NULL, `engagement_up_streak_weeks`는 0, `history_week_count`는 1입니다. 7일이 두 달력 주에 걸치므로 받은 좋아요·북마크는 7일 전체에서 (회원, 글) 쌍을 한 번 셉니다.
- 완화하지 않은 조건: 필수 7일의 clean 표·조치 사본, 마감일 회원 사본, 마감일 `raw/events`·`clean/events`, 마감 뒤 시작한 마감일 `lake_daily` 성공과 7일의 중요 검사, DQ-CR01·02 통과. 하나라도 없으면 멈추고 기존 게시를 그대로 둡니다.
- 조치 사본을 뜨거나 지우지 않고, 다른 주를 다시 계산하지 않으며, 보존 기간 정리도 하지 않습니다. 그 주에 정기 게시본이 이미 있으면 덮지 않습니다. 같은 원천으로 다시 돌리면 게시 번호가 그대로입니다.
- 마감일은 완료 정보 `source_versions.preview_week_end`에 남아 지문에 들어갑니다. 게시 단계는 이 값으로 7일과 회원 사본의 날을 확인합니다. 실행 기록은 `pipeline_runs`의 `creator_weekly_preview`(마감일)와 `creator_weekly_serving`(월요일)입니다.
- 나중 정기 실행: 그 주가 확정 대상이 되는 다음다음 월요일(12-28 주는 1월 11일) 실행이 더 높은 번호의 확정본으로 Gold와 MariaDB를 바꿉니다. 미리 보기 게시본은 잠정이라 다른 주의 이력(반응률 변화·꾸준함)에 쓰이지 않습니다.

되돌리기는 MariaDB와 HDFS를 **함께** 지웁니다. 한쪽만 지우면 다음 게시에서 같은 번호에 다른 지문이 되어 멈춥니다. 정기 게시본(번호가 더 높고 `preview_week_end`가 없는 완료 정보)이 생긴 뒤에는 지우지 않습니다. 잠정 주는 심사할 수 없어 `creator_reviews`에 행이 없습니다.

```sql
START TRANSACTION;
SELECT publication_id, is_final, source_fingerprint FROM tmi_admin.creator_weekly_publications
 WHERE week_start = '2026-12-28' FOR UPDATE;  -- is_final = 0, 번호·지문이 미리 보기 실행과 같은지 확인
DELETE FROM tmi_admin.creator_weekly WHERE week_start = '2026-12-28';
DELETE FROM tmi_admin.creator_weekly_publications WHERE week_start = '2026-12-28' AND is_final = 0;
DELETE FROM tmi_admin.dq_check_runs WHERE partition_dt = '2026-12-28'
   AND check_id IN ('DQ-CR01', 'DQ-CR02', 'DQ-CR03', 'DQ-CR04');
COMMIT;
-- 선택. 실행 이력은 남겨도 됩니다.
DELETE FROM tmi_admin.pipeline_runs WHERE (job = 'creator_weekly_preview' AND partition_dt = '2026-12-31')
   OR (job = 'creator_weekly_serving' AND partition_dt = '2026-12-28');
```

```bash
export HADOOP_CONF_DIR=/etc/hadoop
hdfs dfs -ls hdfs:///mart/fact_creator_week/dt=2026-12-28/_generations
hdfs dfs -cat 'hdfs:///mart/fact_creator_week/dt=2026-12-28/_generations/*/_publication.json' | grep -o '"preview_week_end":"[^"]*"'  # 모든 번호가 미리 보기인지
hdfs dfs -rm -r hdfs:///mart/fact_creator_week/dt=2026-12-28
```

## 받은 반응 공용 함수 (`mart.received`)

`fact_member_day`(요청서 5)와 `fact_creator_week`가 함께 씁니다(표 규칙 T7).

```python
received(lake, days, posts, grain="day", rows=None)
# → dt, user_id, received_like_count, received_bookmark_count,
#   received_comment_count, received_follow_count
received_rows(lake, days, posts)
# → kind, user_id, actor_id, post_id, occurred_at, dt, is_self (품질 기록용)
```

- `posts`는 `post_id`, `author_id`가 있는 표(`clean.posts`). `grain`은 `"day"`(dt = 그날)나 `"week"`(dt = 그 주 월요일).
- 끈 것(`removed`)과 처음 옮긴 댓글(`captured`)은 세지 않습니다(`ACTS`와 같은 조건). 좋아요·북마크는 `grain` 기간 안의 (회원, 글) 쌍마다 한 번, 댓글과 새 팔로워는 이벤트마다 셉니다.
- 자기 글에 한 좋아요·북마크·댓글은 뺍니다. 광고 글과 운영자는 거르지 않으므로 부르는 쪽이 정합니다.

[요청서 5 일별 배치](MEMBER_RETENTION.md)는 그날의 `clean.posts`와 `mart.received()`를 사용합니다. `fact_member_day`에 받은 북마크를 BIGINT로 기록하고 반응이 없는 회원은 0으로 채웁니다. `clean.users`에는 일요일을 포함한 일별 사본과 NULL을 허용하는 `suspended_until`이 들어갑니다. 이전한 옛 사본에서 열이 아예 없을 때는 정지 상태 회원을 미확정으로 표시합니다.

GRW-D2는 "받은 합계 = `reactions`·`comment_changes` 합계"가 아니라 **자기 반응을 먼저 뺀 뒤 센 값**과 비교합니다. 좋아요를 예로 들면(북마크도 같음, 댓글·팔로우는 고유 쌍 대신 건수):

```sql
SELECT count(DISTINCT r.user_id, r.post_id)
FROM reactions r JOIN posts p USING (post_id)   -- 그날 clean.reactions, clean.posts
WHERE r.is_added AND r.reaction_type = 'like' AND r.user_id != p.author_id
```

= 그날 `fact_member_day.received_like_count`의 합. "고유 쌍 − 자기 반응 행"은 쓰지 않습니다. 자기 좋아요를 여러 번 켠 날 모자라거나 0이 됩니다(`test_the_grw_d2_check_removes_self_rows_before_counting_pairs`). 로컬 한 주에서 지금 `RECEIVED`와의 차이는 자기 댓글뿐이었습니다(209건, [Phase 3 기록](../../docs/design/creator-growth-phase3-record.md)).

## 켜기

매일 06:30(한국 시간)에 [tmi-spark-batch@creator_weekly.timer](../../infra/systemd/tmi-spark-batch@creator_weekly.timer)가 실행합니다(담당자 승인, 2026-12-30). `feed_daily`(06:20) 뒤, `feed_ranking`(월요일 06:40) 앞이고, 배치는 한 번에 하나만 돌아 앞의 것이 늦으면 기다립니다. 월요일에는 `lake_daily`(05:20), `db_daily`(05:50), 요청서 5의 회원 사본이 준비되어야 합니다.

1. Spark 작업의 DB 계정에 읽기 권한을 더합니다. 사유 문장은 열 단위로 막습니다. 실행 기록(`pipeline_runs`) 권한은 다른 Spark 작업과 같습니다.

   ```sql
   GRANT SELECT (id, action_type, target_type, target_id, created_at) ON tmi_admin.moderation_actions TO 'tmi_spark'@'<VM IP>';
   ```

   관리자 제공 표 게시에는 아래 권한이 더 필요합니다. `dq_checks`·`dq_check_runs`·`pipeline_runs`는 `lake_daily`와 같습니다. 운영 적용은 별도 승인 뒤 합니다.

   ```sql
   GRANT SELECT, INSERT, UPDATE, DELETE ON tmi_admin.creator_weekly_publications TO 'tmi_spark'@'<VM IP>';
   GRANT SELECT, INSERT, DELETE ON tmi_admin.creator_weekly TO 'tmi_spark'@'<VM IP>';
   ```

2. [배포](../../infra/spark/README.md#배포)하면 `install_spark.sh`의 `batches`에 있어 06:30에 예약됩니다. 권한이 없으면 이 작업만 실패하고 다른 작업에는 영향이 없습니다.

## 시험

```bash
cd tests/backend && python -m pytest tests/events/test_creator_weekly.py
```

사본을 뜨는 시험과 `week()`·`received()` 시험은 pyspark와 Java가 있을 때만 돕니다. Gold의 저장·롤링·품질 시험은 `tests/events/test_creator_weekly_gold.py`에 있습니다. `--preview-week-end`는 `tests/events/test_creator_weekly_preview.py`(옵션 분기·게시 검증, pyspark가 있으면 7일 집계, 격리 MariaDB가 있으면 월요일 키 게시와 확정본 교체)에 있습니다. 관리자 제공 표 게시는 `tests/events/test_creator_weekly_serving.py`(완료 정보 검증, 격리 MariaDB가 있으면 주 교체·동시 게시·심사 경합)와 `tests/events/test_creator_weekly_serving_gold.py`(pyspark와 격리 MariaDB가 모두 있을 때, 실제 Gold 게시본 → MariaDB, 재실행·확정 승격·실패 뒤 채우기)에 있습니다. 격리 MariaDB는 `CREATOR_TEST_ADMIN_URL`(`tmi`, 소유 계정)과 `CREATOR_TEST_LOADER_URL`(`tmi_admin`, [게시 계정 권한](../../infra/local/creator-weekly-grants.sql))로 넘기며 `127.0.0.1`만 받습니다. [Phase 4 측정과 재현](../../docs/design/creator-growth-phase4-record.md)
