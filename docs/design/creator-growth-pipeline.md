# 작성자 주간 성장 파이프라인 설계 (Phase 1, 초안)

- ID: TMI-CRG-P1 · 작성일 2026-12-29 · 상태: proposed
- 근거: 이슈 #433, [요청서 6](../planning/data-requests/06-creator-growth.md)(PR #426, 초안), [측정과 기록](creator-growth-phase1-record.md)
- 범위: 현황, 지표 정의, 빈 곳, 표 설계, 관리자 표 초안, Phase 2~8 계획. **구현 코드, 마이그레이션 적용, 운영 변경은 없음**
- 표기: **[사실]** 코드·문서·로컬 측정으로 확인함, **[가정]** 확인하지 않음, **[질문]** 담당자가 정할 것

## 1. 지금 있는 것

기준은 `origin/develop` 56d747d와 열린 PR #426, #430입니다.

```mermaid
flowchart LR
  K["Kafka 토픽 4개"] -->|lake_daily 05:20| R["/raw/events (30일)"]
  DB["MariaDB tmi, tmi_ads"] -->|ad_mart, #430| RD["/raw/db_*, /raw/members_db"]
  R --> C["/clean 15개 (180일)"]
  RD --> C2["/clean/ad_catalog, members_db"]
  C -->|mart.py acts()| M["/mart/user_daily, post_daily, session (365일)"]
  C --> AM["/mart/fact_ad_impression ..."]
  C2 --> AM
  M -->|save_funnel| A["tmi_admin.activity_hourly"]
```

