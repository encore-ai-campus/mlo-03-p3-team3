# Phase 2 / 작성자 성장 지표의 Bronze 원천 확인

- ID: TMI-CRG-P2-001 · 작성일 2026-12-29 · 상태: proposed
- 관련: [설계](creator-growth-pipeline.md)(PR #434), [요청서 6](../planning/data-requests/06-creator-growth.md)(PR #426), [표 규칙](../data/table-rules.md), 이슈 #429(요청서 1), PR #430(요청서 5)
- 대상 환경: **local**. 운영 서버·DB·Kafka·HDFS·Jenkins에는 접속하지 않음. DB 권한, 스키마, 이벤트 버전은 바꾸지 않음
- 범위: 이 작업이 읽을 Bronze·Silver 원천의 담당과 상태, Kafka → HDFS 수집이 지표에 필요한 이벤트를 모두 받는지, 작성자를 붙일 수 있는지. **새 표와 코드는 없음**
- 표기: **[사실]** 코드·문서·로컬 측정으로 확인함, **[가정]** 확인하지 않음, **[질문]** 담당자가 정할 것
- 설계 9장의 Phase 3(원천 확인)에 해당하는 일을 먼저 했음. 설계의 Phase 2(받은 반응 공용 함수)는 아직 하지 않음

## 1. 배경과 문제

- **필요:** 작성자 주간 지표(`mart.fact_creator_week`)는 새 Bronze 표를 만들지 않고 요청서 1·3·5의 사본과 `lake_daily`의 `/clean`을 읽기로 했음(설계 4장). 그러려면 그 원천이 실제로 있거나 만들어질 예정이고, 필요한 열과 보존 기간을 갖춰야 함.
- **확인할 것:** ① 각 사본의 담당과 상태, ② 이벤트 수집이 중복·늦은 기록·처음 보는 버전을 어떻게 다루는지, ③ 반응·노출·열람을 작성자에게 붙일 수 없는 비율.

## 2. Bronze·Silver 원천 상태

기준: `origin/develop` 3c74576, 열린 PR·이슈(2026-12-29). `python scripts/verify_lake_tables.py --find posts|follows|users|moderation`로 찾음.

| 원천 | 담당(작업) | 상태 [사실] | 이 작업에 필요한 것 | 빈 곳 |
| --- | --- | --- | --- | --- |
| `raw.db_posts` → `clean.posts` | 요청서 1, wonju0516 (`db_daily`, #429) | `planned`. **코드 없음**(develop·원격 브랜치·열린 PR 모두 없음) | `post_id`, `author_id`, `post_status`(광고 글 포함), 날마다 사본 | #429 댓글(10:07)에서 `author_id`, `post_status`, 광고 글 포함, `dt` = 어제로 합의됨. 이슈 본문의 완료 기준은 아직 "광고 글 제외"라 고쳐야 함 |
| `raw.db_follows` → `clean.follows` | 요청서 1 (`db_daily`, #429) | `planned`. 코드 없음 | 팔로우한 회원, 받은 회원, `created_at`, 날마다 사본(월요일 사본으로 지난주 수를 다시 셈) | **`created_at` 포함 여부와 사본 보존 기간은 확인받지 못함** |
| `raw.db_users` → `clean.users` | 요청서 5 (`member_retention`, PR #430 머지 721415f) | 코드는 develop에 있으나 **옛 이름 `raw/members_db`, `clean/members_db`로 씀.** 표 목록은 새 이름을 `planned`, 옛 이름을 `retiring`으로 둠 | `user_id`, `status`, `is_virtual`, 운영자 제외 | 열과 운영자 제외(`role='member'`)는 충분함. 이름 바꾸기 시점 미정, 가상 회원 명단(#436)이 있어야 돎 |
| `raw.db_moderation_actions` | 요청서 3, **작업·담당 없음**(`job: null`) | `planned`. 요청서 3의 이슈도 없음 | `id`, `action_type`, `target_type`, `target_id`, `created_at` | **만들 사람이 없음.** 4장 결정 필요. 그동안 `sanction_count`는 NULL |
| `clean.post_exposures`, `post_views`, `video_watches`, `reactions`, `comment_changes`, `relations`, `post_changes`, `safety_events`, `account_events` | `lake_daily` | `built` | 기존 열 | 없음(3장 측정) |

보존 [사실, `lake.py` `KEEP_DAYS`, `ad_mart.py`·`member_retention.py`의 `prune`]: `raw/*`(이벤트와 DB 사본) 30일, `clean/*` 180일, `mart/*` 365일. Kafka는 7일(LAKE_DAILY.md). 같은 규칙이면 `clean.follows` 월요일 사본은 180일 남으므로 확정 주를 다시 만드는 데(최대 2주 전) 충분함 [가정: `db_daily`도 같은 `prune`을 씀].

## 3. 수집 확인 (로컬 Spark)

### 측정 조건

| 항목 | 값 |
| --- | --- |
| 코드 | develop 3c74576의 `lake_daily.judged()`, `refine()`, `targets()`, `Lake.prune()`와 `mart.acts()`를 그대로 import. Kafka 읽기(`received`)와 DB 검사(`measure`)는 빼고, 같은 모양의 raw 폴더(받은 날 × `event_type`)를 직접 씀 |
| 환경 | Docker `apache/spark:4.0.1-python3`(운영은 3.5.8), `local[2]`, CPU 2, 메모리 3GB, 로컬 파일시스템. 측정 후 컨테이너 삭제 |
| 원본 [사실] | 로컬 Docker MariaDB `tmi`를 읽기만 해 CSV로 뺌: 회원 112(운영자 1), 글 10,052(모두 `active`), 좋아요 60,003, 댓글 17,737, 팔로우 771. 2026-12-14~20(KST) 한 주의 좋아요 2,472, 댓글 702, 팔로우 63, 글 373을 이벤트로 바꿈 |
| 합성 [가정] | 로컬 DB에 없는 노출·열람·동영상: 회원 111명 × 하루 100건 × 7일 = 노출 77,700(비회원 10%, 피드 3곳 85%·상세 15%, 0.3%는 DB에 없는 글 번호), 열람 10%, 동영상 2%. 시험 회원(90억번대) 노출 700. 로컬 DB에 0건인 북마크·차단·언팔로우·글 숨김 등은 종류마다 1건 |
| 실행 | 받은 날마다 `run_day`와 같은 순서(그날 raw 저장 → 앞 8일~가장 최근 raw로 `judged` → `targets` → `refine`)로 12-14~21, 12-27 아홉 번 |

### 넣은 이상값과 결과 [사실]

| 경우 | 넣은 수 | 결과 | 규칙 |
| --- | ---: | --- | --- |
| 같은 `event_id`, 같은 내용으로 다시 옴(1분~10시간 뒤) | 1,822 | 1,822건 제외, 처음 받은 것만 남음 | DQ-U01 |
| 다시 보낸 기록, 일어난 시각만 1초 다름 | 50 | 50건 제외 | DQ-U01 |
| 같은 `event_id`, 다른 회원 | 20 | 20건 제외(먼저 받은 것 유지) | DQ-U02 |
| 월요일 기록이 5일 늦게 옴 | 131 | 12-19 실행이 12-14를 다시 만들어 제자리에 들어감 | `targets` |
| 일요일 기록이 정확히 7일 늦게 옴(경계) | 30 | 12-27 실행이 12-20을 다시 만들어 들어감 | `LATE_DAYS = 7` |
| 9일 늦게 옴 | 40 | 40건 제외 | DQ-T03 |
| 처음 보는 버전(`like.added` v2, `post.created` v3)과 종류(`post.shared`) | 60 + 10 | 70건 제외 | DQ-V02 |
| 필수 값 빔(`post_id` 없는 좋아요) | 10 | 10건 제외 | DQ-C01 |
| 읽을 수 없는 JSON | 5 | 5건 제외 | DQ-V01 |

- raw 93,142행 = clean 91,125 + 제외 2,017. **raw의 모든 행이 clean이나 제외 중 정확히 한 곳에 있음**(위치 겹침 0).
- clean의 `event_id` 91,125개 모두 고유. 이벤트 26종 모두 clean에 들어가고, 한 주(12-14~20)의 종류별 수가 넣은 정답과 **차이 0**(91,124건, 나머지 1건은 자정을 넘긴 동영상으로 12-21).
- 40일 전 raw 폴더는 `prune`이 지움(보존 30일).

### 지표에 필요한 이벤트가 수집되는지 [사실]

| 지표에 쓰는 이벤트 | 계약 | `KNOWN` | 토픽 | clean 표 |
| --- | --- | --- | --- | --- |
| `post.{created,updated,hidden,restored,deleted}` | v2 | v2 | `tmi.posts.changed.v1` | `post_changes` |
| `comment.*` | v2 | v2 | `tmi.comments.changed.v1` | `comment_changes` |
| `post.exposed`, `post.viewed`, `video.watched` | v1 | v1 | `tmi.activity.recorded.v1` | `post_exposures`, `post_views`, `video_watches` |
| `like.*`, `bookmark.*`, `follow.*` | v1 | v1 | `tmi.activity.recorded.v1` | `reactions`, `relations` |
| `block.*`, `account.*`, `report.created`, `moderation.*` | v1 | v1 | `tmi.ops.recorded.v1` | `relations`, `account_events`, `safety_events` |

- 계약 41개 중 수집하지 않는 것은 `message.*`(채팅, 의도적으로 뺌)뿐. `test_every_event_in_the_contracts_is_known`이 계약과 `KNOWN`을 맞춰 봄.
- **이벤트가 없는 것(설계에서 이미 아는 빈 곳):** 정지·정지 해제(`account.*`는 가입·탈퇴만), 차단·탈퇴로 지운 팔로우, `moderation.action_applied`의 대상 종류. 각각 `clean.users`, `clean.follows`, `raw.db_moderation_actions`로 메움.

### 수집에서 발견한 위험

1. **처음 보는 버전은 경고만 남기고 통째로 빠짐.** DQ-V02는 `warning`이라 분석 표를 멈추지 않음. #429는 `post.exposed`(`feed_request_id`, `started_at`), `like.added`·`bookmark.added`·`comment.created`(`impression_id`)에 값을 더할 계획임. 버전을 올리면서 `KNOWN`을 같은 PR에서 고치지 않으면 그 이벤트 전체가 `clean`에서 빠지고, 이 작업의 노출·좋아요가 조용히 줄어듦. 같은 버전에 값만 더하면(v1 유지) 영향 없음.
2. 늦은 기록 처리는 `lake_daily`가 그날을 다시 만들 때만 반영됨. 주간 작업은 그 주 7일의 `clean` 폴더를 읽기만 하므로, 확정 주(W−7)를 만드는 월요일 06:30에는 W−7의 일요일까지 7일 지연 창이 이미 닫혀 있음(설계 4.1과 같음).

## 4. 작성자 붙이기

`clean.posts`(계획 스키마 `dt, post_id, author_id, post_status`)가 아직 없으므로 **로컬 DB의 지금 `posts` 사본을 그 대역으로** 쓰고, 위 실행의 한 주 `clean` 활동(노출·열람·동영상·좋아요·북마크·댓글)을 `post_id`로 붙임. 작성자가 `clean.users`(운영자 제외)에 있는지도 봄.

| 활동 | 전체 | 붙음 | DB에 없는 글 | 시험 회원 |
| --- | ---: | ---: | ---: | ---: |
| 노출 | 78,400 | 77,473 | 227 | 700 |
| 열람 | 7,628 | 7,611 | 17 | 0 |
| 동영상 | 1,467 | 1,462 | 5 | 0 |
| 좋아요(실제 로컬 DB 행) | 2,472 | 2,472 | 0 | 0 |
| 댓글(실제 로컬 DB 행) | 702 | 702 | 0 | 0 |
| 북마크 | 1 | 1 | 0 | 0 |

- **실제 로컬 DB에서 온 반응 3,174건(좋아요·댓글)은 모두 붙음(못 붙은 비율 0%).** 좋아요·댓글은 DB에서 글을 FK로 가리키고, 글은 지우지 않고 `status`만 바꾸므로(`deleted_at`) 사본에 항상 있음 [사실: `install.sql` `posts`, `post_likes`·`comments` FK].
- **노출·열람·동영상의 못 붙은 비율 0.277%(시험 회원 제외 89,970건 중 249건)는 합성 때 일부러 넣은 0.3%가 그대로 나온 것**이고 실제 값이 아님. 원인은 모두 "DB에 없는 글 번호"임. 화면이 보내는 이벤트라 실제로도 이 경우만 생길 수 있음 [가정: 시험·조작된 요청, 다른 환경의 번호]. 운영에서는 `lake_daily`의 DQ-R01(DB에 없는 글을 가리키는 비율, 기준 1%)이 같은 값을 매일 잼.
- 시험 회원 700건은 `mart.acts()`의 `fake()`가 이미 뺌. 작성자가 운영자인 활동은 로컬에서 0건.
- 그 밖의 못 붙는 원인 [가정]: ① 월요일 사본(05:50)이 없거나 실패한 날 → 설계의 멈춤 조건으로 막음, ② 사본 시각 뒤에 만든 글 → 한 주가 일요일 24:00에 끝나므로 확정·잠정 주에는 생기지 않음.
- 참고: 같은 주 붙은 댓글 702건 중 자기 글에 단 댓글 209건(29.8%). Phase 1의 8주 값 26.7%와 비슷함.

## 5. 우리가 만들어야 할 수 있는 것 (만들지 않음)

| 대상 | 조건 | 지금 판단 |
| --- | --- | --- |
| `raw.db_moderation_actions` 사본 | 요청서 3의 담당이 정해지지 않으면 | **[질문]** 아래 6장 결정 1 |
| 없음(그 밖) | | `clean.posts`, `clean.follows`, `clean.users`는 담당이 있고 열도 합의됐거나 충분함 |

## 6. 정할 것

1. **[질문] `raw.db_moderation_actions`를 누가 만들지.** 추천: 요청서 3의 담당을 정하고 그 작업(예: `safety_daily`)이 만듦. 대안 ② #429의 `db_daily`에 일곱 번째 사본으로 더함(wonju0516 동의 필요, 작업 하나가 표 하나만 씀(T2)에는 맞음), ③ 이 작업(`creator_weekly`)이 맡고 표 목록의 `job`을 바꿈. 정해질 때까지 `sanction_count`는 NULL로 두고 Gold는 그대로 진행할 수 있음.
2. #429에 확인: `clean.follows`에 `created_at`이 들어가는지, `db_daily` 사본이 날마다 남고 보존이 180일인지, 완료 기준의 "광고 글 제외"를 "`post_status`로 구분"으로 고치는지.
3. #429의 이벤트 변경을 같은 버전에 값만 더하는 방식으로 할지. 버전을 올리면 `KNOWN`·계약·시험을 같은 PR에서 고치고, 이 작업의 멈춤 조건에 "그 주의 DQ-V02 = 0"을 더함.
4. 요청서 5: `members_db` → `db_users`/`users` 이름 바꾸기 시점. 운영에서 켜기 전에 해야 옮길 데이터가 없음.

## 7. Phase 3 시작 조건

| 조건 | 확인 방법 |
| --- | --- |
| 6장 1~4가 정해짐 | 이슈 댓글이나 담당자 결정 |
| `db_daily`(#429)가 develop에 있고 `clean.posts`·`clean.follows`가 `built` | `verify_lake_tables.py`, 로컬에서 사본 행 수 = DB 행 수 |
| `member_retention`이 `clean.users`로 씀 | 표 목록에서 `members_db`가 `retiring` 뒤 지워질 준비 |
| 받은 반응 공용 함수(설계 8장)를 #430 담당과 합의 | 자기 반응 제외, GRW-D2 완료 기준 수정 |
| 같은 하니스를 실제 `clean.posts`로 다시 돌려 못 붙은 비율 ≤ 1% | 4장 표 |

## 8. 대안 비교와 결정

| 결정 | 고른 것 | 대안과 버린 이유 |
| --- | --- | --- |
| 수집 확인 방법 | `lake_daily`의 함수를 그대로 import해 로컬 Spark에서 날마다 실행 | 로컬 Kafka + 전체 `run_day`: DB 검사(`measure`)가 운영 스키마의 DB를 요구하고 이번 질문(중복·지연·버전)과 무관. 코드만 읽기: 경계(정확히 7일, 자정 넘긴 재전송)를 확인할 수 없음 |
| 작성자 대역 | 로컬 DB `posts` 사본 | 시뮬레이터(`simulation/events`)의 90억번대 글: DB에 없어 모두 못 붙음 |
| 못 만든 사본 | 담당에게 넘기고 결정을 기다림 | 이 작업이 바로 만들기: 표 규칙 T1·T2 위반 위험, 요청서 3과 겹침 |

## 9. 한계

- 노출·열람·동영상은 로컬 DB에 없어 합성임. 못 붙은 비율 0.277%는 넣은 값을 되찾은 것이지 실제 비율이 아님.
- 로컬 데이터는 회원 112명, 광고 글·북마크·차단·조치 0건. 광고 글 제외와 제재 수는 확인하지 못함.
- Kafka 읽기(`received`), DB 대조 검사(`measure`, DQ-S·R 계열), `mart.build`, `prune`의 `clean`·`mart` 보존은 이번에 돌리지 않음. Spark 버전이 운영과 다름.
- `clean.posts`·`clean.follows`는 계획 스키마로 흉내 냈음. 실제 `db_daily`의 열과 다를 수 있음.
- 운영 데이터 규모와 시간은 재지 않았음.

## 부록: 재현

로컬 Docker MariaDB에서 `users(id, role, status, created_at)`, `posts(id, author_id, status, created_at, deleted_at)`, `post_likes`, `comments`, `follows`를 CSV로 뺀 뒤, `data-pipelines/transforms`와 `contracts/events/examples`를 읽기 전용으로 붙여 `apache/spark:4.0.1-python3`에서 하니스를 `spark-submit`함. 컨테이너의 Python 3.10에 `datetime.UTC`를 채우고, DB에 연결하지 않는 `sqlalchemy` 대역을 씀. 하니스는 저장소에 넣지 않았음(일회성 측정). 넣을 이상값은 3장 표와 같고 난수 시드는 6.
