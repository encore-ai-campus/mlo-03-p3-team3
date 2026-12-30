# Phase 3 / 작성자 붙이기, 제외 규칙, 받은 반응 공용 함수

- ID: TMI-CRG-P3-001 · 작성일 2026-12-30 · 상태: implemented(로컬 검증)
- 관련: 이슈 #510, [설계](creator-growth-pipeline.md), [Phase 2 기록](creator-growth-phase2-record.md), [CREATOR_WEEKLY.md](../../data-pipelines/transforms/CREATOR_WEEKLY.md), [표 규칙](../data/table-rules.md), #430(요청서 5 합의), #429(요청서 1)
- 대상 환경: **local**. 운영 서버·DB·Kafka·HDFS·Jenkins에 접속하지 않음. GRANT, 스키마, 이벤트 버전, 예약은 바꾸지 않음
- 기준: `origin/develop` 8836eb2
- 표기: **[사실]** 코드·로컬 측정으로 확인함, **[가정]** 확인하지 않음, **[합성]** 측정을 위해 만든 값

## 1. 배경과 문제

- 반응·노출·열람 이벤트에는 작성자가 없음. 작성자에게 붙여야 주간 지표를 셀 수 있음(설계 3장 B안).
- 자기 반응·광고 글·운영자를 빼는 규칙(담당자 결정)을 코드로 옮기고, 뺀 수를 품질 기록으로 남겨야 함.
- 받은 좋아요·댓글·팔로워를 요청서 5와 따로 세면 두 표의 값이 어긋남(T7). 2026-12-30 담당자 합의로 **이 작업이 `mart.py`에 공용 함수를 만들고 요청서 5가 옮겨 씀**.

## 2. 표 결정

`verify_lake_tables.py --find posts|follows|users|moderation|creator|received`로 찾음 [사실].

| 표 | 결정 | 상태 |
| --- | --- | --- |
| `clean.posts`, `clean.follows` | 활용(읽기만) | `built`, `db_daily` |
| `clean.users` | 활용, **필수**(리뷰 반영). 없으면 그 주를 멈춤. `suspended_until` 열 추가를 요청서 5에 요청 | `planned`(요청서 5가 `members_db`에서 이름을 바꿀 예정). 폐기 예정인 `clean.members_db`는 읽지 않음(T6) |
| `raw.db_moderation_actions` | 활용 | `built`, 이 작업 |
| `lake_daily`의 clean 표 | 활용 | `built` |
| 새 Bronze·Silver 표 | **없음.** 중간 결과는 `week()` 안의 DataFrame | |
| `mart.fact_creator_week` | Phase 4에서 씀. 이번에는 쓰지 않아 `planned` 그대로 | `planned` |

## 3. 구현

| 위치 | 내용 |
| --- | --- |
| `mart.py` `received_rows()` | 받은 반응 하나에 한 행(`kind, user_id, actor_id, post_id, occurred_at, dt, is_self`). 조건은 `ACTS`와 같아 끈 것·처음 옮긴 것은 없음. 시험 회원은 `acts()`와 같게 뺌 |
| `mart.py` `received()` | `grain="day"\|"week"`로 묶은 `received_like/bookmark/comment/follow_count`. 좋아요·북마크는 기간 안의 고유 (회원, 글) 쌍, 자기 반응 제외 |
| `creator_weekly.py` `week()` | 한 주의 작성자별 수와 품질 기록. 아무것도 쓰지 않고 `main()`·예약에서 부르지 않음 |
| `creator_weekly.py` `missing()` | 그 주 7일의 clean 표·조치 사본, 일요일 이후 `clean.posts`, 일요일 `clean.follows`가 없으면 멈춤 |
| 시험 | `test_creator_weekly.py`에 Spark 시험 9개 |

빼는 이유는 앞의 것부터 하나만 붙음: 작성자를 못 찾음 → 비회원 → 피드가 아닌 노출 → 광고 글 → 운영자 → 자기 글.

팔로워: `follower_count` = 일요일 사본에서 `created_at` < 일요일 24:00(KST)인 행. `lost_follower_count` = 지난 일요일 사본의 수 + 새 팔로워(`received()`) − 이번 주 수. 지난 사본이 없으면 NULL.

