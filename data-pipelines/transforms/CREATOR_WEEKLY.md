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
| `clean.users` 일요일 사본(**꼭 있어야 함**) | 운영자 제외, `is_virtual`, `is_suspended`. 없으면 운영자를 거를 수 없어 그 주를 멈춤 |

- 빼는 이유는 앞의 것부터 하나만 붙습니다: 작성자를 못 찾음 → 비회원 → 피드가 아닌 노출(`post_detail`) → 광고 글 → 운영자 → 자기 글. 품질 기록 `acts`와 `received`에 이유별 수가 있습니다.
- 가상 회원은 거르지 않습니다. 시험 회원(`fake()`)은 `acts()`와 같게 처음부터 뺍니다.
- 원천 하나라도 그 주의 날이 비면 `ValueError`로 멈춥니다. 회원 사본도 마찬가지입니다.
- `monday`가 월요일이 아니면 `ValueError`입니다. 다른 요일부터 7일을 읽으면 두 달력 주가 섞여 같은 (`dt`, `author_id`)가 생깁니다.
- `is_suspended`는 일요일 24:00(한국 시간)에 유효한 정지인지입니다. 앱과 같게 `status = 'suspended'`이고 `suspended_until`이 없거나 그 뒤일 때 true입니다. 정지가 끝나도 `status`는 `suspended`로 남으므로, **지금 회원 사본처럼 `suspended_until` 열이 없으면 정지 상태 회원은 NULL(판정 못 함)** 입니다. 요청서 5에 그 열을 맨 뒤에 NULL 허용으로 더해 달라고 요청할 예정입니다(T 규칙의 열 추가). 사본 시각(월요일 새벽)까지 사이에 걸리거나 풀린 정지는 구분하지 못합니다.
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

**요청서 5로 옮기는 방법(요청서 5 담당이 함. 이 PR은 `member_retention.py`와 데이터 사전을 고치지 않음).** 세 가지를 같은 PR에서 바꿉니다.

1. `build()`에서 `spark.sql(RECEIVED).createOrReplaceTempView("received")`를 아래로 바꾸고, `snapshot()`의 `tmi.posts` 조회(`authors` 뷰)를 지웁니다.

   ```python
   from mart import received
   posts = lake.read("clean/posts", [day])
   received(lake, [day], posts).drop("dt").createOrReplaceTempView("received")
   ```

2. `build()`의 `counts` 최종 SELECT에 `received_bookmark_count`를 더합니다. **뷰만 바꾸면 북마크는 저장되지 않습니다.** 기존 세 열의 이름과 타입(BIGINT)은 같고, `_count`로 끝나므로 지금의 `fillna(0)`가 반응 없는 회원을 0으로 채웁니다.
3. [데이터 사전](../../docs/data/gold-dictionary.md#martfact_member_day)의 `fact_member_day` 받은 열에 `received_bookmark_count`를 더합니다.

`test_creator_weekly.py`의 `TestReceived::test_it_drops_into_fact_member_day_with_bigint_columns_and_zeros`가 같은 결합(회원 전체 LEFT JOIN, `fillna(0)`)으로 열·타입·0을 확인합니다.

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

2. [배포](../../infra/spark/README.md#배포)하면 `install_spark.sh`의 `batches`에 있어 06:30에 예약됩니다. 권한이 없으면 이 작업만 실패하고 다른 작업에는 영향이 없습니다.

## 시험

```bash
cd tests/backend && python -m pytest tests/events/test_creator_weekly.py
```

사본을 뜨는 시험과 `week()`·`received()` 시험은 pyspark와 Java가 있을 때만 돕니다. Gold의 저장·롤링·품질 시험은 `tests/events/test_creator_weekly_gold.py`에 있습니다. [Phase 4 측정과 재현](../../docs/design/creator-growth-phase4-record.md)
