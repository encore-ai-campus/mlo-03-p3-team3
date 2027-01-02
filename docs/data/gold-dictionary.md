# 데이터 사전: 골드와 AI-ready (초안)

`mart`와 `ai`에 있는 표, 그리고 실버 사전에 없는 관리용 표의 열입니다. 이름과 저장 규칙은 [메타데이터 관리 규칙](metadata.md)에, 이벤트에서 추출한 실버 열은 [`lake.py`의 `TABLES`](../../data-pipelines/transforms/lake.py)에 있습니다. 초기 설계는 [실버 데이터 사전](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/docs/bronze-silver-gold/docs/data/data-dictionary.md)(초안 브랜치)을 참고하세요.

| 표 | 한 행 | 겹치지 않아야 할 열 | 상태 |
| --- | --- | --- | --- |
| [`mart.user_daily`](#martuser_daily) | 활동한 회원 한 명의 하루 | `dt`, `user_id` | 전환 중 (`retiring`) |
| [`mart.post_daily`](#martpost_daily) | 활동이 있던 글 하나의 하루 | `dt`, `post_id` | 구현 |
| [`mart.session`](#martsession) | 이용 한 번 | `user_id`, `session_id`, `started_at` (회원은 회원 번호, 비회원은 세션 번호 사용) | 구현 |
| [`mart.fact_feed_impression`](#martfact_feed_impression) | 글이 화면에 한 번 보인 것 | `impression_id` | 구현 |
| [`mart.user_interest_daily`](#martuser_interest_daily) | 회원 한 명이 태그나 글쓴이 하나에 28일 동안 보인 관심 | `dt`, `user_id`, `interest_type`, `interest_id` | 구현 |
| [`mart.fact_search`](#martfact_search) | 첫 페이지를 받은 검색 한 번 | `search_id` | 구현 |
| [`mart.keyword_gap_daily`](#martkeyword_gap_daily) | 많이 찾지만 글이 적은 검색어의 하루 | `dt`, `keyword_id` | 구현 |
| [`mart.fact_safety_case`](#martfact_safety_case) | 안전 사건 한 건 | `incident_id` | 구현 |
| [`mart.fact_ad_impression`](#martfact_ad_impression) | 서버가 광고를 한 번 내보낸 것 | `impression_id` | 구현 |
| [`mart.ad_daily`](#martad_daily) | 소재 하나의 하루 | `dt`, `creative_id`, `is_virtual` | 구현 |
| [`mart.ad_fatigue_daily`](#martad_fatigue_daily) | 소재와 본 횟수의 하루 | `dt`, `creative_id`, `is_virtual`, `nth` | 구현 |
| [`mart.fact_member_day`](#martfact_member_day) | 회원 한 명의 하루. 활동이 없어도 있음 | `dt`, `user_id` | 구현 |
| [`mart.fact_creator_week`](#martfact_creator_week) | 작성자 한 명의 한 주 | `dt`, `author_id` | 구현 |

상태는 [표 목록](../../contracts/lake/tables.json)의 코드 기준입니다. `built`는 구현, `planned`는 예정, `retiring`은 전환 중입니다. 초기 초안에서 회원 일별·작성자 주별 팩트는 예정이었고 관심·검색·안전·광고 집계는 배포 전이었습니다. 배포 여부나 실제 적재 일자는 별도로 확인하세요. [요청서 6개](../planning/data-requests/)의 설계가 바뀌면 이 문서와 표 목록을 함께 수정하세요.

- `mart.user_daily`는 활동한 회원만 포함합니다. [전환 대상](../../data-pipelines/transforms/MEMBER_RETENTION.md#배포-단계)인 `mart.fact_member_day`는 활동이 없는 회원도 포함합니다.
- 일별·주별 파티션의 [기본 보존 기간](../../data-pipelines/transforms/lake.py)은 원본 30일, 실버 180일, 골드 365일입니다. AI 자료의 보존 기간은 [자료별로 정합니다](metadata.md#3-데이터베이스와-표-이름).
- `mart.experiment_daily`는 실험 하나의 하루 결과를 저장할 예정입니다. 표 목록에서 생성 작업과 키는 아직 정하지 않았습니다.

## 1. 모든 표에 같은 열

아래 표에서는 다시 적지 않습니다.

| 열 | 타입 | 뜻 |
| --- | --- | --- |
| `dt` | DATE | 일어난 날(한국 시간). 파티션 |
| `user_id` | BIGINT | 행동한 회원. 비회원이면 NULL. 개인정보 등급은 가명 |
| `is_virtual` | BOOLEAN | **가입해서 쓰는 가상 회원**인지. 새로 만드는 표에만 있음 |

`is_virtual`은 실버의 `is_simulated`와 다릅니다.

| | `is_simulated` | `is_virtual` |
| --- | --- | --- |
| 뜻 | DB에 없는 회원 번호로 만든 시험 기록 | DB에 있는 가상 회원의 기록 |
| 처리 | 골드에 넣지 않음 | 넣고 표시함. 학습과 광고 리포트에서는 뺄 수 있음 |
| 정하는 방법 | `session_id`와 회원 번호 | 같은 회원이 화면에서 남긴 기록의 `session_id`가 `feed0257`로 시작하는지. 앞뒤 날에 화면 기록이 없으면 NULL. 광고 표가 이렇게 하며, 다른 팩트도 같게 할지 정해야 함 |

## 2. 지금 있는 골드 표

### `mart.user_daily`

| 열 | 타입 | 뜻 |
| --- | --- | --- |
| `user_id` | BIGINT | 활동한 회원. 비회원은 넣지 않음 |
| `exposures`, `views`, `videos` | BIGINT | 본 글, 연 상세, 본 동영상 수 |
| `searches` | BIGINT | 검색 수 |
| `likes`, `bookmarks`, `follows` | BIGINT | 켠 수. 끈 것은 세지 않음 |
| `posts`, `comments` | BIGINT | 쓴 글과 댓글 수. 처음 옮긴 글은 뺌 |
| `first_at`, `last_at` | TIMESTAMP | 그날 첫 활동과 마지막 활동(UTC) |

### `mart.post_daily`

| 열 | 타입 | 뜻 |
| --- | --- | --- |
| `post_id` | BIGINT | 글 번호 |
| `exposures`, `views`, `videos` | BIGINT | 보인 수, 상세를 연 수, 동영상을 본 수 |
| `likes`, `bookmarks`, `comments` | BIGINT | 받은 좋아요, 북마크, 댓글 수 |
| `viewers` | BIGINT | 본 사람 수. 비회원은 `session_id`로 셈. **날짜끼리 더하지 않음** |

### `mart.session`

| 열 | 타입 | 뜻 |
| --- | --- | --- |
| `user_id` | BIGINT | 회원 번호. 비회원이면 NULL |
| `session_id` | STRING | 비회원만 있음. 회원이면 NULL |
| `started_at`, `ended_at` | TIMESTAMP | 첫 활동과 마지막 활동(UTC). 30분 이상 끊기면 새 이용 |
| `event_count` | BIGINT | 활동 수 |

세 표의 횟수 열은 `_count`로 끝나지 않습니다. 이미 쓰는 코드가 있어 그대로 두고, 새 표부터 규칙을 지킵니다.

## 3. 만들 팩트 표

이 절은 처음 요청한 팩트의 설계와 구현을 함께 설명합니다. 구현 여부는 위 표에서 확인하세요. 상태나 등급처럼 시간이 지나면 바뀌는 값은 **그때의 값**을 넣습니다. 지금 값으로 덮어쓰면 과거의 결과가 바뀝니다.

### `mart.fact_feed_impression`

[요청서 1](../planning/data-requests/01-feed-personalization.md) · 원천 `clean.post_exposures`, `feed_served`, `post_changes`, `post_views`, `reactions`, `comment_changes`, `relations`, `post_feedback`

| 열 | 타입 | 뜻 |
| --- | --- | --- |
| `impression_id`, `feed_request_id` | STRING | 노출 번호, 이 글을 고른 추천 요청의 번호 |
| `post_id`, `author_id` | BIGINT | 글, 글쓴이 |
| `exposed_at` | TIMESTAMP | 보인 시각(UTC) |
| `surface`, `device` | STRING | 본 화면, 기기 |
| `feed_position`, `exposure_nth` | INT | 몇 번째 자리인지, 같은 이용에서 몇 번째 본 것인지 |
| `candidate_source`, `ranker_version` | STRING | 뽑힌 이유(인기, 팔로우, 발굴), 추천 규칙의 버전 |
| `visible_ms`, `primary_ms` | BIGINT | 보인 시간, 화면에서 가장 크게 보인 시간 |
| `max_visible_ratio`, `video_covered_ratio` | DECIMAL(5,4) | 가장 많이 보인 비율, 동영상에서 본 비율. 0~1 |
| `is_interested`, `is_skipped` | BOOLEAN | 5초 이상 봤는지, 0.5초보다 짧은지 |
| `is_detail_opened`, `is_liked`, `is_bookmarked`, `is_commented`, `is_author_followed`, `is_not_interested` | BOOLEAN | 노출 뒤 30분 안에 한 행동 |
| `is_reposted` | BOOLEAN | 노출 뒤 30분 안에 리포스트했는지. 이 열이 생기기 전에 만든 날짜는 비어 있음 |

### `mart.user_interest_daily`

[요청서 1](../planning/data-requests/01-feed-personalization.md) · 원천 `mart.fact_feed_impression`, `clean.post_hashtags` · `dt`까지 최근 28일의 피드 노출. 겹치지 않아야 할 열은 `dt`, `user_id`, `interest_type`, `interest_id`입니다.

| 열 | 타입 | 뜻 |
| --- | --- | --- |
| `interest_type` | STRING | `tag` 태그, `author` 글쓴이 |
| `interest_id` | BIGINT | 태그 번호 또는 글쓴이의 회원 번호 |
| `impression_count` | BIGINT | 피드에서 본 수 |
| `interested_count` | BIGINT | 그중 5초 이상 봤거나 반응한 수. 관심 없음을 누른 것은 뺌 |
| `skipped_count` | BIGINT | 그중 0.5초보다 짧게 본 수 |
| `last_exposed_at` | TIMESTAMP | 마지막으로 본 시각(UTC) |
| `interest_points` | DECIMAL(12,2) | 관심 점수의 합. 한 번 볼 때 5초 이상 보기 0.25, 좋아요 0.5, 저장·댓글·글쓴이 팔로우 1을 더해 최대 1점. 관심 없음을 누르면 0 |

### `mart.fact_search`

[요청서 2](../planning/data-requests/02-search-content-gap.md) · [search_daily 실행 및 관찰 구간](../../data-pipelines/transforms/SEARCH_DAILY.md) · 원천 `clean.searches`, `search_refinements`, `search_clicks`, `post_exposures`, `reactions`, `comment_changes` · 탭 변경과 클릭은 한 검색에 여러 번이므로 **검색별로 먼저 묶은 뒤** 붙임

| 열 | 타입 | 뜻 |
| --- | --- | --- |
| `search_id` | STRING | 검색 번호 |
| `keyword_id` | BIGINT | 검색어 번호. 원문은 넣지 않음 |
| `searched_at` | TIMESTAMP | 검색한 시각(UTC) |
| `search_scope` | STRING | 처음 찾은 범위 |
| `refinement_count` | INT | 검색 후 30분 안에 탭이나 정렬을 바꾼 수 |
| `result_count`, `latency_ms` | INT | 결과 수, 걸린 시간 |
| `is_zero_result` | BOOLEAN | 결과가 없었는지 |
| `click_count`, `first_click_rank` | BIGINT, INT | 10분 안에 누른 수, 처음 누른 결과의 순위. 전체 탭에서는 종류마다 1부터 셈 |
| `first_click_object_type` | STRING | 처음 누른 것의 종류(`post`, `user`, `tag`) |
| `first_click_object_id` | BIGINT | 처음 누른 것의 번호 |
| `first_click_ms` | BIGINT | 검색부터 첫 클릭까지 걸린 시간 |
| `clicked_visible_ms` | BIGINT | 누른 글의 같은 탭 상세 노출 시간 합계. 연결한 노출이 없으면 NULL |
| `is_reacted` | BOOLEAN | 클릭 뒤 30분 안에 그 글에 반응했는지 |
| `requery_keyword_id` | BIGINT | 5분 안에 바꿔 찾은 검색어 |
| `is_abandoned`, `is_final` | BOOLEAN | 10분 동안 유효 클릭이 없었는지, 40분 관찰 구간의 자료가 있는지 |

### `mart.keyword_gap_daily`

[요청서 2](../planning/data-requests/02-search-content-gap.md) · `keyword_gap_daily`가 한국 시간 날짜(`dt`)와 검색어 번호별로 한 행을 씁니다. 검색어 원문·회원·작성자 번호는 저장하지 않습니다.

| 열 | 타입 | 뜻 |
| --- | --- | --- |
| `keyword_id` | BIGINT | 사전에서 승인했고 연락처·주소 의심 패턴에 걸리지 않은 검색어 |
| `search_count` | BIGINT | `trend_keywords_hourly`의 한국 시간 자정 칸에 담긴 확정 검색 수. 같은 회원·검색어는 분당 한 번 |
| `growth_rate` | DECIMAL(24,10) | 일별 검색 트렌드의 전일 대비 증가율. (오늘 − 어제) / 어제. 전일 같은 검색어의 확정치가 10건 이상, 고유 회원 5명 이상인 경우만 계산하며 기존 증가율이 NULL이면 유지 |
| `zero_rate` | DECIMAL(11,10) | `mart.fact_search`의 같은 날 회원 검색 중 결과가 0건인 비율. 첫 페이지 기준으로 세며 0.25는 25% |
| `content_state` | STRING | `available` 집계 가능, `empty` 공개 글 없음, `protected` 작성자 5명 미만, `missing` 글·태그 원천 누락 |
| `post_count` | BIGINT | 같은 날 작성한 공개 글 중 태그가 검색어와 같은 글 수. 한 글은 한 번만 집계. 보호·누락이면 NULL |
| `search_to_post_ratio` | DECIMAL(24,10) | 검색 수 / 공개 글 수. 글이 0건이거나 확인할 수 없으면 NULL |
| `score` | DECIMAL(24,10) | 순위용 검색 수 / max(공개 글 수, 1). 보호·누락이면 NULL로 두고 목록 마지막에 표시 |

- 트렌드와 검색별 결과 모두에서 검색한 회원이 5명 이상이어야 합니다. 검색 수·증가율은 인기 순위의 중복 제거 기준을 따릅니다. 무결과율은 사용자가 실제 받은 검색별 결과를 기준으로 계산합니다.
- 태그 트렌드는 작성자가 적어도 행이 빠집니다. `clean.posts`와 `clean.post_hashtags`가 둘 다 완료된 경우에만 공개 글이 없다고 판단합니다. 글은 `active`이며 삭제 시각이 없어야 합니다.
- 점수 내림차순, 동점은 검색 수 내림차순, 검색어 번호 오름차순입니다. `trend_topics`의 점수는 NULL이 불가능해 보호·누락일 때만 0으로 대신하고 상태는 `keywords` JSON에 별도로 둡니다.
- `trend_daily`·`search_daily`·`db_daily` 뒤에 `run_batch.sh`의 단일 실행 잠금으로 계산합니다. 기본은 어제이며 `--date YYYY-MM-DD`로 하루를 다시 쓸 수 있습니다. 지연 자료나 원천 수정 시 같은 날짜를 재처리합니다. 검색별 원천이 없으면 기존 결과를 유지하고 실패합니다.
- 해당 한국 날짜의 `search_daily`와 `trend_daily` 최신 실행이 모두 성공해야 합니다. 검색별 행 수와 실행 기록이 다르거나, 트렌드의 저장 여부가 실행 기록과 다르면 기존 Gold와 심사 목록을 보존하고 실패합니다. 선행 작업이 정상이고 공개 조건을 만족하는 후보가 없으면 0개로 갱신합니다. 글·태그 사본의 누락은 계속 `missing`으로 표시합니다.
- 재처리 때 해당 날짜·원천·검색어의 주제 번호와 심사 이력을 유지합니다. 빠진 후보는 비활성화하고 검색어와 수치를 지웁니다. 조회와 심사 시에도 사전의 현재 승인을 확인합니다.

### `mart.fact_safety_case`

[요청서 3](../planning/data-requests/03-safety-review.md) · 원천 `clean.safety_cases_db`, `clean.post_exposures` · 처리가 진행되면 [그날을 다시 씀](hive.md#4-나중에-값이-바뀌는-표). `dt`는 **탐지한 날**

| 열 | 타입 | 뜻 |
| --- | --- | --- |
| `incident_id`, `target_id`, `author_id`, `policy_id` | BIGINT | 사건, 대상, 대상을 쓴 회원, 걸린 정책 |
| `target_type`, `source`, `rule_code`, `reason_code`, `severity` | STRING | 대상 종류, 신고인지 탐지인지, 규칙, 신고 이유, 심각도 |
| `final_label`, `decision_code` | STRING | 마지막 판정, 운영자가 고른 이유 |
| `first_event_at`, `first_reported_at`, `detected_at` | TIMESTAMP | 처음 일어난, 처음 신고된, 탐지한 시각(UTC) |
| `actioned_at`, `appealed_at`, `appeal_decided_at` | TIMESTAMP | 조치한, 이의를 낸, 이의를 판정한 시각(UTC). 아직이면 NULL |
| `hit_count` | INT | 한 사건으로 묶인 누적 적중 수 |
| `report_count`, `reporter_count` | INT | 신고 수, 신고한 회원 수. **신고한 회원의 번호는 넣지 않음** |
| `action_delay_ms` | BIGINT | 탐지부터 조치까지 걸린 시간 |
| `pre_action_exposure_count`, `pre_action_viewer_count` | BIGINT | 조치 전까지의 노출 수, 본 회원 수 |
| `is_final` | BOOLEAN | 더 바뀌지 않는지 |

[safety_daily 실행과 집계 기준](../../data-pipelines/transforms/SAFETY_DAILY.md)을 따릅니다. 판정 이유 코드가 원천에 없어 `decision_code`는 NULL입니다. `final_label`은 이의제기 상태가 있으면 그 값, 없으면 사건 상태입니다. 이의제기가 있으면 `upheld` 또는 `reversed`일 때, 없으면 사건이 `dismissed`일 때 `is_final`이 참입니다.

[`safety_daily.py`](../../data-pipelines/transforms/safety_daily.py)는 글에 대해서만 최초 조치와 전날 마감 중 이른 시각 **이전**의 노출을 셉니다. 원천은 180일간 보관한 실버입니다. 조치 뒤 지연 도착 허용 기간이 지나면 기존 노출 수를 유지하고 이의제기 결과를 반영합니다. 정책이 없는 사건도 팩트에는 남지만 `tmi_admin.incident_summary`에는 포함되지 않습니다.

이 표의 `user_id`는 쓰지 않습니다. 대상을 쓴 회원은 `author_id`입니다.

### `mart.fact_ad_impression`

[요청서 4](../planning/data-requests/04-ad-performance.md) · 원천 `clean.ad_events`, `ad_ledger`, `ad_catalog`, `relations`, `reactions`, `comment_changes`, `post_exposures`, `post_views` · [매일 최근 9일을 다시 씀](hive.md#4-나중에-값이-바뀌는-표). `dt`는 **내보낸 날**

| 열 | 타입 | 뜻 |
| --- | --- | --- |
| `impression_id` | STRING | 광고 노출 번호 |
| `creative_id`, `ad_group_id`, `campaign_id`, `advertiser_id` | BIGINT | 소재, 광고그룹, 캠페인, 광고주 |
| `is_virtual` | BOOLEAN | 가상 회원인지. 앞뒤 날에 화면 기록이 하나도 없으면 알 수 없어 NULL |
| `served_at` | TIMESTAMP | 서버가 내보낸 시각(UTC) |
| `placement`, `slot_index` | STRING, INT | 지면, 그 쪽에서 몇 번째 글 뒤인지 |
| `match_reason`, `is_personalized` | STRING, BOOLEAN | 뽑힌 이유(`interest`, `general`, 검색 문맥 `context`), 그때 맞춤형 광고를 켰는지. 기록하기 전이면 NULL |
| `is_recovered` | BOOLEAN | 내보낸 기록을 잃어 거래 기록으로 되살린 행인지 |
| `exposed_at`, `surface`, `feed_position` | TIMESTAMP, STRING, INT | 처음 화면에 나온 시각(UTC), 화면, 피드에서의 자리 |
| `user_day_nth` | INT | 그 회원이 그날 이 소재를 몇 번째 본 것인지. 비회원은 이용 번호로 셈 |
| `visible_ms` | BIGINT | 보인 시간. 다시 보면 더함 |
| `is_exposed`, `is_viewable`, `is_hidden` | BOOLEAN | 화면에 나왔는지, 유효 노출인지, 숨겼는지 |
| `is_clicked`, `is_valid_click` | BOOLEAN | 눌렀는지, 유효 클릭인지 |
| `click_count`, `clicked_at` | BIGINT, TIMESTAMP | 누른 횟수, 처음 누른 시각(UTC) |
| `invalid_reason` | STRING | 무효로 본 이유. `repeat` 30초 안에 다시 누름, `reversed` 과금 취소 |
| `charged_amount` | BIGINT | 취소를 뺀 과금 금액(가상 원). `ad_transactions`가 기준. CPM 광고는 NULL |
| `is_converted`, `is_conversion_final` | BOOLEAN | 클릭 뒤 7일 안에 전환했는지, 더 바뀌지 않는지 |
| `conversion_type`, `converted_at` | STRING, TIMESTAMP | 처음 한 전환이 `follow`인지 `like`인지, 그 시각(UTC) |
| `is_liked`, `is_bookmarked`, `is_commented` | BOOLEAN | 내보낸 뒤 30분 안에 광고를 보고 좋아요, 저장, 댓글을 했는지. 누르지 않고 카드에서 바로 한 것도 셈. 피드의 글에서 한 것은 빼고, 취소해도 그대로 둠. 비회원은 거짓 |

### `mart.ad_daily`

`fact_ad_impression`을 소재의 하루로 묶은 표입니다. 겹치지 않아야 할 열은 `dt`, `creative_id`, `is_virtual`입니다.

| 열 | 타입 | 뜻 |
| --- | --- | --- |
| `creative_id`, `campaign_id`, `advertiser_id` | BIGINT | 소재, 캠페인, 광고주 |
| `is_virtual` | BOOLEAN | 가상 회원의 값인지. **리포트는 거짓인 행만 씀** |
| `served`, `exposed`, `viewable` | BIGINT | 내보낸 수, 화면에 나온 수, 유효 노출 수 |
| `clicks`, `invalid_clicks` | BIGINT | 유효 클릭 수, 무효 클릭 수 |
| `conversions`, `is_conversion_final` | BIGINT, BOOLEAN | 전환한 클릭 수, 그날의 전환이 모두 확정됐는지 |
| `reach` | BIGINT | 유효 노출을 받은 회원 수. 날짜끼리 더하지 않음 |
| `hides` | BIGINT | 숨긴 수 |
| `spend` | BIGINT | 과금 금액(가상 원). CPM 광고만 있으면 NULL |
| `follow_conversions`, `like_conversions` | BIGINT | 전환한 클릭을 먼저 한 행동으로 나눈 수. 더하면 `conversions` |
| `repeat_clicks`, `duplicate_clicks`, `reversed_clicks` | BIGINT | 무효 클릭의 이유. 30초 안에 같은 소재의 다른 노출을 누름, 같은 노출을 거듭 누름, 운영자가 과금을 취소함. 더하면 `invalid_clicks` |
| `net_charges`, `recovered` | BIGINT | 금액이 남은 노출 수, 과금 기록으로 되살린 노출 수 |
| `interest_matches`, `known_matches` | BIGINT | 관심사로 뽑힌 수, 뽑힌 이유가 관심사나 일반인 수(일치율의 분모) |

`follow_conversions`부터는 2026-12-31에 더한 열입니다. 그 전에 만든 날에는 없어 NULL로 읽힙니다.

### `mart.ad_fatigue_daily`

같은 회원이 거듭 볼 때의 변화입니다. 겹치지 않아야 할 열은 `dt`, `creative_id`, `is_virtual`, `nth`입니다.

| 열 | 타입 | 뜻 |
| --- | --- | --- |
| `creative_id`, `is_virtual` | BIGINT, BOOLEAN | 소재, 가상 회원의 값인지 |
| `nth` | INT | 그날 몇 번째 본 것인지. 5는 5번째 이상 |
| `exposed`, `viewable` | BIGINT | 화면에 나온 수, 유효 노출 수 |
| `median_visible_ms` | DOUBLE | 보인 시간의 중앙값 |

### `mart.fact_member_day`

[요청서 5](../planning/data-requests/05-member-retention.md) · 원천 `clean.users`, `clean.posts`, 활동과 반응 표, `notification_events`(예정) · 검증한 뒤 `mart.user_daily`를 대신함. 운영자는 빼고 회원만 셈

| 열 | 타입 | 뜻 |
| --- | --- | --- |
| `joined_date` | DATE | 가입한 날(한국 시간) |
| `exposure_count`, `view_count`, `search_count`, `session_count` | BIGINT | 본 글, 연 상세, 검색, 이용 수 |
| `like_count`, `comment_count`, `post_count`, `follow_count` | BIGINT | 한 좋아요, 댓글, 글, 팔로우 수 |
| `received_like_count`, `received_bookmark_count`, `received_comment_count`, `received_follow_count` | BIGINT | 받은 좋아요, 북마크, 댓글, 새 팔로워 수. 자기 반응을 뺀 뒤 좋아요·북마크는 (회원, 글) 쌍마다 한 번, 댓글·팔로우는 이벤트마다 셈. 반응이 없는 회원은 0. 옛 팩트의 북마크 열은 재집계 전까지 없음 |
| `sent_notification_count`, `opened_notification_count` | BIGINT | 보낸 알림, 연 알림 수. [현재 구현](../../data-pipelines/transforms/member_retention.py)은 두 값 모두 NULL |
| `days_since_joined`, `days_since_active` | INT | 가입한 지, 마지막 활동한 지 지난 날 |
| `active_day_count_7d`, `active_day_count_28d` | INT | 최근 7일과 28일에 활동한 날 수 |
| `activity_change_ratio` | DECIMAL(7,4) | 최근 7일 활동일 ÷ 그 전 21일의 주 평균. 분모가 0이면 NULL |
| `segment` | STRING | 신규, 일반, 헤비, 휴면, 식어 가는 회원 가운데 하나 |
| `is_active` | BOOLEAN | 그날 활동했는지 |
| `is_virtual` | BOOLEAN | 가상 회원인지(`clean.users`). 참고용이며 거르지 않음. 그날 명단이 늦으면 NULL |

### `mart.fact_creator_week`

[요청서 6](../planning/data-requests/06-creator-growth.md) · 원천 `clean.posts`, `follows`, `users`(요청서 1·5의 사본), `post_exposures`, `post_views`, `reactions`, `comment_changes`, `relations`, `post_changes`, `raw.db_moderation_actions` · `dt`는 **그 주의 월요일**. 다음 주에 다시 만들어 확정함. 자기 글에 한 활동은 세지 않음. 받은 좋아요·댓글·팔로우는 `fact_member_day`와 같은 함수로 셈. 가상 회원도 실제 회원처럼 셈

| 열 | 타입 | 뜻 |
| --- | --- | --- |
| `author_id` | BIGINT | 작성자 |
| `post_count`, `hidden_post_count` | BIGINT | 그 주에 쓴 글, 운영자가 숨긴 글 수 |
| `received_exposure_count`, `received_view_count`, `viewer_count` | BIGINT | 회원에게 받은 피드 노출, 상세 열람, 본 회원 수. 비회원은 세지 않음. 본 회원 수는 **주끼리 더하지 않음** |
| `received_like_count`, `received_bookmark_count`, `received_comment_count`, `received_follow_count` | BIGINT | 받은 좋아요, 북마크, 댓글, 새 팔로워 수. 좋아요와 북마크는 (회원, 글) 쌍마다 한 번 |
| `lost_follower_count`, `follower_count` | BIGINT | 잃은 팔로워(지난주 팔로워 + 새 팔로워 − 이번 주 팔로워), 주말의 팔로워 수 |
| `engagement_rate` | DECIMAL(7,4) | (좋아요 + 북마크 + 받은 댓글) ÷ 회원에게 받은 노출. 노출이 100번보다 적으면 NULL |
| `engagement_change_ratio` | DECIMAL(7,4) | 이번 주 반응률 ÷ 직전 4개 달력 주의 반응률(4주 반응 합 ÷ 4주 노출 합). 직전 4주가 확정·관측됐고, 회원 노출 합이 100회 이상이며 양쪽 반응률이 양수일 때 계산. 미산출은 NULL이고 작성자 행은 유지 |
| `engagement_up_streak_weeks` | INT | 반응률이 전주보다 오른 연속 주 수. 직전 주의 확정 반응률 또는 이번 주 반응률을 모르면 0 |
| `active_week_count_8w`, `history_week_count` | INT | 이번 주를 포함한 최근 8개 달력 주 중 글을 쓴 주 수와 가입 뒤 관측 가능한 주 수. 앞선 확정 주에 작성자 행이 없으면 활동은 0 |
| `sanction_count` | INT | 그 주 작성자나 작성자의 글·댓글에 한 경고, 숨김, 정지 수. 광고 글과 그 댓글의 제재는 제외 |
| `is_suspended` | BOOLEAN | 주말에 유효한 정지였는지. 회원 사본이 정지 상태를 표시하고 만료 시각 열이 빠져 있으면 NULL |
| `is_virtual` | BOOLEAN | 가상 회원 여부. 참고용이며 가상 회원도 같은 기준으로 집계 |
| `is_final` | BOOLEAN | 더 바뀌지 않는지 |

작성자는 `author_id`로 표시합니다. 반응률과 변화 비율은 원시 합에서 마지막에 한 번 소수 넷째 자리까지 반올림합니다. DECIMAL(7,4) 범위를 넘으면 해당 주의 게시를 중단합니다. 주별 게시 번호와 빈 주의 확정 여부는 [Gold 완료 정보](../../data-pipelines/transforms/CREATOR_WEEKLY.md#gold-완료-정보)에서 읽습니다.

### 함께 쓰는 기준 표

| 표 | 한 행 | 쓰는 팩트 |
| --- | --- | --- |
| `mart.dim_date` | 날짜 하나 | 모두 |
| `mart.dim_user` | 회원 한 명 | 모두 |
| `mart.dim_post` | 글 하나 | 노출, 검색, 안전 |
| `mart.dim_ad` | 광고 소재 하나 | 광고 |
| `mart.dim_keyword` | 검색어 하나. 심사를 통과한 말만 글자를 둠 | 검색 |

`mart.dim_date`(`dt`), `mart.dim_user`(`user_id`), `mart.dim_post`(`post_id`)는 `feed_daily`가 만듭니다. `mart.dim_ad`와 `mart.dim_keyword`는 예정이며 표 목록에 키가 아직 없습니다.

앞의 네 개는 [골드 초안](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/docs/bronze-silver-gold/docs/data/gold.md)에 있고, `dim_keyword`만 더했습니다.

팩트를 가운데 두고 아래 열로 잇습니다. `dim_date`는 모든 팩트와 `dt`로 이어져 그림에서 뺐습니다.

```mermaid
erDiagram
    dim_user |o--o{ fact_feed_impression : "user_id, author_id"
    dim_user |o--o{ fact_search : "user_id"
    dim_user |o--o{ fact_ad_impression : "user_id"
    dim_user |o--o{ fact_safety_case : "author_id"
    dim_user ||--o{ fact_member_day : "user_id"
    dim_post |o--o{ fact_feed_impression : "post_id"
    dim_post |o--o{ fact_search : "first_click_object_id (글일 때)"
    dim_post |o--o{ fact_safety_case : "target_id (글일 때)"
```

- 비회원, 운영자, 아직 복사하지 않은 글은 기준 표에 없습니다. **`LEFT JOIN`으로 이어 팩트의 행을 버리지 않습니다.**
- 세 표는 날짜로 나누지 않고 **지금 값만** 둡니다. 그때의 상태가 필요하면 팩트나 `clean.users`, `clean.posts`의 그날 사본을 봅니다.

### `mart.dim_date`

| 열 | 타입 | 뜻 |
| --- | --- | --- |
| `dt` | DATE | 날짜(한국 시간). 겹치지 않음 |
| `week_start`, `month_start` | DATE | 그 주의 월요일, 그 달의 1일 |
| `weekday` | INT | 요일. 월요일 0, 일요일 6 |
| `is_weekend` | BOOLEAN | 토요일이나 일요일인지 |

### `mart.dim_user`

원천 `clean.users`의 마지막 날. 운영자는 없고, 탈퇴한 회원은 상태로 표시합니다.

| 열 | 타입 | 뜻 |
| --- | --- | --- |
| `user_id` | BIGINT | 회원 번호. 겹치지 않음 |
| `user_status` | STRING | `active` 정상, `suspended` 정지, `withdrawn` 탈퇴 |
| `joined_date` | DATE | 가입한 날(한국 시간) |
| `is_virtual` | BOOLEAN | 가상 회원인지. 그날 명단이 늦으면 NULL |

### `mart.dim_post`

원천 `clean.posts`, `post_media`의 마지막 날. 제목과 본문은 넣지 않습니다.

| 열 | 타입 | 뜻 |
| --- | --- | --- |
| `post_id`, `author_id` | BIGINT | 글 번호(겹치지 않음), 글쓴이 |
| `post_status` | STRING | `active` 공개, `hidden` 숨김, `deleted` 삭제, `ad` 광고의 반응을 모으는 글 |
| `content_type` | STRING | 동영상이 있으면 `video`, 사진이 있으면 `image`, 없으면 `text` |
| `content_length` | INT | 본문 글자 수 |
| `post_created_at` | TIMESTAMP | 글을 쓴 시각(UTC) |

## 4. AI-ready 표

학습에 바로 쓰는 자료입니다. 폴더는 `/ai/<표>/v=<만든 날짜>`이고, **한 번 만든 버전은 고치지 않습니다.** 정답과 특징의 조건은 요청서의 6장에 있습니다.

| 표 | 한 행 | 정답 | 요청서 |
| --- | --- | --- | --- |
| `ai.feed_ranking` | 글 노출 한 번 | 관심을 보였는지 | 1 |
| `ai.search_relevance` | 검색어와 글 한 쌍 | 맞는 정도 0, 1, 2 | 2 |
| `ai.post_documents` | 공개 글의 한 조각 | 없음. 검색용 문서 | 2 |
| `ai.moderation_labels` | 판정이 끝난 글이나 댓글 | 사람의 마지막 판정 | 3 |
| `ai.ad_click_training` | 화면에 나온 광고 한 번 | 유효 클릭인지. 좋은 반응, 숨김, 유효 노출도 있음 | 4 |
| `ai.churn_training` | 회원 한 명과 기준일 | 14일 동안 활동이 없는지 | 5 |
| `ai.creator_growth_training` | 작성자 한 명과 기준 주 | 뒤 4주 동안 꾸준히 쓰고 팔로워가 늘었는지 | 6 |

- 구현한 표는 `ai.feed_ranking`, `ai.ad_click_training`, `ai.churn_training`입니다. 앞의 두 표는 `sample_id`로 구분합니다. [이탈 학습 자료](../../data-pipelines/transforms/member_retention.py)는 `user_id`와 `reference_date`를 출력합니다. 표 목록에는 아직 별도 키가 없습니다.
- `ai.search_relevance`, `ai.post_documents`, `ai.moderation_labels`, `ai.creator_growth_training`은 예정입니다.

다음은 정답이 있는 여섯 표에 제안한 공통 열입니다. 구현별 차이는 위 설명을 참고하세요.

| 열 | 타입 | 뜻 |
| --- | --- | --- |
| `sample_id` | STRING | 한 행의 번호. 같은 버전에서 겹치지 않음 |
| `as_of_at` | TIMESTAMP | 특징을 계산한 기준 시각(UTC). **이 시각 뒤의 값은 특징에 넣지 않음** |
| `label` | 표마다 다름 | 정답 |
| `f_…` | 표마다 다름 | 특징. 이름을 `f_`로 시작해 정답이나 번호와 섞이지 않게 함 |
| `split` | STRING | `train` 학습, `valid` 조정, `test` 평가 |
| `v` | STRING | 자료의 버전. 만든 날짜. 파티션 |

### `ai.feed_ranking`의 특징

추천 피드의 노출 한 번이 한 행입니다. 관심은 전날까지, 글의 값은 보이기 전에 뜬 가장 새 사본에서 가져옵니다.

`label`은 INT(1 관심을 보임, 0 보이지 않음)입니다. 공통 열 말고 `is_virtual`, `user_id`, `post_id`(BIGINT, 글 번호), `dt`가 있고, 이 넷은 자료를 고르거나 나눌 때만 쓰고 특징으로 쓰지 않습니다.

| 열 | 타입 | 뜻 |
| --- | --- | --- |
| `f_matched_tag_count` | INT | 글의 태그 중 회원이 관심을 보인 적 있는 태그 수 |
| `f_tag_impression_count`, `f_tag_interested_count` | BIGINT | 글의 태그들을 본 수와 관심을 보인 수의 합 |
| `f_author_impression_count`, `f_author_interested_count` | BIGINT | 이 글쓴이의 글을 본 수와 관심을 보인 수 |
| `f_post_age_hours` | DOUBLE | 글이 올라온 뒤 지난 시간 |
| `f_like_count`, `f_comment_count` | INT | 사본을 뜬 시점의 좋아요와 댓글 수 |
| `f_title_length`, `f_content_length` | INT | 제목과 본문의 글자 수 |
| `f_content_type`, `f_candidate_source` | STRING | 글의 종류, 뽑힌 이유 |
| `f_feed_position` | INT | 본 자리 |

### `ai.ad_click_training`의 특징

정답은 네 가지이고 모두 INT입니다. **학습할 정답이 NULL인 행은 빼고 씁니다.**

| 정답 | 1 | NULL |
| --- | --- | --- |
| `label` | 유효 클릭 | 유효 노출이 아님 |
| `label_engaged` | 유효 클릭, 좋아요, 저장, 댓글 가운데 하나라도 함 | 유효 노출이 아니거나, 반응을 붙이기 전에 만든 날 |
| `label_hidden` | 숨김 | 유효 노출이 아님 |
| `label_viewable` | 유효 노출 | 없음 |

공통 열 말고 `is_virtual`, `creative_id`, `dt`가 있고, 이 셋은 자료를 고르거나 나눌 때만 쓰고 특징으로 쓰지 않습니다. **지면과 시간을 뺀 특징은 맞춤형 광고를 켠 회원에게만 있고 나머지는 NULL입니다.**

| 열 | 타입 | 뜻 |
| --- | --- | --- |
| `f_placement`, `f_slot_index`, `f_feed_position` | STRING, INT, INT | 지면, 그 쪽의 광고 칸, 피드에서의 자리 |
| `f_hour`, `f_weekday` | INT | 내보낸 시(한국 시간 0~23), 요일(월요일 0) |
| `f_match_reason` | STRING | 뽑힌 이유 |
| `f_user_day_nth` | BIGINT | 내보낼 때 그 회원이 그날 이 소재를 몇 번째 보는 것인지 |
| `f_landing_type`, `f_link_type` | STRING | 연결 유형, 외부 링크일 때의 유형 |
| `f_headline_length`, `f_body_length`, `f_has_image` | INT, INT, BOOLEAN | 제목과 본문의 글자 수, 사진이 있는지 |
| `f_creative_prev_viewable`, `f_creative_prev_ctr` | BIGINT, DOUBLE | 전날까지 28일 동안 소재의 유효 노출 수와 클릭률. 노출이 없었으면 클릭률은 NULL |

`moderation_labels`와 `post_documents`에는 개인정보를 가린 본문이 들어갑니다. 가려도 사람이 쓴 글이므로 읽을 수 있는 사람을 요청서에 적은 담당으로 제한합니다.

## 5. 실버 사전에 없는 관리용 표

| 표 | 열 | 한 행 |
| --- | --- | --- |
| `clean.excluded_rows` | `topic` STRING, `partition` INT, `offset` BIGINT, `rule_id` STRING, `kept_event_id` STRING | 실버에 넣지 않은 메시지의 위치와 이유. `dt`는 Kafka가 받은 날 |
| `clean.value_issues` | `table_name`, `row_key`, `column_name`, `rule_id`, `source_value` 모두 STRING | 넣었지만 값이 이상한 칸 |
| `clean.ad_ledger` | `transaction_id`, `creative_id`, `campaign_id`, `advertiser_id`, `charged_amount` BIGINT, `transaction_type`, `impression_id` STRING, `occurred_at` TIMESTAMP | 클릭 과금(+)이나 취소(-) 한 건. `dt`는 거래한 날 |
| `clean.ad_catalog` | `creative_id`, `ad_group_id`, `campaign_id`, `advertiser_id`, `advertiser_user_id`, `landing_post_id` BIGINT, `creative_version`, `headline_length`, `body_length`, `frequency_cap_daily`, `bid_amount`, `daily_budget`, `total_budget` INT, `landing_type`, `link_type`, `image_key`, `placement`, `objective`, `bid_type`, `review_status`, `group_status`, `campaign_status`, `advertiser_status` STRING, `is_interest_targeted`, `is_enabled` BOOLEAN, `snapshot_at` TIMESTAMP | 그날의 소재 하나. `snapshot_at`은 복사한 시각이며 다음 날 새벽 |
| `clean.virtual_members` | `user_id` BIGINT | 가입한 가상 회원 한 명. 탈퇴한 회원도 계속 남음 |
| `clean.member_days` | `user_id` BIGINT | 그날 활동한 회원 한 명. WAU와 MAU 계산에 씀 |