제재: `warn`·`hide`·`suspend`만 셈(`restore`·`unsuspend`·`dismiss` 제외). 대상이 회원이면 그 회원, 글이면 `clean.posts`의 작성자, 댓글이면 최근 180일 `clean.comment_changes`의 댓글 쓴 회원. 못 찾은 조치 수를 남김.

## 4. 측정

### 조건

| 항목 | 값 |
| --- | --- |
| 원본 [사실] | 로컬 Docker MariaDB `tmi`를 SELECT만 해 TSV로 뺌: 회원 112(운영자 1), 글 10,052(모두 `active`), 좋아요 60,003, 댓글 17,737, 팔로우 771, 북마크·조치 0 |
| 주 | 2026-12-14(월)~20(일). 그 주 DB 행을 이벤트로 바꿈: 좋아요 2,472, 댓글 702, 팔로우 63, 글 373 |
| 합성 [합성] | Phase 2와 같은 규칙. 회원 111 × 하루 100 노출 × 7일 = 77,700(비회원 10%, 피드 85%·상세 15%, 0.3%는 DB에 없는 글), 열람 10%, 동영상 2%. 시드 6 |
| 지난주 팔로우 사본 [가정] | DB가 한 시점뿐이라 `created_at`으로 되살림(그 사이 끊은 팔로우 없음). 그래서 잃은 팔로워는 항상 0이고, 항등식 검증은 Phase 2 5장 결과를 씀 |
| 회원 사본 | `role = 'member'` 111명, `is_virtual = false`(가상 회원 명단 없음) |
| 환경 | Docker `apache/spark:4.0.1-python3`(운영 3.5.8), `local[*]`, CPU 2, 메모리 3GB. 측정 후 컨테이너 삭제 |

### 작성자 붙이기와 제외 [사실, 노출·열람·동영상은 합성 입력]

| 활동 | 전체 | 못 붙음 | 비회원 | 피드 아님 | 자기 글 | 남음 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 노출 | 77,700 | 255 | 7,691 | 10,383 | 608 | 58,763 |
| 열람 | 7,725 | 22 | 793 | - | 56 | 6,854 |
| 동영상 | 1,508 | 3 | 154 | - | 13 | 1,338 |
| 좋아요 | 2,472 | 0 | - | - | 0 | 2,472 |
| 댓글 | 702 | 0 | - | - | **209 (29.8%)** | 493 |
| 합계 | 90,107 | **280 (0.311%)** | | | | |

- **DQ-CR03 = 0.311%**, 기준 1% 통과. 못 붙은 280건은 합성 때 넣은 DB에 없는 글 번호(255 + 22 + 3)를 그대로 되찾은 것이고, **실제 DB 행(좋아요·댓글·팔로우)은 0%**. 운영 비율은 모름.
- DQ-CR02(붙이기 전 수 = 같은 주 `acts()`) 통과.
- 광고 글·운영자 글은 로컬 데이터에 없어 0건(시험으로만 확인).
- 자기 댓글 209건은 Phase 2의 같은 주 측정(209건)과 같음.

### 주간 결과 [사실]

| 항목 | 값 |
| --- | ---: |
| 작성자 행 | 110 |
| 쓴 글 / 받은 좋아요 / 받은 댓글 / 새 팔로워 | 373 / 2,472 / 493 / 63 |
| 받은 노출 / 열람 / 본 회원(작성자별 고유 합) | 58,763 / 6,854 / 10,519 |
| 주말 팔로워 합 | 771(= DB 행 수) |
| 실행 시간 | 처음 9.2초, 다시 5.3초. **두 번의 결과가 같음** |

### 공용 함수와 지금의 `member_retention.RECEIVED` [사실]

같은 하루씩, 같은 `clean.posts` 작성자로 돌림.