| 구분 | 사실 | 위치 |
| --- | --- | --- |
| 토픽 | `tmi.activity.recorded.v1`, `tmi.posts.changed.v1`, `tmi.comments.changed.v1`, `tmi.ops.recorded.v1` | `data-pipelines/transforms/lake.py` `TOPICS` |
| 글 변경 | `post.{captured,created,updated,hidden,restored,deleted}` v2, `author_id` 있음 | `contracts/events/post.*.v2.json`, `lake.py` `post_changes` |
| 댓글 | `comment.*` v2. `author_id`는 댓글 쓴 회원 | `comment_changes` |
| 노출·열람 | `post.exposed`(surface 4종), `post.viewed`. `post_id`만 있고 작성자 없음 | `post_exposures`, `post_views` |
| 반응 | `like.*`, `bookmark.*`: `user_id`, `post_id`만 | `reactions` |
| 관계 | `follow.*`, `block.*` → `user_id`, `target_user_id` | `relations` |
| 운영 | `account.*`, `report.created`, `moderation.action_applied`(`action_id, type, target_id`만, **`target_type` 없음**) | `account_events`, `safety_events` |
| 활동 묶기 | `acts()`가 활동마다 `(act, user_id, session_id, post_id, occurred_at, dt)` 한 행. 시험 회원(`fake()`) 제외 | `mart.py` |
| 다시 만들기 | 늦은 기록이 있으면 일어난 날을 다시 만듦. 7일 넘게 늦으면 제외. 하루 통째로 덮어씀 | `lake_daily.py` `LATE_DAYS`, `targets()` |
| DB 사본 | 하루 사본을 `/raw/db_*`에 쓰고, 이미 있으면 바꾸지 않음 | `ad_mart.py` `COPIES`, `copy()` |
| 회원 사본 | `/raw/members_db`, `/clean/members_db`(id, role, status, created_at, is_virtual). 글 작성자는 JDBC로 읽어 임시 뷰로만 씀 | PR #430 `member_retention.py` |
| Spark 권한 | `tmi.posts`는 `id, status, created_at, updated_at, deleted_at`만 | `LAKE_DAILY.md` 켜기 |
| 팔로우 삭제 | 차단(`block`)은 양방향 팔로우를, 탈퇴(`withdraw`)는 그 회원의 팔로우를 지우지만 `follow.removed`는 언팔로우만 냄 | `services/sns/backend/tmi_sns/modules/social/service.py` `block`, `remove_follows_of`, `unfollow` |
| 숨김 | 관리자 조치가 `post.hidden`/`post.restored`를 Outbox에 씀 | `services/admin/.../admin/actions/service.py` `change_post` |
| 자기 반응 | `like()`는 자기 글을 막지 않음. 로컬 데이터의 자기 좋아요 0건, 자기 글 댓글은 최근 8주 댓글의 26.7% | `posts/service.py` `like`, [측정 기록](creator-growth-phase1-record.md#데이터-분포) |
| 광고 글 | `posts.status = 'ad'`(CHECK에 있음, ERD에는 없음). 이벤트를 내지 않음 | `lake_daily.py` `created_in_db` |
| 작성자 화면 | 없음. 통계 API는 `/api/admin/...`, 화면은 `views/admin/pages/*.vue`, 메뉴 `서비스 통계` | `modules/admin/router.py`, `sections.js` |

## 2. 지표 정의와 원천

공통 규칙

- 한 주는 한국 시간 월요일 00:00~일요일 24:00. `dt`는 그 주의 월요일.
- 작성자를 붙이는 열쇠는 `clean.post_authors`(4장). 활동은 `acts()`를 그대로 쓰고 작성자만 붙임.
- **자기 글에 한 활동은 모든 받은 지표에서 뺌.** 빼기 전 합계와 뺀 수는 품질 검사에 남김.
- 광고 글(`status = 'ad'`)과 운영자(`role <> 'member'`)가 쓴 글은 뺌. 시험 회원(`fake()`)은 `acts()`가 이미 뺌.
- 지운 글도 그 주에 받은 것은 셈. DB에 없는 글(`absent`)은 `post_daily`와 같게 뺌.

| 지표 (Gold 열) | 정의 | 원천 | 비고 |
| --- | --- | --- | --- |
| 쓴 글 `post_count` | 그 주 `post.created` 수. `captured` 제외 | `clean.post_changes` | `user_daily.posts`와 같은 규칙 |
| 노출 `exposure_count` | 피드 3곳(`home_recommended`, `home_latest`, `home_following`)의 `post.exposed` | `clean.post_exposures` | `post_detail`은 뺌. `post_daily.exposures`는 상세도 셈 |
| 열람 `view_count` | `post.viewed` | `clean.post_views` | |
| 본 사람 `viewer_count` | 노출(피드)·열람한 `coalesce(user_id, session_id)`의 주 단위 고유 수 | 위 두 표 | **주끼리 더하지 않음.** 비회원 포함 여부 [질문] |
| 받은 좋아요 `received_like_count` | 그 주 `like.added`의 **고유 (회원, 글) 쌍** 수 | `clean.reactions` | 껐다 켜기 반복으로 늘리는 것을 막음(제안). 요청서는 건수 [질문] |
| 받은 북마크 `received_bookmark_count` | 위와 같음, `bookmark.added` | `clean.reactions` | 로컬 데이터는 0건 |
| 받은 댓글 `received_comment_count` | 남이 쓴 `comment.created`(답글 포함) | `clean.comment_changes` | 나중에 지운 댓글도 셈 |
| 반응률 `engagement_rate` | (좋아요 + 북마크 + 받은 댓글) ÷ 노출. 노출 < 100이면 NULL | 위 열 | 분모를 노출로 할지 [질문] |
| 새 팔로워 `gained_follower_count` | 그 주 `follow.created`(followee = 작성자) | `clean.relations` | 같은 주에 다시 끊어도 셈 |
| 주말 팔로워 `follower_count` | 그 주 일요일 24:00에 있던 팔로우 수 | `clean.follow_edges`(DB 사본, 4장) | 사본 시각까지의 삭제 오차는 7장 |
| 잃은 팔로워 `lost_follower_count` | 지난주 `follower_count` + 새 팔로워 − 이번 주 `follower_count` | 위 두 값 | 차단·탈퇴 삭제도 잡힘. 이유별 분리는 CRG-F1 |
| 순증 `net_follower_change` | 새 팔로워 − 잃은 팔로워 | 계산 | 화면에서 계산 가능해 Gold에는 두지 않음(제안) |
| 4주 변화 `engagement_change_ratio` | 이번 주 반응률 ÷ 직전 4주 반응률(4주 반응 합 ÷ 4주 노출 합). 어느 쪽이든 NULL이나 0이면 NULL | Gold 지난 4주 | 주별 비율 평균이 아니라 합으로 계산해 노출 적은 주의 흔들림을 줄임 |
| 연속 상승 `engagement_up_streak_weeks` | 반응률이 전주보다 오른 연속 주 수 | Gold 지난 주 | 요청서 시나리오의 "4주째 오르는"을 위한 **추가 제안** [질문] |
| 꾸준함 `active_week_count_8w` | 이번 주 포함 최근 8주 중 `post_count > 0`인 주 수 | Gold 지난 7주 | 이력이 8주보다 짧으면 `history_week_count`로 표시 |
| 숨긴 글 `hidden_post_count` | 그 주 `post.hidden` 이벤트를 받은 작성자의 글 수(고유 글) | `clean.post_changes` | 글을 쓴 주가 아니라 숨긴 주에 셈 |
| 제재 `sanction_count`, `is_suspended` | 그 주 작성자·작성자 글·댓글이 대상인 `warn/hide/suspend` 수, 주말 정지 여부 | `moderation_actions` 사본, 회원 사본 | 이벤트에 `target_type`이 없어 사본이 필요(3장) |
| 가상 회원 `is_virtual` | 작성자가 가상 회원인지 | 가상 회원 명단(3장) | 학습 자료에서 뺌 |

## 3. 빈 곳과 선택지

| 빈 곳 | 선택지 | 추천 |
| --- | --- | --- |
| **반응 이벤트에 작성자 없음** | A. 이벤트에 `author_id` 추가(버전 올림, 백엔드·계약·컨슈머 변경) B. 레이크에서 `post_id`로 붙임 | **B.** 작성자는 바뀌지 않아 붙이기만 하면 됨. 이벤트 버전 변경과 배포 순서 위험이 없음 |
| **`post_changes` 보존(Bronze 30일, Silver 180일)과 Spark 권한** | A. Silver 보존을 늘림 B. `tmi.posts` 하루 사본(`id, author_id, status, created_at, deleted_at`)을 Bronze에 두고 `post_authors`를 만듦 C. #430처럼 매번 JDBC로 읽어 임시 뷰 | **B.** `ad_mart`의 사본 방식 재사용. 이벤트 이전 글도 덮음. 열 단위 GRANT `author_id` 추가 필요(승인). C는 두 작업이 각자 읽어 중복 |
| **차단·탈퇴로 지운 팔로우** | A. CRG-F1: 지울 때 `follow.removed` v2(`reason`) 발행 B. `tmi.follows` 하루 사본으로 주말 팔로워 수를 재고 잃은 수 = 지난주 + 새 − 이번 주 C. 둘 다 | **B 먼저, A는 이유가 필요할 때.** B만으로 CRG-D3(DB와 차이 0)을 맞출 수 있고 앱 변경이 없음. A는 이벤트 버전 변경이라 컨슈머 먼저 배포가 필요 |
| **자기 반응** | A. 셈 B. 빼고 뺀 수를 품질 기록 | **B.** 로컬 자기 댓글 비율 26.7%라 영향이 큼. #430(`RECEIVED`)은 지금 자기 반응을 셈 → **같은 규칙으로 맞춤**(8장) |
| **광고 글과 운영자** | A. `status='ad'`, `role<>'member'` 작성자 제외 B. 광고주 프로필(`business_profiles`)까지 제외 | **A.** 광고주 프로필 글은 일반 글이므로 셈 [질문] |
| **가상 회원** | A. `session_id` 접두사(`feed0257`) – 광고 표 방식, 화면 기록 없으면 NULL B. 시뮬레이션 담당이 주는 명단(`VIRTUAL_MEMBERS_PATH`) – #430 방식 C. `users`에 열 추가(DB 변경) | **B를 공용 Silver `clean/virtual_members`로.** 두 작업이 같은 명단을 씀. 장기로 C를 검토(승인). 반응한 쪽의 가상 회원을 뺄지는 [질문] |
| **제재 이벤트에 대상 종류 없음** | A. `moderation.action_applied` v2에 `target_type` 추가 B. `tmi_admin.moderation_actions` 하루 사본(`id, action_type, target_type, target_id, created_at`) | **B.** 같은 서버의 운영 표 읽기 권한만 필요. 정지 만료는 이벤트가 없으므로 회원 사본에 `suspended_until`도 필요 |
| MongoDB `user_activities` 30일 TTL | 원천으로 쓰지 않음 | `/clean`만 씀 |

## 4. 표 설계

모두 Parquet, `dt=` 폴더, 한 폴더를 통째로 덮어쓰고 다 쓴 폴더에만 `_SUCCESS`(`Lake.write`). 보존은 `KEEP_DAYS`(raw 30, clean 180, mart 365).

### 4.1 Bronze (`/raw`)

| 표 | 열 | 키 | `dt` | 쓰는 작업 |
| --- | --- | --- | --- | --- |
| `raw/events` | 기존 | | 받은 날 | lake_daily(변경 없음) |
| `raw/db_posts` 새로 | `id`, `author_id` BIGINT, `status` STRING, `created_at`, `deleted_at` TIMESTAMP | `id` | 사본을 뜬 날 | 공용 사본 단계 |
| `raw/db_follows` 새로 | `follower_id`, `followee_id` BIGINT, `created_at` TIMESTAMP | 두 번호 | 사본을 뜬 날 | 공용 사본 단계 |
| `raw/members_db` (#430) | `user_id`, `role`, `status`, `created_at` + **`suspended_until` 추가 제안** | `user_id` | 사본을 뜬 날 | #430과 공용 |
| `raw/db_moderation_actions` 새로 | `id`, `action_type`, `target_type`, `target_id`, `created_at` | `id` | 사본을 뜬 날 | 공용 사본 단계 |

- 제목·본문·사유 문구는 가져오지 않음. 사본은 **이미 있으면 바꾸지 않음**(지난 상태를 되살릴 수 없음, `ad_mart.copy()`와 같음).
- 사본 시각은 lake_daily 직후(05:20 이후). 그 주 일요일 24:00과의 차이는 7장의 한계.

### 4.2 Silver (`/clean`)

| 표 | 열 | 키 | 만드는 법 |
| --- | --- | --- | --- |
| `post_authors` | `post_id`, `author_id` BIGINT, `post_status` STRING, `is_ad` BOOLEAN, `post_created_at` TIMESTAMP, `source` STRING(`snapshot`/`event`) | `post_id` | 그날 `raw/db_posts` + 사본 뒤에 생긴 `post_changes`의 글. 같은 글이면 사본 우선. 날마다 전체 한 벌, 읽을 때는 최신 `dt`만 |
| `follow_edges` | `follower_id`, `followee_id` BIGINT, `followed_at` TIMESTAMP | 두 번호 | `raw/db_follows`를 그대로 정리 |
| `members_db` (#430) | 기존 + `is_suspended` | `user_id` | #430 것을 공용으로 |
| `virtual_members` | `user_id` | `user_id` | 명단 파일을 날마다 복사(#430 입력을 Silver로) |
| `moderation_actions` | 사본 열 + `author_id`(대상 글·댓글의 작성자) | `id` | 사본과 `post_authors`, `comment_changes` 결합 |

`post_authors`는 한 벌이 작음(로컬 x50 기준 Parquet 4.3MB). 180일 보존을 그대로 따르되 줄일지는 [질문].

### 4.3 Gold (`/mart/fact_creator_week`)

- 한 행: 작성자 한 명의 한 주. 그 주에 글을 썼거나 받은 활동·팔로워 변화가 있는 회원만(CRG-D1). 키 `dt`(월요일), `author_id`. 365일.
- 열: [데이터 사전 초안](../data/gold-dictionary.md)(PR #426)의 열 + 추가 제안 `is_virtual` BOOLEAN, `is_suspended` BOOLEAN, `sanction_count` INT, `history_week_count` INT, `engagement_up_streak_weeks` INT. 횟수는 BIGINT, 비율 DECIMAL(7,4).
- **잠정과 확정:** 월요일 M에 직전 주(W = M−7)를 잠정으로, 그 전 주(W−7)를 확정(`is_final=true`)으로 다시 만듦. lake_daily가 7일까지 늦은 기록을 다시 넣으므로 W의 일요일 기록은 M+7 05:20 실행에서 닫힘.
- **순서:** 확정 주를 먼저 쓰고 그 값을 읽어 잠정 주의 4주·8주 지표를 계산. 같은 주를 다시 돌려도 같은 결과(폴더 통째 덮어쓰기).
- **멈춤 조건:** 그 주 7일 중 `clean`에 `_SUCCESS`가 없는 날이 있거나 lake_daily의 중요 검사가 실패한 날이 있으면 그 주를 쓰지 않음(`ad_mart.run_day`와 같음).
- **품질 검사(새 번호 제안):** `DQ-CR01` 키 중복 0(critical), `DQ-CR02` 자기 활동·작성자 없음을 빼기 전 합 = 같은 주 `acts()` 합(critical), `DQ-CR03` 작성자를 못 찾은 활동 비율 ≤ 1%(warning), `DQ-CR04` 작성자 20명의 `follower_count`와 DB 차이(warning). 좋아요·북마크·댓글·열람은 `post_daily`와도 견줌. 노출은 `post_daily`가 상세를 포함하므로 `acts()`로 견줌.

### 4.4 AI-ready (`/ai/creator_growth_training/v=<날짜>`)

요청서 6장 그대로. 확정 주만, 가상 회원 작성자 제외, 작성자 단위로 학습·평가 분리, `_card.json`. `ad_training.py`의 구조를 따름. 12주 확정이 쌓인 뒤(9장 일정).

## 5. 관리자 표 초안 (`tmi_admin`, 적용 안 함)

```mermaid
erDiagram
  creator_weekly {
    date week_start PK "KST 월요일"
    bigint author_id PK "tmi.users.id, FK 없음"
    int post_count
    int hidden_post_count
    bigint exposure_count
    bigint view_count
    bigint viewer_count
    int received_like_count
    int received_bookmark_count
    int received_comment_count
    int gained_follower_count
    int lost_follower_count
    int follower_count
    decimal engagement_rate "7,4 NULL"
    decimal engagement_change_ratio "7,4 NULL"
    tinyint engagement_up_streak_weeks
    tinyint active_week_count_8w
    tinyint history_week_count
    int sanction_count
    boolean is_suspended
    boolean is_virtual "NULL 모름"
    boolean is_final
    datetime computed_at
  }
  creator_reviews {
    bigint id PK
    date week_start
    bigint author_id
    varchar decision "approved/held"
    varchar note "500"
    bigint reviewer_id FK "tmi.users.id"
    varchar idempotency_key UK "36"
    datetime created_at
  }
  creator_weekly ||--o{ creator_reviews : "week_start, author_id (논리)"
```

| 표 | 성격 | 인덱스 | 쓰는 쪽 |
| --- | --- | --- | --- |
| `creator_weekly` | 통계 표. FK 없음(다른 집계 표와 같음) | PK(week_start, author_id), IDX(week_start, active_week_count_8w, engagement_change_ratio), IDX(author_id, week_start) | Spark만 씀, 앱은 읽기 |
| `creator_reviews` | 운영자 표. 추가만, 마지막 행이 현재 결정 | UK(idempotency_key), IDX(week_start, author_id, created_at) | 관리자 앱이 씀(+ `admin_audit_logs`) |

- **적재:** Gold 주 하나를 읽어 한 트랜잭션에서 `DELETE ... WHERE week_start = :w` → `INSERT`(`save_checks`의 방식). 다시 돌려도 같음. 확정 주가 들어오면 잠정 행을 대체. 365일 지난 주는 같은 작업이 지움.
- 로컬 x50에서도 한 주 5,500행이라 드라이버로 모아 넣어도 됨.
- 함께 바꿀 것: `aggregation_freshness`에 `creator_weekly`, `dq_checks`에 `DQ-CR01~04`, `data_assets` 등록(CI 검사), `metric_definitions`에 반응률·꾸준함 정의, 로컬 `infra/local/grants.sql`의 운영자 표 목록에 `creator_reviews`.
- 마이그레이션 번호는 develop의 마지막이 025이므로 다음 빈 번호. ERD, `database/schema`, ORM, 테스트를 같은 PR에서 맞춤(승인 뒤).

**이 표가 쓰일 API와 화면 (Phase 6)**

| API | 권한 | 용도 |
| --- | --- | --- |
| `GET /api/admin/creators?week=&sort=consistency\|engagement_change\|follower_net&min_active_weeks=&hide_sanctioned=&limit=&cursor=` | Staff | 주간 후보 목록. `is_final`, `metric_version`, `quality_warning` 함께 |
| `GET /api/admin/creators/{author_id}?weeks=12` | Staff | 작성자의 주별 추이 |
| `POST /api/admin/creators/{author_id}/reviews` (`Idempotency-Key`) | 운영자 | 승인·보류(CRG-F3). 자동 보상 없음 |
| `GET /api/admin/creators/reviews?week=` | Staff | 그 주의 결정 목록 |

화면: `services/admin/frontend/src/views/admin/pages/creators.vue`, `서비스 통계` 메뉴. 목록(정렬·필터, 숨긴 글·제재 표시), 작성자 추이, 승인·보류 버튼.

## 6. 기술 선택

| 결정 | 고른 것 | 대안과 버린 이유 |
| --- | --- | --- |
| 계산 위치 | 기존 Spark 배치(YARN) | MariaDB 직접 집계: 노출·열람이 DB에 없고, 1주 비용이 전체 이력에 비례(측정). MongoDB: 30일 TTL. 스트리밍: 주간 지표라 불필요 |
| 작성자 붙이기 | 레이크에서 `post_authors` 결합 | 이벤트에 `author_id` 추가: 버전 변경, 배포 순서 위험, 과거 이벤트는 못 고침 |
| 팔로워 수 | DB 하루 사본 + 항등식 | 이벤트만: 차단·탈퇴 삭제를 못 셈. CRG-F1은 이유 분리용으로 뒤로 |
| DB 읽기 | 드라이버에서 SQLAlchemy로 읽어 `createDataFrame`(`ad_mart` 방식) | Spark JDBC: 커넥터 jar 배포가 추가로 필요 |
| 저장 형식 | Parquet + `dt` 폴더 | Iceberg: [hive.md](../data/hive.md)에서 추후 후보로 둠 |
| 적재 | 주 단위 DELETE+INSERT | REPLACE: 줄어든 작성자의 옛 행이 남음 |
| 일정 | 월요일 lake_daily 뒤(06:30 제안). 다른 날에는 바로 끝냄 | 매일: 같은 결과를 7번 만듦 |

## 7. 한계

- 주말 팔로워 수는 월요일 05:20 뒤의 사본에서 `followed_at < 주말`인 행을 셈. 월요일 00:00~사본 시각 사이에 지운 팔로우는 남아 있는 것으로 보이지 않아 그만큼 적게 셈 [가정: 새벽이라 작음, DQ-CR04로 잼].
- 사본을 켜기 전의 주는 `follower_count`, `lost_follower_count`를 NULL로 둠. 과거 상태는 되살릴 수 없음.
- `history_week_count < 8`인 동안 꾸준함은 잠정. 첫 완전한 주의 일정은 9장.
- 운영 데이터 규모는 이 문서에서 재지 않았음. 로컬 측정과 외삽은 [기록](creator-growth-phase1-record.md)에 구분해 둠.

## 8. 요청서 5(`fact_member_day`, PR #430)와 겹치는 것

| 항목 | #430 지금 | 맞출 것 |
| --- | --- | --- |
| 글 작성자 | 실행마다 `SELECT id, author_id FROM tmi.posts`를 임시 뷰로 | 공용 `clean/post_authors`를 둘 다 읽음 |
| 받은 반응 | `RECEIVED` SQL: 자기 반응 포함, 북마크 없음, 좋아요는 건수 | 받은 활동을 붙이는 함수를 `mart.py` 한 곳에 두고 일(회원)·주(작성자)로 묶기만 다르게. 자기 반응 제외, 좋아요 기준 통일 |
| 회원·가상 회원 | `raw/members_db`, `VIRTUAL_MEMBERS_PATH` | 공용 Silver로. `suspended_until` 추가 |
| 새 팔로워 | `relations` target | 같음 |

**#430이 먼저 머지되면 그 뒤에 공용화하고, 아니면 #430 작성자와 Phase 2 범위를 먼저 합의해야 함.**

## 9. Phase 2~8 계획

| Phase | 할 일 | 먼저 끝나야 할 것 | 확인 | 승인 |
| --- | --- | --- | --- | --- |
| 2. 원천 준비 | 공용 DB 사본 단계(`db_posts`, `db_follows`, `db_moderation_actions`, `members_db` 확장), 운영 GRANT 문서 | #430 공용화 합의, 요청서 6 머지 | 로컬 Spark에서 사본 행 수 = DB 행 수, 다시 돌려도 사본이 안 바뀜 | **운영 DB GRANT**(posts.author_id, follows, users.suspended_until, tmi_admin.moderation_actions SELECT) |
| 3. Silver | `post_authors`, `follow_edges`, `virtual_members`, `moderation_actions` | 2 | 작성자 못 찾은 활동 비율, 키 중복 0 | 없음 |
| 4. Gold | `creator_weekly.py`(받은 활동 공용 함수 + 주 묶기 + 롤링), `DQ-CR01~04`, 시험(pytest, Spark 있을 때) | 3 | 4.3의 검사, 같은 주 두 번 실행 시 결과 같음, 늦은 기록 넣고 다시 돌리기 | 없음 |
| 5. 관리자 표 | 마이그레이션(5장), ERD·schema·ORM·`data_assets`, 적재 단계 | 4 | 격리 MariaDB에서 새 설치와 업그레이드 각각, 재적재 시 행 수 같음 | **DB 구조 변경**, 운영 적용 |
| 6. API·화면 | 5장의 API 4개, `creators.vue`, 감사 로그 | 5 | API 시험, 권한 시험, 화면 단위 시험 | 없음(기능 PR) |
| 7. CRG-F1 (선택) | 차단·탈퇴에서 `follow.removed` v2(`reason`) | 6 이후 필요할 때 | 컨슈머가 v1·v2 모두 받는지, lake `KNOWN`에 v2 | **이벤트 버전 변경**, 배포 순서(컨슈머 → 레이크 → 백엔드) |
| 8. AI-ready | `creator_growth_training`, `_card.json` | 확정 12주 | 6장 조건, 기준 주 뒤 값이 특징에 없음 | 학습 자료 접근 권한 |

- 운영 반영(Spark 배포, 예약, 운영 DB)은 각 Phase에서 따로 승인. 이 문서는 아무것도 바꾸지 않음.
- 일정 [가정: 12월 30일 첫 레이크 실행이 성공하고 그 전 6일의 Kafka 기록이 남아 있음]: 첫 완전한 주 2026-12-28(월)~2027-01-03, 잠정 01-04, 확정 01-11. 꾸준함 8주가 다 차는 주 2027-02-15. 학습 자료에 필요한 12주 확정은 2027-03-29 이후.

## 10. 담당자가 정할 것

1. 공용화 방식: #430의 `RECEIVED`·작성자 읽기를 공용 함수와 `clean/post_authors`로 바꿀지, 누가 언제 할지.
2. 팔로워 감소를 DB 사본 항등식으로 셀지(추천), CRG-F1을 이번에 같이 할지.
3. 운영 DB GRANT 4건 승인 여부와 시점.
4. 받은 좋아요를 건수로 셀지 고유 (회원, 글) 쌍으로 셀지.
5. 반응률 분모(노출 / 본 사람), 노출 100 기준, 비회원 노출 포함 여부.
6. "4주 대비 변화"와 "4주째 오름" 가운데 무엇을 쓸지(둘 다 저장 제안).
7. 꾸준함 기준(8주 중 6주). 로컬 데이터에서는 작성자 110명 중 90명이 6주 이상이라 거의 거르지 못함(가상 회원이 대부분이라 추정).
8. 가상 회원 판별: 명단(추천) / `session_id` 접두사 / DB 열. 반응한 쪽의 가상 회원도 뺄지.
9. `creator_weekly`·`creator_reviews` 마이그레이션 승인, 후보 목록을 볼 역할.
10. 광고주 프로필(`business_profiles`)의 글을 셀지.
