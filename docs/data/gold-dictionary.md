# 데이터 사전: 골드와 AI-ready (초안)

`mart`와 `ai`에 있는 표, 그리고 실버 사전에 없는 관리용 표의 열입니다. 이름과 저장 규칙은 [메타데이터 관리 규칙](metadata.md)에, 실버의 열은 [실버 데이터 사전](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/docs/bronze-silver-gold/docs/data/data-dictionary.md)(초안 브랜치)에 있습니다.

| 표 | 한 행 | 겹치지 않아야 할 열 | 상태 |
| --- | --- | --- | --- |
| [`mart.user_daily`](#martuser_daily) | 활동한 회원 한 명의 하루 | `dt`, `user_id` | 있음 |
| [`mart.post_daily`](#martpost_daily) | 활동이 있던 글 하나의 하루 | `dt`, `post_id` | 있음 |
| [`mart.session`](#martsession) | 이용 한 번 | `user_id` 또는 `session_id`, `started_at` | 있음 |
| [`mart.fact_feed_impression`](#martfact_feed_impression) | 글이 화면에 한 번 보인 것 | `impression_id` | 만들 것 |
| [`mart.fact_search`](#martfact_search) | 첫 페이지를 받은 검색 한 번 | `search_id` | 만들 것 |
| [`mart.fact_safety_case`](#martfact_safety_case) | 안전 사건 한 건 | `incident_id` | 만들 것 |
| [`mart.fact_ad_impression`](#martfact_ad_impression) | 서버가 광고를 한 번 내보낸 것 | `impression_id` | 만들 것 |
| [`mart.fact_member_day`](#martfact_member_day) | 회원 한 명의 하루. 활동이 없어도 있음 | `dt`, `user_id` | 만들 것 |

"만들 것"의 근거는 [요청서 5개](../planning/data-requests/)입니다. 구현하면서 바뀌면 이 문서를 먼저 고칩니다.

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
| 정하는 방법 | `session_id`와 회원 번호 | **정해야 함.** 서버가 만든 이벤트에는 `session_id`가 없어 가상 회원 목록이 필요 |

## 2. 지금 있는 골드 표

### `mart.user_daily`

| 열 | 타입 | 뜻 |
| --- | --- | --- |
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
| `session_id` | STRING | 비회원만 있음. 회원이면 NULL |
| `started_at`, `ended_at` | TIMESTAMP | 첫 활동과 마지막 활동(UTC). 30분 이상 끊기면 새 이용 |
| `event_count` | BIGINT | 활동 수 |

세 표의 횟수 열은 `_count`로 끝나지 않습니다. 이미 쓰는 코드가 있어 그대로 두고, 새 표부터 규칙을 지킵니다.

## 3. 만들 팩트 표

상태나 등급처럼 시간이 지나면 바뀌는 값은 **그때의 값**을 넣습니다. 지금 값으로 덮어쓰면 과거의 결과가 바뀝니다.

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
| `visible_ms`, `primary_ms` | INT | 보인 시간, 화면에서 가장 크게 보인 시간 |
| `max_visible_ratio`, `video_covered_ratio` | DECIMAL(5,4) | 가장 많이 보인 비율, 동영상에서 본 비율. 0~1 |
| `is_interested`, `is_skipped` | BOOLEAN | 5초 이상 봤는지, 0.5초보다 짧은지 |
| `is_detail_opened`, `is_liked`, `is_bookmarked`, `is_commented`, `is_author_followed`, `is_not_interested` | BOOLEAN | 노출 뒤 30분 안에 한 행동 |

### `mart.fact_search`

[요청서 2](../planning/data-requests/02-search-content-gap.md) · 원천 `clean.searches`, `search_refinements`, `search_clicks`, `post_exposures`, `reactions`, `comment_changes` · 탭 변경과 클릭은 한 검색에 여러 번이므로 **검색별로 먼저 묶은 뒤** 붙임

| 열 | 타입 | 뜻 |
| --- | --- | --- |
| `search_id` | STRING | 검색 번호 |
| `keyword_id` | BIGINT | 검색어 번호. 원문은 넣지 않음 |
| `searched_at` | TIMESTAMP | 검색한 시각(UTC) |
| `search_scope` | STRING | 처음 찾은 범위 |
| `refinement_count` | INT | 탭이나 정렬을 바꾼 수 |
| `result_count`, `latency_ms` | INT | 결과 수, 걸린 시간 |
| `is_zero_result` | BOOLEAN | 결과가 없었는지 |
| `click_count`, `first_click_rank` | INT | 10분 안에 누른 수, 처음 누른 결과의 순위. 전체 탭에서는 종류마다 1부터 셈 |
| `first_click_object_type` | STRING | 처음 누른 것의 종류(`post`, `user`, `tag`) |
| `first_click_object_id` | BIGINT | 처음 누른 것의 번호 |
| `first_click_ms` | BIGINT | 검색부터 첫 클릭까지 걸린 시간 |
| `clicked_visible_ms` | BIGINT | 누른 글을 본 시간. 글을 누르지 않았으면 NULL |
| `is_reacted` | BOOLEAN | 클릭 뒤 30분 안에 그 글에 반응했는지 |
| `requery_keyword_id` | BIGINT | 5분 안에 바꿔 찾은 검색어 |
| `is_abandoned`, `is_final` | BOOLEAN | 아무것도 누르지 않고 끝났는지, 관찰이 끝났는지 |

### `mart.fact_safety_case`

[요청서 3](../planning/data-requests/03-safety-review.md) · 원천 `clean.safety_cases_db`, `safety_events`, `post_exposures` · 처리가 진행되면 [그날을 다시 씀](hive.md#4-나중에-값이-바뀌는-표). `dt`는 **탐지한 날**

| 열 | 타입 | 뜻 |
| --- | --- | --- |
| `incident_id`, `target_id`, `author_id`, `policy_id` | BIGINT | 사건, 대상, 대상을 쓴 회원, 걸린 정책 |
| `target_type`, `source`, `rule_code`, `reason_code`, `severity` | STRING | 대상 종류, 신고인지 탐지인지, 규칙, 신고 이유, 심각도 |
| `final_label`, `decision_code` | STRING | 마지막 판정, 운영자가 고른 이유 |
| `first_event_at`, `first_reported_at`, `detected_at` | TIMESTAMP | 처음 일어난, 처음 신고된, 탐지한 시각(UTC) |
| `actioned_at`, `appealed_at`, `appeal_decided_at` | TIMESTAMP | 조치한, 이의를 낸, 이의를 판정한 시각(UTC). 아직이면 NULL |
| `report_count`, `reporter_count` | INT | 신고 수, 신고한 회원 수. **신고한 회원의 번호는 넣지 않음** |
| `action_delay_ms` | BIGINT | 탐지부터 조치까지 걸린 시간 |
| `pre_action_exposure_count`, `pre_action_viewer_count` | BIGINT | 조치 전까지의 노출 수, 본 회원 수 |
| `is_final` | BOOLEAN | 더 바뀌지 않는지 |

이 표의 `user_id`는 쓰지 않습니다. 대상을 쓴 회원은 `author_id`입니다.

### `mart.fact_ad_impression`

[요청서 4](../planning/data-requests/04-ad-performance.md) · 원천 `clean.ad_events`, `ad_ledger`, `ad_catalog`, `relations`, `reactions`

| 열 | 타입 | 뜻 |
| --- | --- | --- |
| `impression_id` | STRING | 광고 노출 번호 |
| `creative_id`, `ad_group_id`, `campaign_id`, `advertiser_id` | BIGINT | 소재, 광고그룹, 캠페인, 광고주 |
| `served_at` | TIMESTAMP | 서버가 내보낸 시각(UTC) |
| `placement`, `surface`, `match_reason` | STRING | 지면, 본 화면, 뽑힌 이유(관심, 일반) |
| `feed_position`, `user_day_nth` | INT | 피드 자리, 그 회원이 그날 이 소재를 몇 번째 본 것인지 |
| `visible_ms` | INT | 보인 시간 |
| `is_exposed`, `is_viewable`, `is_hidden` | BOOLEAN | 화면에 나왔는지, 유효 노출인지, 숨겼는지 |
| `is_clicked`, `is_valid_click` | BOOLEAN | 눌렀는지, 유효 클릭인지 |
| `invalid_reason` | STRING | 무효로 본 이유 |
| `charged_amount` | BIGINT | 과금한 금액(가상 원). `ad_transactions`가 기준 |
| `is_converted`, `is_conversion_final` | BOOLEAN | 클릭 뒤 7일 안에 전환했는지, 7일이 지났는지 |
| `conversion_type`, `converted_at` | STRING, TIMESTAMP | 팔로우인지 좋아요인지, 그 시각(UTC) |

### `mart.fact_member_day`

[요청서 5](../planning/data-requests/05-member-retention.md) · 원천 `clean.members_db`, 활동과 반응 표, `notification_events` · 검증한 뒤 `mart.user_daily`를 대신함. 운영자는 빼고 회원만 세므로 `user`가 아니라 `member`

| 열 | 타입 | 뜻 |
| --- | --- | --- |
| `joined_date` | DATE | 가입한 날(한국 시간) |
| `exposure_count`, `view_count`, `search_count`, `session_count` | BIGINT | 본 글, 연 상세, 검색, 이용 수 |
| `like_count`, `comment_count`, `post_count`, `follow_count` | BIGINT | 한 좋아요, 댓글, 글, 팔로우 수 |
| `received_like_count`, `received_comment_count`, `received_follow_count` | BIGINT | 받은 좋아요, 댓글, 새 팔로워 수 |
| `sent_notification_count`, `opened_notification_count` | BIGINT | 보낸 알림, 연 알림 수 |
| `days_since_joined`, `days_since_active` | INT | 가입한 지, 마지막 활동한 지 지난 날 |
| `active_day_count_7d`, `active_day_count_28d` | INT | 최근 7일과 28일에 활동한 날 수 |
| `activity_change_ratio` | DECIMAL(7,4) | 최근 7일 활동일 ÷ 그 전 21일의 주 평균. 분모가 0이면 NULL |
| `segment` | STRING | 신규, 일반, 헤비, 휴면, 식어 가는 회원 가운데 하나 |
| `is_active` | BOOLEAN | 그날 활동했는지 |

### 함께 쓰는 기준 표

| 표 | 한 행 | 쓰는 팩트 |
| --- | --- | --- |
| `mart.dim_date` | 날짜 하나 | 모두 |
| `mart.dim_user` | 회원 한 명 | 모두 |
| `mart.dim_post` | 글 하나 | 노출, 검색, 안전 |
| `mart.dim_ad` | 광고 소재 하나 | 광고 |
| `mart.dim_keyword` | 검색어 하나. 심사를 통과한 말만 글자를 둠 | 검색 |

앞의 네 개는 [골드 초안](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/docs/bronze-silver-gold/docs/data/gold.md)에 있고, `dim_keyword`만 더했습니다.

## 4. AI-ready 표

학습에 바로 쓰는 자료입니다. 폴더는 `/ai/<표>/v=<만든 날짜>`이고, **한 번 만든 버전은 고치지 않습니다.** 정답과 특징의 조건은 요청서의 6장에 있습니다.

| 표 | 한 행 | 정답 | 요청서 |
| --- | --- | --- | --- |
| `ai.feed_ranking` | 글 노출 한 번 | 관심을 보였는지 | 1 |
| `ai.search_relevance` | 검색어와 글 한 쌍 | 맞는 정도 0, 1, 2 | 2 |
| `ai.post_documents` | 공개 글의 한 조각 | 없음. 검색용 문서 | 2 |
| `ai.moderation_labels` | 판정이 끝난 글이나 댓글 | 사람의 마지막 판정 | 3 |
| `ai.ad_click_training` | 광고 유효 노출 한 번 | 유효 클릭인지 | 4 |
| `ai.churn_training` | 회원 한 명과 기준일 | 14일 동안 활동이 없는지 | 5 |

정답이 있는 다섯 표에는 아래 열이 똑같이 있습니다.

| 열 | 타입 | 뜻 |
| --- | --- | --- |
| `sample_id` | STRING | 한 행의 번호. 같은 버전에서 겹치지 않음 |
| `as_of_at` | TIMESTAMP | 특징을 계산한 기준 시각(UTC). **이 시각 뒤의 값은 특징에 넣지 않음** |
| `label` | 표마다 다름 | 정답 |
| `f_…` | 표마다 다름 | 특징. 이름을 `f_`로 시작해 정답이나 번호와 섞이지 않게 함 |
| `split` | STRING | `train` 학습, `valid` 조정, `test` 평가 |
| `v` | STRING | 자료의 버전. 만든 날짜. 파티션 |

`moderation_labels`와 `post_documents`에는 개인정보를 가린 본문이 들어갑니다. 가려도 사람이 쓴 글이므로 읽을 수 있는 사람을 요청서에 적은 담당으로 제한합니다.

## 5. 실버 사전에 없는 관리용 표

| 표 | 열 | 한 행 |
| --- | --- | --- |
| `clean.excluded_rows` | `topic` STRING, `partition` INT, `offset` BIGINT, `rule_id` STRING, `kept_event_id` STRING | 실버에 넣지 않은 메시지의 위치와 이유. `dt`는 Kafka가 받은 날 |
| `clean.value_issues` | `table_name`, `row_key`, `column_name`, `rule_id`, `source_value` 모두 STRING | 넣었지만 값이 이상한 칸 |
| `clean.member_days` | `user_id` BIGINT | 그날 활동한 회원 한 명. WAU와 MAU 계산에 씀 |