| 날 | 옛 좋아요 / 새 | 옛 댓글 / 새 | 옛 팔로우 / 새 | 자기 댓글 |
| --- | --- | --- | --- | ---: |
| 12-14 | 288 / 288 | 78 / 58 | 0 / 0 | 20 |
| 12-15 | 270 / 270 | 73 / 54 | 0 / 0 | 19 |
| 12-16 | 354 / 354 | 85 / 62 | 0 / 0 | 23 |
| 12-17 | 369 / 369 | 74 / 54 | 0 / 0 | 20 |
| 12-18 | 348 / 348 | 120 / 83 | 0 / 0 | 37 |
| 12-19 | 350 / 350 | 105 / 72 | 0 / 0 | 33 |
| 12-20 | 493 / 493 | 167 / 110 | 63 / 63 | 57 |

- 매일 **옛 값 − 새 값 = 자기 댓글 수**. 로컬 DB에는 자기 좋아요와 껐다 켠 좋아요가 없어 좋아요는 같음(DB는 지금 켜진 쌍만 있음). 껐다 켜기·자기 좋아요의 차이는 시험(`TestReceived`)으로 확인함.
- 주 단위(`grain="week"`)와 하루 7개의 합은 같은 쌍이 다른 날 다시 켜면 다름. 그래서 주 값은 하루 값을 더하지 않고 함수에서 바로 셈.

## 5. 시험 [사실]

`tests/backend/tests/events/test_creator_weekly.py`, 로컬 Spark 컨테이너에서 **20개 통과**(처음 PR 13개 + 리뷰 반영 7개). 처음 PR 때 `test_member_retention.py`, `test_lake_daily.py`도 함께 통과(합계 36개). CI에는 pyspark가 없어 Spark 시험은 건너뜀.

| 경우 | 시험 |
| --- | --- |
| 지운 글이 받은 열람은 셈, 사본에 없는 글은 못 붙음 | `test_week_attaches_...` |
| 자기 글 노출·좋아요·댓글, 광고 글, 운영자 글, 비회원, 상세 노출, 처음 옮긴 댓글, 시험 회원 | 위와 같음 |
| 껐다 켠 좋아요는 한 쌍, 하루와 주의 쌍 차이 | `TestReceived::test_pairs_are_unique_within_the_grain` |
| 지금 `RECEIVED`와의 차이가 자기 반응·다시 켠 좋아요뿐 | `TestReceived::test_against_member_retention_...` |
| `fact_member_day`와 같은 열 이름 | `TestReceived::test_columns_match_fact_member_day` |
| 다시 돌려도 같음 | `test_week_is_the_same_when_run_again` |
| 7일 안에 늦게 와 다시 만든 날이 다음 실행에 들어감 | `test_a_late_record_rebuilt_...` |
| 지난 사본이 없는 첫 주의 잃은 팔로워는 NULL | `test_the_first_week_without_...` |
| 일요일 회원 사본이 없으면 멈춤 | `test_a_week_without_the_sunday_member_copy_stops` |
| 회원 사본으로 운영자는 빠지고 일반·가상 회원은 남음 | `test_operators_are_excluded_and_members_stay_...` |
| 주말 24:00에 유효한 정지만 true, 정확히 그때 끝나면 false, 만료 없음은 true | `test_only_suspensions_still_valid_at_the_week_end_count` |
| 만료 열이 없는 사본의 정지는 NULL | `test_a_suspension_without_an_expiry_column_is_unknown` |
| 월요일이 아닌 시작은 거부, 키 중복 없음 | `test_a_week_must_start_on_monday` |
| 연말 주(12-28~01-03)도 `dt` 하나 | `TestReceived::test_a_year_end_week_is_one_key` |
| 요청서 5의 결합에 넣으면 BIGINT, 북마크 열, 반응 없는 회원 0 | `TestReceived::test_it_drops_into_fact_member_day_...` |
| GRW-D2 식: 자기 반응을 먼저 빼고 고유 쌍 | `TestReceived::test_the_grw_d2_check_...` |
| 원천이 빈 주는 멈춤 | `test_a_week_with_a_missing_source_...` |

## 6. 대안과 결정

