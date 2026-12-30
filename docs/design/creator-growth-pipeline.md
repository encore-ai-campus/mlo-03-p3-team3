# 작성자 주간 성장 파이프라인 설계 (Phase 1, 초안)

이 문서는 첫 설계와 당시의 미결 사항을 보존합니다. 구현은 [사본과 주간 집계](../../data-pipelines/transforms/CREATOR_WEEKLY.md), [4단계 측정](creator-growth-phase4-record.md), [관리자 표 게시](creator-growth-admin-serving.md), [조회와 심사 API](creator-growth-admin-api.md) 순서로 확인하세요.

- ID: TMI-CRG-P1 · 작성일 2026-12-29 · 상태: proposed
- 근거: 이슈 #433, [요청서 6](../planning/data-requests/06-creator-growth.md)(PR #426, 초안), [측정과 기록](creator-growth-phase1-record.md), [Phase 2 원천 확인](creator-growth-phase2-record.md), [Phase 3 작성자 붙이기](creator-growth-phase3-record.md)
- 범위: 현황, 지표 정의, 빈 곳, 표 설계, 관리자 표 초안, Phase 2~8 계획. **구현 코드, 마이그레이션 적용, 운영 변경은 없음**
- 2026-12-29 개정: 표 규칙([table-rules.md](../data/table-rules.md))과 리뷰(PR #434, #426), 담당자 결정을 반영. 새 Bronze·Silver 표를 모두 없애고 요청서 1·3·5의 표를 읽음
- 표기: **[사실]** 코드·문서·로컬 측정으로 확인함, **[가정]** 확인하지 않음, **[질문]** 담당자가 정할 것

## 1. 지금 있는 것

기준은 `origin/develop` a54d04c와 열린 PR #426, #429(요청서 1), #430(요청서 5)입니다.

```mermaid
flowchart LR
  K["Kafka 토픽 4개"] -->|lake_daily 05:20| R["/raw/events (30일)"]
  DB["MariaDB tmi, tmi_ads, tmi_admin"] -->|"ad_mart, db_daily(#429), member_retention(#430), 요청서 3"| RD["/raw/db_* (planned 포함)"]
  R --> C["/clean 15개 (180일)"]
  RD --> C2["/clean/ad_catalog, posts, follows, users"]
  C --> CW["/mart/fact_creator_week (planned)"]
  C2 --> CW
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
| 회원 사본 | `raw.db_users` → `clean.users`(회원만, KST 가입일, 상태, `is_virtual`, `suspended_until`). 옛 이름 `members_db`는 `retiring` | [회원 일별 배치](../../data-pipelines/transforms/MEMBER_RETENTION.md) |
| 글·팔로우 사본 | `raw.db_posts` → `clean.posts`(`author_id`, `post_status`, 광고 글 포함), `raw.db_follows` → `clean.follows`. `db_daily`가 매일 05:50 | `tables.json`(`planned`), 이슈 #429 |
| 조치 사본 | `raw.db_moderation_actions`. 2026-12-30 담당자 결정으로 이 작업(`creator_weekly`)이 만듦 | `tables.json`, `CREATOR_WEEKLY.md` |
| 작성자 표 | `mart.fact_creator_week`, `ai.creator_growth_training`이 `planned`(작업 `creator_weekly`) | `tables.json` |
| Spark 권한 | `tmi.posts`는 `id, status, created_at, updated_at, deleted_at`만 | `LAKE_DAILY.md` 켜기 |
| 팔로우 삭제 | 차단(`block`)은 양방향 팔로우를, 탈퇴(`withdraw`)는 그 회원의 팔로우를 지우지만 `follow.removed`는 언팔로우만 냄 | `services/sns/backend/tmi_sns/modules/social/service.py` `block`, `remove_follows_of`, `unfollow` |
| 숨김 | 관리자 조치가 `post.hidden`/`post.restored`를 Outbox에 씀 | `services/admin/.../admin/actions/service.py` `change_post` |
| 자기 반응 | `like()`는 자기 글을 막지 않음. 로컬 데이터의 자기 좋아요 0건, 자기 글 댓글은 최근 8주 댓글의 26.7% | `posts/service.py` `like`, [측정 기록](creator-growth-phase1-record.md#데이터-분포) |
| 광고 글 | `posts.status = 'ad'`(CHECK에 있음, ERD에는 없음). 이벤트를 내지 않음 | `lake_daily.py` `created_in_db` |
| 작성자 화면 | 없음. 통계 API는 `/api/admin/...`, 화면은 `views/admin/pages/*.vue`, 메뉴 `서비스 통계` | `modules/admin/router.py`, `sections.js` |

## 2. 지표 정의와 원천

공통 규칙

- 한 주는 한국 시간 월요일 00:00~일요일 24:00. `dt`는 그 주의 월요일.
- 작성자는 `clean.posts`의 `author_id`로 붙임(4장). 활동은 `acts()`를 그대로 쓰고, 받은 반응은 요청서 5와 함께 쓰는 함수 하나로 셈(8장).
- **자기 글에 한 활동은 모든 받은 지표에서 뺌.** 요청서 5도 같음(담당자 결정). 빼기 전 합계와 뺀 수는 품질 검사에 남김.
- 광고 글(`post_status = 'ad'`)과 운영자가 쓴 글은 뺌. 운영자는 `clean.users`에 없으므로 작성자가 `clean.users`에 없으면 뺌. 광고주 프로필(`business_profiles`)의 일반 글은 셈(담당자 결정).
- **가상 회원은 실제 회원처럼 셈(담당자 결정).** 작성자로도, 반응한 회원으로도 거르지 않음. `is_virtual`은 참고 열로만 둠. 시험 회원(`fake()`, DB에 없는 번호)은 `acts()`가 이미 뺌.
- **노출·열람·본 사람은 회원의 것만 셈(담당자 결정).** 비회원(`user_id IS NULL`)은 뺌.
- 지운 글도 그 주에 받은 것은 셈. DB에 없는 글(`absent`)은 `post_daily`와 같게 뺌.

| 지표 (Gold 열) | 정의 | 원천 | 비고 |
| --- | --- | --- | --- |
| 쓴 글 `post_count` | 그 주 `post.created` 수. `captured` 제외 | `clean.post_changes` | `fact_member_day.post_count`와 같은 뜻 |
| 노출 `received_exposure_count` | 회원에게 받은 피드 3곳(`home_recommended`, `home_latest`, `home_following`)의 `post.exposed` | `clean.post_exposures` | `post_detail`은 뺌. `fact_member_day.exposure_count`(본 노출)와 뜻이 달라 이름을 바꿈(T5) |
| 열람 `received_view_count` | 회원에게 받은 `post.viewed` | `clean.post_views` | 위와 같은 이유로 `received_` |
| 본 회원 `viewer_count` | 노출(피드)·열람한 회원의 주 단위 고유 수 | 위 두 표 | **주끼리 더하지 않음** |
| 받은 좋아요 `received_like_count` | 그 주 `like.added`의 **고유 (회원, 글) 쌍** 수(담당자 결정) | `clean.reactions` | 껐다 켜기 반복으로 늘리는 것을 막음 |
| 받은 북마크 `received_bookmark_count` | 위와 같음, `bookmark.added` | `clean.reactions` | 로컬 데이터는 0건 |
| 받은 댓글 `received_comment_count` | 남이 쓴 `comment.created`(답글 포함) | `clean.comment_changes` | 나중에 지운 댓글도 셈 |
| 새 팔로워 `received_follow_count` | 그 주 `follow.created`(followee = 작성자) | `clean.relations` | `fact_member_day`와 같은 이름·뜻. 같은 주에 다시 끊어도 셈 |
| 반응률 `engagement_rate` | (좋아요 + 북마크 + 받은 댓글) ÷ `received_exposure_count`. 노출 < 100이면 NULL(담당자 결정) | 위 열 | |
| 주말 팔로워 `follower_count` | 그 주 일요일 24:00에 있던 팔로우 수 | `clean.follows`(다음 월요일 사본) | 사본 시각까지의 삭제 오차는 7장 |
| 잃은 팔로워 `lost_follower_count` | 지난주 `follower_count` + 새 팔로워 − 이번 주 `follower_count` | 위 두 값 | 차단·탈퇴 삭제도 잡힘. 이유별 분리는 CRG-F1 |
| 4주 변화 `engagement_change_ratio` | 이번 주 반응률 ÷ 직전 4주 반응률(4주 반응 합 ÷ 4주 노출 합). 가입 후 관측 가능한 확정 주 4개, 그 기간 회원 노출 합 100회 이상, 양쪽의 양수 반응률이 필요 | Gold 지난 4주 완료 정보와 원시 집계 | 관측 주에서 작성자 행이 없으면 활동 0 |
| 연속 상승 `engagement_up_streak_weeks` | 반응률이 전주보다 오른 연속 주 수. 어느 주의 반응률이 NULL이면 0부터 다시 | Gold 지난 주 | 요청서 시나리오의 "4주째 오르는" |
| 꾸준함 `active_week_count_8w` | 이번 주 포함 최근 8주 중 `post_count > 0`인 주 수 | Gold 지난 7주 | 이력이 8주보다 짧으면 `history_week_count`로 표시 |
| 숨긴 글 `hidden_post_count` | 그 주 `post.hidden` 이벤트를 받은 작성자의 글 수(고유 글) | `clean.post_changes` | 글을 쓴 주가 아니라 숨긴 주에 셈 |
| 제재 `sanction_count` | 그 주 작성자·작성자 글·댓글이 대상인 `warn/hide/suspend` 수 | `raw.db_moderation_actions` + `clean.posts`, `comment_changes` | 이벤트에 `target_type`이 없어 사본이 필요(3장) |
| 정지 `is_suspended` | 주말에 정지 상태였는지 | `clean.users`(다음 월요일 사본) | 7장 한계 |
| 가상 회원 `is_virtual` | 작성자가 가상 회원인지 | `clean.users.is_virtual` | 참고용. 거르지 않음 |

## 3. 빈 곳과 선택지

| 빈 곳 | 선택지 | 결정 |
| --- | --- | --- |
| **반응 이벤트에 작성자 없음** | A. 이벤트에 `author_id` 추가(버전 올림) B. 레이크에서 `post_id`로 붙임 | **B.** 작성자는 바뀌지 않아 붙이기만 하면 됨. 이벤트 버전 변경과 배포 순서 위험이 없음 |
| **`post_changes` 보존(Bronze 30일, Silver 180일)과 Spark 권한** | A. Silver 보존을 늘림 B. 글의 하루 사본 C. #430처럼 매번 JDBC | **B를 요청서 1의 `clean.posts`로.** 새 표를 만들지 않음(T1, 리뷰 반영). 열 단위 GRANT `tmi.posts.author_id`는 #429와 함께 필요 |
| **차단·탈퇴로 지운 팔로우** | A. CRG-F1: `follow.removed`에 `reason` 추가 B. 팔로우 하루 사본으로 항등식 C. 둘 다 | **B를 요청서 1의 `clean.follows`로.** CRG-F1은 이유별로 나눌 때만 |
| **자기 반응** | A. 셈 B. 뺌 | **B, 요청서 5도 같게(담당자 결정).** 로컬 자기 댓글 비율 26.7% |
| **광고 글과 운영자** | A. `post_status='ad'`, 운영자 작성자 제외 B. 광고주 프로필까지 제외 | **A(담당자 결정).** `is_ad`는 `post_status`로 알 수 있어 열을 더하지 않음 |
| **가상 회원** | 거를지 | **거르지 않음(담당자 결정).** `clean.users.is_virtual`을 참고 열로만 씀. 별도 명단 표를 만들지 않음 |
| **제재 이벤트에 대상 종류 없음** | A. `moderation.action_applied`에 `target_type` 추가 B. 조치 하루 사본 | **B. `raw.db_moderation_actions`를 이 작업(`creator_weekly`)이 뜸**(2026-12-30 담당자 결정. 요청서 3도 읽음). 정지 만료는 이벤트가 없어 `clean.users`의 상태를 씀 |
| MongoDB `user_activities` 30일 TTL | 원천으로 쓰지 않음 | `/clean`만 씀 |

## 4. 표 설계

**새 Bronze·Silver 표는 없음.** `verify_lake_tables.py --find`로 찾은 표를 읽기만 함. 새로 만드는 것은 이미 `planned`로 등록된 Gold·AI-ready 두 개뿐.

| 단계 | 표 | 결정 | 만드는 작업 | 이 작업이 쓰는 열 |
| --- | --- | --- | --- | --- |
| Silver | `clean.posts` | 활용 | `db_daily`(#429) | `post_id`, `author_id`, `post_status`. 최신 `dt` 한 벌 |
| Silver | `clean.follows` | 활용 | `db_daily`(#429) | 팔로우한 회원, 받은 회원, 팔로우한 시각(`created_at`) |
| Silver | `clean.users` | 활용 | `member_retention`(#430 후속) | `user_id`, `status`, `joined_date`, `is_virtual`, `suspended_until`(NULL 허용) |
| Bronze | `raw.db_moderation_actions` | 신규(담당자 결정) | `creator_weekly` | `id`, `action_type`, `target_type`, `target_id`, `created_at` |
| Silver | `post_exposures`, `post_views`, `reactions`, `comment_changes`, `relations`, `post_changes` | 활용 | `lake_daily` | 기존 열 |
| Gold | `mart.fact_creator_week` | 신규(`planned`) | `creator_weekly` | 4.1 |
| AI-ready | `ai.creator_growth_training` | 신규(`planned`) | `creator_weekly` | 4.2 |

**#429에 요청할 열:** 없음. `clean.posts`의 `author_id`, `post_status`(광고 글 포함)와 `clean.follows`의 팔로우한 시각이면 충분함. `is_ad`는 `post_status = 'ad'`로 알 수 있음. 다만 두 가지를 확인받아야 함: ① `clean.follows`에 팔로우한 시각(`created_at`)이 들어가는지, ② `db_daily`가 매일 사본을 남기는지(지난 월요일 사본으로 지난주 팔로워 수를 다시 셀 수 있어야 확정 주를 같은 값으로 다시 만들 수 있음).

**원천 확인:** `raw.db_moderation_actions`에 위 5개 열이 있는지, `clean.users`에 운영자가 빠지고 일요일 사본이 완료됐는지 확인한다.

### 4.1 Gold (`/mart/fact_creator_week`)

- 한 행: 작성자 한 명의 한 주. 그 주에 글을 썼거나 받은 활동·팔로워 변화가 있는 회원만(CRG-D1). 키 `dt`(월요일), `author_id`. 365일.
- 열: [데이터 사전](../data/gold-dictionary.md#martfact_creator_week)(PR #426에서 함께 고침). 횟수는 BIGINT, 비율 DECIMAL(7,4), 주 수 INT.
- **잠정과 확정:** 월요일 M에 직전 주(W = M−7)를 잠정으로, 그 전 주(W−7)를 확정(`is_final=true`)으로 다시 만듦. lake_daily가 7일까지 늦은 기록을 다시 넣으므로 W의 일요일 기록은 M+7 05:20 실행에서 닫힘.
- **순서:** 확정 주를 먼저 게시하고 그 값을 읽어 잠정 주의 4주·8주 지표를 계산. 새 결과는 주 전체를 임시 경로에 쓰고 검증한 뒤 공개한다. 독자는 [완료 정보](../../data-pipelines/transforms/CREATOR_WEEKLY.md#gold-완료-정보)에 적힌 하나의 게시본을 사용한다.
- **멈춤 조건:** 그 주 7일의 `clean.events`와 읽는 원천의 `_SUCCESS`를 확인. 그 주의 일요일 `clean.follows`·`clean.users` 사본과 일요일 이후 `clean.posts` 사본이 필요. 해당 주의 일별 중요 검사 실패도 [4.3](#43-작성자-주간-품질-검사)에 따라 중단.

### 4.2 AI-ready (`/ai/creator_growth_training/v=<날짜>`)

요청서 6장 그대로. 확정 주만, 작성자 단위로 학습·평가 분리, `_card.json`. **가상 회원도 빼지 않고** 비율을 `_card.json`에 적음. `ad_training.py`의 구조와 [공통 열](../data/gold-dictionary.md#4-ai-ready-표)을 따름. 12주 확정이 쌓인 뒤(9장 일정).

### 4.3 작성자 주간 품질 검사

주간 검사 결과는 게시본의 완료 정보에 저장한 뒤 `dq_checks`와 `dq_check_runs`에도 월요일 날짜로 반영한다. 발생일 7일과 마지막 수신일에서 lake_daily 중요 검사(`DQ-U03`·`DQ-C03`·`DQ-C04`)를 모두 확인한다. 마지막 수신일의 최신 실행 자체와 그 실행 동안 기록된 검사까지 통과해야 게시한다.

| 검사 | 관측값과 기준 | 등급 |
| --- | --- | --- |
| `DQ-CR01` | `(dt, author_id)` 중복 행 0 | critical |
| `DQ-CR02` | 제외하기 전 글 활동, 글 작성, 신규 팔로우의 종류별 건수가 같은 주 `acts()`와 모두 일치 | critical |
| `DQ-CR03` | 작성자를 찾지 못한 글 활동 비율 ≤ 1% | warning |
| `DQ-CR04` | 작성자 번호 순 최대 20명의 주말 팔로워 수를 Gold에 사용한 동일 일요일 `clean.follows` 사본과 컷오프로 독립 집계해 비교. 불일치 인원 0 | warning |

팔로워 검사는 동일 사본의 Gold 집계 정확도를 확인한다. 주말 24:00 이후 사본을 뜨기 전에 끊긴 관계는 사본에도 없어 이 검사로 복구할 수 없다. `post_daily`로 교차 검증할 때는 상세 노출·비회원·비회원 계정·사본에 없는 글에 대해 양쪽의 범위를 먼저 맞춘다.

## 5. 관리자 제공 표와 API (Phase 5·6)

- [Phase 5 제공 표](creator-growth-admin-serving.md)는 `tmi_admin.creator_weekly`, `creator_reviews`, `creator_weekly_publications`의 승인된 스키마와 주 단위 게시·복구·보존을 정의한다. 주 게시 상태는 검증된 빈 주와 미게시 주를 구분한다. [ERD §10.3](erd.md#103-계정-성장-분석-제공-표)을 함께 확인한다.
- [Phase 6 API](creator-growth-admin-api.md)는 목록·상세·심사 쓰기·이력 조회의 요청/응답과 권한, 오류, 감사, 동시 요청·재시도 규칙을 정의한다. [Draft #508의 13개 항목](creator-growth-admin-api.md#4-draft-508-항목별-응답과-적응)과 [남은 결정 및 검증 사례](creator-growth-admin-api.md#5-남은-결정과-검증-사례)를 포함한다.

## 6. 기술 선택

| 결정 | 고른 것 | 대안과 버린 이유 |
| --- | --- | --- |
| 계산 위치 | 기존 Spark 배치(YARN) | MariaDB 직접 집계: 노출·열람이 DB에 없고, 1주 비용이 전체 이력에 비례(측정). MongoDB: 30일 TTL. 스트리밍: 주간 지표라 불필요 |
| 작성자 붙이기 | 레이크에서 요청서 1의 `clean.posts` 결합 | 이벤트에 `author_id` 추가: 버전 변경, 배포 순서 위험, 과거 이벤트는 못 고침 |
| 팔로워 수 | 요청서 1의 `clean.follows` + 항등식 | 이벤트만: 차단·탈퇴 삭제를 못 셈. CRG-F1은 이유 분리용으로 뒤로 |
| DB 읽기 | 집계와 팔로워 표본 비교는 기존 레이크 사본을 사용. DB 연결은 제재 사본, 일별 실행 확인, 품질 기록에 사용 | 글·팔로우·회원 사본을 다시 만드는 별도 배치는 T1과 겹침 |
| 저장 형식 | Parquet + `dt` 폴더 | Iceberg: [hive.md](../data/hive.md)에서 추후 후보로 둠 |
| 적재 | 주 단위 DELETE+INSERT | REPLACE: 줄어든 작성자의 옛 행이 남음 |
| 일정 | 월요일 lake_daily(05:20)와 db_daily(05:50) 뒤(06:30 제안). 다른 날에는 바로 끝냄 | 매일: 같은 결과를 7번 만듦 |

## 7. 한계

- 주말 팔로워 수는 월요일 05:50 `clean.follows` 사본에서 주말 이전에 만든 관계를 센다. 월요일 00:00부터 사본 시각까지 지워진 관계는 사본에 남지 않는다.
- 정지가 주말 24:00까지 유효했는지 `clean.users`의 상태와 만료 시각으로 판정한다. 사본을 만들기 전에 상태 자체가 바뀌면 당시 상태는 복구할 수 없다.
- 이번 주 팔로워 사본은 필수다. 직전 사본이 없거나 팔로워 손실 항등식이 음수면 잃은 수는 NULL이며 음수 건수는 완료 정보에 기록한다.
- `history_week_count < 8`인 동안 꾸준함은 잠정. 첫 완전한 주의 일정은 9장.
- 운영 데이터 규모는 이 문서에서 재지 않았음. 로컬 측정과 외삽은 [기록](creator-growth-phase1-record.md)에 구분해 둠.

## 8. 요청서 5(`fact_member_day`, PR #430)와 함께 쓰는 것

| 항목 | #430 지금 | 맞출 것 |
| --- | --- | --- |
| 글 작성자 | 실행마다 `SELECT id, author_id FROM tmi.posts`를 임시 뷰로 | 둘 다 `clean.posts`를 읽음 |
| 받은 반응 | `RECEIVED` SQL: 자기 반응 포함, 북마크 없음, 좋아요는 건수 | **받은 반응을 세는 함수 하나를 `mart.py`에 두고 둘 다 부름(T7).** 함수는 활동마다 (받은 회원, 종류, 날짜) 한 행을 주고, 묶는 단위(하루·회원, 한 주·작성자)만 각자 다름. 자기 반응은 **둘 다 뺌**(담당자 결정). 좋아요·북마크는 묶는 기간 안의 고유 (회원, 글) 쌍 |
| 회원 | 옛 `raw.members_db`와 `clean.members_db` | `raw.db_users`와 `clean.users` |
| 가상 회원 | `VIRTUAL_MEMBERS_PATH` 명단 | `clean.users.is_virtual` 하나. 이 작업은 거르지 않음 |
| 새 팔로워 | `relations` target | 같음, 이름도 `received_follow_count` |

- 하루 고유 쌍을 7일 더한 값과 한 주 고유 쌍은 다를 수 있음(같은 쌍이 다른 날 다시 켜면). 그래서 주 값은 `fact_member_day`를 더하지 않고 함수에서 바로 셈.
- 요청서 5의 GRW-D2는 시험 회원과 자기 반응 행을 먼저 뺀 뒤 좋아요·북마크의 고유 (회원, 글) 쌍과 댓글·팔로우의 생성 이벤트를 팩트와 비교한다.
- 공용 함수는 Phase 2에서 만들고 #430의 `RECEIVED`를 그것으로 바꿈. #430이 먼저 머지되면 그 뒤 PR로 바꿈.

## 9. Phase 2~8 계획

| Phase | 할 일 | 먼저 끝나야 할 것 | 확인 | 승인 |
| --- | --- | --- | --- | --- |
| 2. 공용 함수 | 받은 반응을 세는 함수(`mart.py`), #430의 `RECEIVED`를 이것으로 바꿈(자기 반응 제외) | #430 담당과 합의, 요청서 6 머지 | 같은 날 두 표의 받은 좋아요·댓글·팔로우 합이 같음, 자기 반응 0 | 없음 |
| 3. 원천 확인 | 새 표 없음. `clean.posts`·`follows`(#429), `clean.users`(#430), `raw.db_moderation_actions`(요청서 3)가 쌓이는지 확인 | 각 담당의 작업 | 작성자 못 찾은 활동 비율, 사본 행 수 = DB 행 수 | **운영 DB GRANT**는 각 사본 담당이 받음(`tmi.posts.author_id`, `tmi.follows`, `tmi_admin.moderation_actions`) |
| 4. Gold | `creator_weekly.py`(공용 함수 + 주 묶기 + 롤링), `DQ-CR01~04`, 표 목록을 `built`로, 시험(pytest, Spark 있을 때) | 2, 3 | 4.3의 검사, 같은 주 두 번 실행 시 결과 같음, 늦은 기록 넣고 다시 돌리기 | 없음 |
| 5. 관리자 표 | 마이그레이션(5장), ERD·schema·ORM·`data_assets`, 적재 단계 | 4 | 격리 MariaDB에서 새 설치와 업그레이드 각각, 재적재 시 행 수 같음 | 설계 승인 완료, 운영 적용은 별도 소유자 승인 |
| 6. API·화면 | 5장의 API 4개, `creators.vue`, 감사 로그 | 5 | API 시험, 권한 시험, 화면 단위 시험 | 없음(기능 PR) |
| 7. CRG-F1 (선택) | 차단·탈퇴에서 `follow.removed` v2(`reason`) | 6 이후 필요할 때 | 컨슈머가 v1·v2 모두 받는지, lake `KNOWN`에 v2 | **이벤트 버전 변경**, 배포 순서(컨슈머 → 레이크 → 백엔드) |
| 8. AI-ready | `creator_growth_training`, `_card.json` | 확정 12주 | 6장 조건, 기준 주 뒤 값이 특징에 없음 | 학습 자료 접근 권한 |

- 운영 반영(Spark 배포, 예약, 운영 DB)은 각 Phase에서 따로 승인. 이 문서는 아무것도 바꾸지 않음.
- 일정 [가정: 12월 30일 첫 레이크 실행이 성공하고 그 전 6일의 Kafka 기록이 남아 있음]: 첫 완전한 주 2026-12-28(월)~2027-01-03, 잠정 01-04, 확정 01-11. 꾸준함 8주가 다 차는 주 2027-02-15. 학습 자료에 필요한 12주 확정은 2027-03-29 이후.

## 10. 정한 것과 남은 것

**정함(2026-12-29, 담당자)**

- 가상 회원은 모든 지표와 후보에서 실제 회원처럼 셈. `is_virtual`은 참고 열.
- 좋아요·북마크는 고유 (회원, 글) 쌍. 반응률 분모는 회원에게 받은 노출, 노출 < 100이면 비움. 비회원 노출은 넣지 않음.
- 4주 변화와 연속 상승 주 수를 둘 다 저장.
- 광고주 프로필의 일반 글은 셈. `status = 'ad'` 글은 뺌.
- 요청서 5의 받은 반응도 자기 반응을 뺌. 공용 함수로 Phase 2에서 만듦.
- 리뷰 반영: `clean.posts`, `clean.follows`, `clean.users`, `raw.db_moderation_actions`를 읽고 새 Bronze·Silver 표를 만들지 않음.

### Phase 5·6 소유자 결정 (2026-12-30)

- [설계 문서 PR #512](https://github.com/encore-ai-campus/mlo-03-p3-team3/pull/512)에서 주별 게시 상태 표와 주간 지표·심사 표의 스키마를 승인했다. 마이그레이션은 후속 구현 PR에서 작성하고, 031은 구현 시 재확인할 미예약 후보다. 운영 적용은 별도 소유자 승인을 받는다.
- `admin`·`operator`·`analyst`는 조회할 수 있고, `admin`·`operator`는 확정 주를 심사할 수 있다. 작성자는 현재 핸들과 닉네임을 표시하고, 심사자 핸들과 메모는 설계대로 운영자·관리자에게만 제공한다.
- 활동 주 기준은 요청 필터와 서버 기본값으로 설정할 수 있다. **최근 8주 중 6주는 잠정 검토값**이다. 운영 데이터의 활동 주 분포와 후보 규모를 확인한 뒤 운영 기본값을 결정한다.
- 재집계로 근거 지표가 바뀌면 기존 승인·보류와 판단 스냅샷을 보존하고 화면에 근거 변경을 표시한다. 지표는 주 종료 후 365일, 심사와 대응 감사 이벤트는 심사 시각부터 730일 보존한다.
- 같은 게시·심사 버전을 기준으로 제출한 동시 심사 중 한 건만 커밋한다. 필수 원천이나 중요 품질 검사가 미완료인 주는 기존 게시를 유지하고, 최초 게시 전이면 미게시로 남긴다.

**남은 것**

1. #429의 `clean.follows`는 `created_at`과 `captured_at`을 남기고 실행일 기준 KST 전날 사본을 쓴다. 운영 수집 이력과 사본 시각 오차는 [Phase 5 §1](creator-growth-admin-serving.md#1-근거와-상태)의 확인 범위를 따른다.
2. ~~요청서 3: `raw.db_moderation_actions`를 만들 작업과 시점~~ → 이 작업이 만듦(2026-12-30). 운영 GRANT 승인이 남음.
3. 요청서 5: 일요일 `clean.users` 완료와 옛 사본 [전환 절차](../../data-pipelines/transforms/MEMBER_RETENTION.md#배포-단계) 확인.
4. 보상 후보의 운영 기본값. 잠정 검토값인 6/8주는 기존 로컬 표본에서 작성자 110명 중 90명에게 해당했다.
5. Phase 4 Gold 연동과 원천 준비 상태 확인, 구현 시 번호 예약, 운영 스키마 적용 승인. [구현 전 확인 사항](creator-growth-admin-api.md#5-남은-결정과-검증-사례)을 확인한다.
6. CRG-F1을 할지(이유별 분리가 필요할 때만).
