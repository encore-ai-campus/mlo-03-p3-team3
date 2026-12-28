# 표준화와 매핑 규칙 (초안)

브론즈를 실버로 바꿀 때 모두가 같은 이름과 형식을 쓰기 위한 규칙입니다. **표준화에서는 행을 지우지 않습니다.** 중복과 잘못된 행은 다음 단계인 [품질 규칙](quality-rules.md)에서 나눕니다. 규칙 번호는 [데이터 사전](data-dictionary.md)의 "규칙" 칸과 같습니다.

## 1. 공통 규칙

| 규칙 | 대상 | 표준 | 예 |
|---|---|---|---|
| S01 | 이름 | 소문자 snake_case. 뜻이 겹치는 이름은 대상 이름을 붙임([2장](#2-이름)) | `posts.id` → `post_id` |
| S02 | 번호 | BIGINT. 버전과 파티션은 INT. 0이나 음수는 품질 규칙에서 찾음 | MongoDB의 Decimal128 → BIGINT |
| S03 | UUID | 소문자 36자 STRING | `9d4277b0-478c-…` |
| S04 | 시각 | TIMESTAMP, UTC, 밀리초. 이름은 `_at` | `2026-12-23T02:05:07.123Z` |
| S05 | 날짜 | DATE, 한국 시간. 이름은 `dt` 또는 `_date` | UTC 12-22 15:00 → `2026-12-23` |
| S06 | 코드 | 원래 쓰던 소문자 영어. [3장](#3-코드표)에 없는 값은 NULL로 두고 기록 | `home_latest` |
| S07 | 예·아니오 | BOOLEAN. 이름은 `is_` | `autoplay` → `is_autoplay` |
| S08 | 숫자와 단위 | 단위를 이름에 적음. 반올림하지 않음 | `_ms`, `_count`, `_pct`, `_ratio`, `_amount` |
| S09 | 문자열 | 앞뒤 공백 제거. 빈 문자열은 NULL. UTF-8 | `" 겨울 세일 "` → `겨울 세일` |
| S10 | 본문 | 글자 수만 남김. 공백과 줄바꿈도 셈 | `"안녕"` → `2` |
| S11 | 목록 | 한 칸에 여러 값을 두지 않고 다른 표의 여러 행으로 | `["사진","여행"]` → 2행 |
| S12 | 검색어 | `review_status`가 `approved`일 때만 글자를 남김 | 심사 전이면 NULL |

### 시각에서 조심할 것

| 상황 | 규칙 |
|---|---|
| MariaDB의 시각에는 시간대가 없음 | UTC로 읽습니다. 한국 시간으로 읽으면 9시간 틀립니다 |
| `ad_daily_delivery`의 `delivery_date`와 `hour` | 이미 한국 시간입니다. 다시 바꾸지 않습니다 |
| `ad_hourly.bucket_start` | UTC입니다. 날짜로 묶을 때 한국 시간으로 바꿉니다 |
| 기기의 시계가 틀림 | 서버가 `occurred_at`을 이미 고쳤습니다. 실버에서 또 고치지 않습니다 |
| 브론즈 `dt`와 실버 `dt` | 브론즈는 **저장한 날**, 실버는 **일어난 날**입니다. 그래서 브론즈 하루치가 실버 여러 날로 나뉠 수 있습니다 |

### NULL의 뜻

NULL은 "0"이나 "거짓"으로 바꾸지 않습니다. 이유가 여러 가지라서 데이터 사전의 "뜻"에 적었습니다.

| 뜻 | 예 |
|---|---|
| 해당 없음 | 비회원의 `user_id`, 원댓글의 `parent_id` |
| 아직 일어나지 않음 | 탈퇴하지 않은 회원의 `withdrawn_at` |
| 가려짐 | 숨긴 글의 `content_length`, 심사 전 검색어의 `keyword_text` |
| 이 이벤트에는 없음 | `ad.served`의 `visible_ms` |
| 표준화 실패 | `clean.value_issues`에 기록이 있음 |

## 2. 이름

여러 표에서 같은 이름이 다른 뜻으로 쓰입니다. 합칠 때 섞이지 않게 바꿉니다.

| 원래 이름 | 문제 | 표준 |
|---|---|---|
| `id` | 모든 테이블에 있음 | `user_id`, `post_id`, `comment_id`, `campaign_id`, … |
| `status` | 회원·글·캠페인의 상태가 다름 | `user_status`, `post_status`, `comment_status`, `campaign_status`, … |
| `version` | 이벤트 형식, 글, 소재의 버전 | `schema_version`, `content_version`, `creative_version` |
| `name` | 태그·캠페인·소재·광고주 이름 | `tag_name`, `campaign_name`, `creative_name`, `advertiser_name` |
| `type` | 조치 종류, 거래 종류 | `action_type`, `transaction_type` |
| `position` | 피드에서의 순서, 태그 순서 | `feed_position`, `tag_position` |
| `nth` | 뜻을 알기 어려움 | `exposure_nth` |
| `max_ratio` | 무엇의 비율인지 모름 | `max_visible_ratio` |
| `scope` | 무엇의 범위인지 모름 | `search_scope` |
| `follower_id`, `blocker_id` | 행동한 회원의 이름이 이벤트마다 다름 | `user_id` |
| `followee_id`, `blocked_id` | 상대 회원 | `target_user_id` |
| `reporter_id` | 신고한 회원 | `user_id` |
| `author_id` | 글쓴이. 행동한 회원과 다름 | 그대로 |
| `created_at` | `users`에서는 가입 시각 | `joined_at`. 이벤트 안의 값은 `post_created_at`, `comment_created_at` |
| `daily_budget`, `charged` | 금액인지 모름 | `daily_budget_amount`, `charged_amount` |

## 3. 코드표

서비스가 이미 소문자 영어 코드를 쓰므로 값은 바꾸지 않습니다. **화면에 보일 한국어 이름만 정하고, 표에 없는 값이 오는지 확인합니다.**

| 코드 | 값 → 한국어 |
|---|---|
| `content_type` | `text` 글, `image` 사진, `video` 동영상 |
| `surface` | `home_recommended` 추천 피드, `home_latest` 최신 피드, `home_following` 팔로잉 피드, `post_detail` 글 상세 |
| `device` | `mobile` 휴대폰, `desktop` PC |
| `exit_reason` | `scroll` 넘김, `navigate` 다른 화면으로 이동, `hidden` 탭을 숨김, `removed` 글이 사라짐 |
| `post_status`, `comment_status` | `active` 공개, `hidden` 운영자가 숨김, `deleted` 삭제 |
| `user_status` | `active` 정상, `suspended` 정지, `withdrawn` 탈퇴 |
| `user_role` | `member` 회원, `operator` 운영자, `analyst` 분석가, `ad_manager` 광고 담당, `admin` 관리자 |
| `search_scope` | `all` 전체, `posts` 글, `users` 사람, `tags` 태그 |
| `reaction_type` | `like` 좋아요, `bookmark` 북마크 |
| `relation_type` | `follow` 팔로우, `block` 차단 |
| `target_type` | `post` 글, `comment` 댓글, `user` 회원 |
| `reason_code` | `spam` 스팸, `abuse` 욕설·괴롭힘, `hate` 혐오, `sexual` 성적 내용, `privacy` 개인정보, `etc` 기타 |
| `action_type` | `warn` 경고, `hide` 숨김, `restore` 복구, `suspend` 정지, `unsuspend` 정지 해제, `dismiss` 기각 |
| `campaign_status` | `draft` 작성 중, `review` 심사, `active` 집행, `paused` 일시정지, `ended` 종료 |
| `advertiser_status` | `active` 정상, `suspended` 정지 |
| `ad_group_status` | `active` 집행, `paused` 일시정지 |
| `review_status` (광고) | `draft` 작성 중, `pending` 심사 중, `approved` 승인, `rejected` 반려, `suspended` 중단(소재만) |
| `review_status` (태그·검색어) | `pending` 심사 전, `approved` 승인, `rejected` 거절, `excluded` 제외(검색어만) |
| `objective` | `awareness` 알리기, `traffic` 방문, `engagement` 반응 |
| `bid_type` | `cpm` 1,000회 노출당, `cpc` 클릭당 |
| `placement` | `feed` 피드, `search` 검색, `tag` 태그 |
| `landing_type` | `profile` 프로필, `post` 글, `url` 외부 주소 |
| `transaction_type` | `virtual_credit` 가상 지급, `click_charge` 클릭 과금, `click_reversal` 과금 취소 |

## 4. 원천 → 실버 표

컬럼 단위의 연결은 [데이터 사전](data-dictionary.md)에 있습니다.

| 원천 이벤트 | 실버 표 | 바꾸는 내용 |
|---|---|---|
| 채팅을 뺀 모든 이벤트 | `events` | 공통 필드만. 브론즈 위치를 함께 남김 |
| `post.exposed` | `post_exposures` | |
| `post.viewed` | `post_views` | |
| `video.watched` | `video_watches` | |
| `search.completed` | `searches` | 결과 0건 표시를 계산 |
| `ad.*` | `ad_events` | 다섯 종류를 한 표로. 없는 값은 NULL |
| `like.*`, `bookmark.*` | `reactions` | 이벤트 이름을 `reaction_type`과 `is_added`로 나눔 |
| `follow.*`, `block.*` | `relations` | 회원 번호 이름을 하나로 |
| `post.*`(위의 두 종류 제외) | `post_changes`, `post_change_tags` | 본문은 글자 수로, 태그 목록은 여러 행으로 |
| `comment.*` | `comment_changes` | 본문은 글자 수로 |
| `account.*` | `account_events` | |
| `report.created`, `moderation.*` | `safety_events` | 세 종류를 한 표로 |

DB 복사본 12개는 같은 이름의 실버 표로 하나씩 연결합니다. `media_assets`만 표를 만들지 않고 `posts.content_type`을 계산하는 데 씁니다.

| 계산하는 컬럼 | 방법 |
|---|---|
| `events.is_simulated` | `session_id`가 `feed0257`로 시작하면 true. 서버가 만든 이벤트에는 `session_id`가 없어 **가상인지 알 수 없습니다** |
| `posts.content_type` | `status`가 `attached`인 첨부에 동영상이 있으면 `video`, 사진이 있으면 `image`, 없으면 `text`. 화면의 기준과 같음. 동영상을 `processing`으로 두는 동안의 처리는 확인 필요 |
| `users.joined_date` | `created_at`을 한국 시간 날짜로 |
| `is_captured` | 이벤트가 `post.captured` 또는 `comment.captured`이면 true |
| `reactions.is_added` | `.added`이면 true, `.removed`이면 false |
| `relations.is_added` | `.created`이면 true, `.removed`이면 false |

## 5. 2차 프로젝트와 다른 점

| 항목 | 2차 | 이번 | 이유 |
|---|---|---|---|
| 이름 | `UPPER_SNAKE` | 소문자 snake_case | [AGENTS.md](../../AGENTS.md) 6장의 DB 규칙 |
| 번호 | VARCHAR | BIGINT | 앞자리 0이 없고 DB에서 이미 숫자 |
| 일시 | KST | UTC, 날짜만 KST | DB와 이벤트가 UTC |
| 코드 | 한글·대소문자를 영문 대문자로 | 그대로 | 이미 통일돼 있음 |
| 원천 | 한 번 받은 파일 | 계속 들어오는 이벤트와 DB | 늦게 오는 데이터와 다시 보낸 데이터를 다뤄야 함 |
