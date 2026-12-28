# 골드: 분석 표 (초안)

실버를 분석 단위로 묶은 표입니다. 자세한 컬럼은 실버가 확정된 뒤 정합니다. 여기서는 **한 행의 뜻, 원천, 계산식**만 맞춥니다.

## 1. 표

### 사실 표

| 표 | 한 행 | 원천 | 담는 값 | 상태 |
|---|---|---|---|---|
| `mart.user_daily` | 회원 한 명의 하루 | `events`, 행동·작성·반응 표, `users` | 노출·상세·검색·작성·반응 수, 활동했는지 | 새로 만듦 |
| `mart.post_daily` | 글 하나의 하루 | `post_exposures`, `post_views`, `reactions`, `comment_changes` | 노출, 본 회원, 상세, 좋아요, 댓글 수 | 새로 만듦 |
| `mart.session` | 이용 한 번 | `events` | 시작·끝 시각, 이벤트 수 | 새로 만듦 |
| `post_dwell_daily` | 글 하나의 하루 체류 | `post_exposures`, `post_views`, `video_watches`, `posts` | 관심 등급, 체류 중앙값 | 있음. 원천만 바꿈 |
| `ad_hourly` | 소재 하나의 한 시간 | `ad_events`, `ad_campaigns` | 노출, 유효 노출, 클릭, 지출 | 있음. 원천만 바꿈 |
| `ad_exposure_daily` | 소재와 본 횟수별 하루 | `ad_events` | 노출, 보인 시간의 분포 | 있음. 원천만 바꿈 |
| `ad_reach_daily` | 소재를 본 회원의 하루 | `ad_events` | 유효 노출 | 있음. 원천만 바꿈 |
| `retention_cohort` | 가입일과 지난 날 수 | `users`, `mart.user_daily` | 가입자, 돌아온 회원 | 표만 있음 |
| `search_hourly` | 검색어 하나의 한 시간 | `searches` | 검색, 검색한 회원, 결과 0건 | 표만 있음 |

`post_surge_5m`은 실시간 작업이라 실버를 거치지 않고 Kafka에서 바로 계산합니다.

**이미 있는 네 표는 바로 바꾸지 않습니다.** 같은 날을 실버로 다시 계산해 값이 같은지 먼저 확인합니다. 지금 코드의 원본은 MongoDB라서, MongoDB 적재가 늦은 날에는 다를 수 있습니다.

### 기준 표

| 표 | 한 행 | 원천 |
|---|---|---|
| `mart.dim_date` | 날짜 하나 | 계산. 요일, 주, 주말 여부 |
| `mart.dim_user` | 회원 한 명 | `users`의 마지막 날. 가입일, 상태 |
| `mart.dim_post` | 글 하나 | `posts`의 마지막 날. 유형, 글자 수, 작성일 |
| `mart.dim_ad` | 소재 하나 | `ad_creatives`, `ad_groups`, `ad_campaigns`, `advertisers`를 합침 |

## 2. 계산식

[기획서 4.5](../planning/tmi-service-spec.md)와 [행동 이벤트 명세 9장](../design/behavior-events.md#9-모은-데이터로-계산할-지표)의 정의를 실버 컬럼으로 옮긴 것입니다.

| 지표 | 계산 | 조심할 것 |
|---|---|---|
| DAU | 그날 활동한 회원 수(중복 제외) | 활동의 기준은 아래 표. 비회원은 뺌 |
| WAU, MAU | 7일, 30일 동안 활동한 회원 수 | DAU를 더하지 않음 |
| 새 글 수 | `event_type = 'post.created'`인 `post_changes` 수 | `is_captured`와 지금 공개된 글 수와 다름 |
| 대표 체류 시간 | 피드(`surface`가 `home_`으로 시작) `visible_ms`의 중앙값 | 상세와 섞지 않음. 50번보다 적으면 NULL |
| 건너뜀 비율 | `visible_ms < 500` 노출 ÷ 피드 노출 | |
| 동영상 시청 비율 | `covered_ms ÷ duration_ms × 100` | 100을 넘으면 100 |
| 동영상 완주율 | `is_completed` 시청 ÷ 전체 시청 | |
| 검색 무결과율 | `is_zero_result` 검색 ÷ 전체 검색 | |
| 검색 클릭률 | **아직 계산할 수 없음** | `search.result_clicked` 이벤트의 형식이 없음 |
| 유효 노출 | 1초 이상 이어서 보이고 50% 이상 보인 광고 노출 번호 수 | 30~50%는 `ad.viewed`도 있을 때만. 화면이 보낸 `ad.viewed`만으로는 세지 않음 |
| CTR | 유효 클릭 ÷ 유효 노출 × 100 | 같은 노출의 두 번째 클릭, 30초 안에 다시 누른 클릭을 뺌 |
| 전환, CVR | 클릭 뒤 7일 안의 팔로우·좋아요 | 아직 계산하는 코드가 없음 |
| 도달 | 유효 노출을 받은 회원 수 | 날짜별 수를 더하지 않음 |
| D1, D7 리텐션 | 가입 1일, 7일 뒤에 활동한 회원 ÷ 그날 가입한 회원 | 해당 날짜가 끝난 뒤 확정 |

**활동으로 셀 이벤트(제안)**

| 셈 | 세지 않음 |
|---|---|
| `post.exposed`, `post.viewed`, `video.watched`, `search.completed` | `ad.*` |
| `like.added`, `bookmark.added`, `follow.created` | `*.removed`, `block.*` |
| `post.created`, `comment.created` | `*.captured`, `*.hidden`, `*.restored` |

글과 댓글의 수정·삭제를 활동으로 셀지는 정해야 합니다. 이 초안에서는 세지 않습니다.

## 3. 공통 규칙

- 하루는 한국 시간 0시부터 24시까지입니다.
- 분모가 0이면 0이 아니라 NULL입니다.
- 가상 이벤트(`is_simulated`)와 없는 글(DQ-R01), 없는 소재(DQ-R03)를 뺍니다.
- `mart.session`은 같은 회원의 활동이 **30분 이상 끊기면** 새 이용으로 나눕니다. 화면이 만든 `session_id`를 그대로 세지 않습니다. 비회원은 `session_id`마다 따로 나눕니다.
- 같은 날을 다시 계산하면 그날을 통째로 바꿉니다.
- 관리자 화면으로 보내는 결과에는 회원별 행동을 넣지 않습니다.

## 4. 검산

| 확인할 것 | 방법 |
|---|---|
| 행이 늘지 않았는지 | 기준 표와 연결하기 전과 뒤의 행 수가 같음 |
| 새 글 수 | DB에서 그날 만든 글 수와 비교 |
| 체류·광고 지표 | 지금 코드의 결과와 비교 |
| 회원 수 | `mart.user_daily`의 기본키(`dt`, `user_id`)가 겹치지 않음 |