| 결정 | 고른 것 | 버린 것 |
| --- | --- | --- |
| 공용 함수의 묶는 단위 | `grain` 인자 하나로 하루·주 | 하루 값을 더해 주를 만듦: 고유 쌍이 달라짐 |
| 광고 글·운영자 거르기 | 부르는 쪽(`creator_weekly`) | 함수 안: 요청서 5가 같은 규칙인지 정하지 않았음 |
| 품질 기록용 행 | `received_rows()`를 따로 두고 `received(rows=)`로 다시 씀 | 셈만 주는 함수: 자기 반응 수를 다시 계산해야 함 |
| `clean.users`가 없을 때 | **멈춤**(리뷰 1). 운영자가 후보에 섞이는 것을 막음 | 세되 운영자 제외를 건너뜀(처음 PR): 운영자가 글을 쓴 주에 후보가 오염됨 |
| 주말 정지 판정 | 앱과 같은 식(`status`와 `suspended_until`), 만료 열이 없으면 NULL(리뷰 2) | `status`만 봄(처음 PR): 끝난 정지도 정지로 셈 |

## 7. 한계

- 노출·열람·동영상은 합성. 운영 DQ-CR03 값은 모름.
- 지난주 팔로우 사본은 되살린 것이라 잃은 팔로워 측정은 의미 없음(Phase 2 5장의 항등식 99/102가 근거).
- 로컬에 광고 글, 북마크, 제재 조치, 숨긴 글, 가상 회원 표시가 없어 그 수는 시험으로만 확인함.
- 주말 정지(`is_suspended`)는 일요일 회원 사본의 `status`와 `suspended_until`. 지금 사본에는 만료 열이 없어 정지 상태 회원은 NULL. 주말 뒤~사본 시각에 걸리거나 풀린 정지는 구분 못 함(설계 7장).
- Spark 버전이 운영(3.5.8)과 다름. `date_trunc('week')`(월요일 시작)는 두 버전이 같음 [가정: 문서 기준].

## 8. 의존하는 것과 Phase 4 시작 조건

| 조건 | 상태(2026-12-30) |
| --- | --- |
| `clean.users`(요청서 5가 `members_db`에서 이름 바꿈) | **남음.** 없으면 그 주를 멈춤. `suspended_until` 열 추가도 요청 |
| 요청서 5가 `received()`로 옮김, GRW-D2 수정 | **남음.** 방법은 [CREATOR_WEEKLY.md](../../data-pipelines/transforms/CREATOR_WEEKLY.md#받은-반응-공용-함수-martreceived) |
| `tmi_spark`의 `tmi_admin.moderation_actions` SELECT 권한 | 승인 대기(운영) |
| 운영 첫 `lake_daily`·`db_daily` 성공 | 2026-12-30 성공(담당자 보고) |
| 첫 완전한 주 | 2026-12-28~2027-01-03. 지난 일요일 사본(12-27)이 있으면 잃은 팔로워도 셈 |

Phase 4에서 할 것: `fact_creator_week` 쓰기(잠정·확정), 4주·8주 지표, DQ-CR01~04 저장, 리뷰의 Phase 4 확인 항목(팔로우 경계의 시간대, 늦은 팔로우 이벤트로 생기는 −1, 180일 밖 댓글 제재, 미귀속 제재가 있는 주의 확정, 광고 글 경고 제외 범위), 표 목록 `built`, `main()`에 연결.

## 부록: 재현

1. 로컬 MariaDB 컨테이너에서 `tmi.users, posts, post_likes, comments, follows`를 `SELECT`만 해 TSV로 뺌(쓰기 없음). 컨테이너 안의 임시 파일은 지움.
2. `apache/spark:4.0.1-python3`에 저장소를 읽기 전용으로 붙이고 pytest·SQLAlchemy를 별도 폴더에 설치, `datetime.UTC`를 채우는 `sitecustomize.py`를 경로에 둠.
3. 시험: `python3 -m pytest --noconftest tests/events/test_creator_weekly.py`(`tests/backend`에서. 공용 conftest는 FastAPI가 필요해 건너뜀).
4. 측정 하니스는 저장소에 넣지 않았음(일회성). 4장 조건대로 clean 폴더를 만들고 `week()`를 두 번, `RECEIVED`와 `received()`를 하루씩 돌림.
