# 사용자 행동 이벤트 명세 (초안)

게시물에 머문 시간, 동영상 시청, 광고 노출을 화면에서 재고 서버로 보내는 방법을 정합니다. 보낸 이벤트는 [Kafka 이벤트 명세](kafka-event-spec.md)의 `tmi.activity.recorded.v1`로 들어갑니다.

- 상태: **초안** (2026-12-23). 수집 API(§5, #244)와 게시물 체류 시간(#248), 동영상 시청(#249), 광고 노출·클릭(#254)은 구현했습니다. 화면 측정은 운영에서도 켭니다(#256). **백엔드에 `KAFKA_*` 설정이 없으면 누가 무엇을 봤는지가 서버 로그에 남으므로, 화면보다 백엔드 설정을 먼저 적용합니다.**
- 1차 범위: 홈 피드와 게시물 상세의 체류 시간, 동영상 시청, 수집 API
- 후속: 지표 집계와 화면, 추천 반영([9장](#9-모은-데이터로-계산할-지표))
- 제외: 광고 과금

## Kafka 발행 필드와 중복 처리

아래 표는 [수집 API](../../services/sns/backend/tmi_sns/modules/events/service.py)가 토큰을 확인한 뒤 보내는 **Kafka 메시지**와 서버가 직접 생성하는 메시지의 필수 `payload` 필드입니다. 화면 요청 예시는 뒤의 각 절에서 확인하세요. 모든 행에 `user_id` 필드가 필요합니다. 비회원은 `null`이며 `search.served`는 회원도 `null`입니다.

| 이벤트 계약 | `user_id` 외 필수 필드 |
| --- | --- |
| [`post.viewed`](../../contracts/events/post.viewed.v1.json) | `impression_id`, `post_id` |
| [`post.exposed`](../../contracts/events/post.exposed.v1.json) | `impression_id`, `post_id`, `content_type`, 아래 노출 공통 필드 |
| [`video.watched`](../../contracts/events/video.watched.v1.json) | `impression_id`, `post_id`, `surface`, `duration_ms`, `watched_ms`, `covered_ms`, `max_progress_pct`, `play_count`, `pause_count`, `seek_count`, `replay_count`, `autoplay`, `completed` |
| [`ad.clicked`](../../contracts/events/ad.clicked.v1.json) | `impression_id`, `creative_id`, `campaign_id` |
| [`ad.viewed`](../../contracts/events/ad.viewed.v1.json) | `ad.clicked`의 필드와 `visible_ms` |
| [`ad.exposed`](../../contracts/events/ad.exposed.v1.json) | `ad.clicked`의 필드와 아래 노출 공통 필드 |
| [`search.completed`](../../contracts/events/search.completed.v1.json) | `search_id`, `keyword_id`, `scope`, `result_count`, `latency_ms` |
| [`search.refined`](../../contracts/events/search.refined.v1.json) | `search.completed`의 필드와 `change`, `sort` |
| [`search.served`](../../contracts/events/search.served.v1.json) | `search_id`, `scope`, `sort`, `rank_basis`, `first_position`, `post_ids` |
| [`search.result_clicked`](../../contracts/events/search.result_clicked.v1.json) | `search_id`, `scope`, `sort`, `object_type`, `object_id`, `rank` |

- 두 노출 이벤트의 공통 필드는 `surface`, `position`, `nth`, `visible_ms`, `max_continuous_ms`, `primary_ms`, `max_ratio`, `exit_reason`입니다. `post.exposed`의 `started_at`·`feed_request_id`와 `post.viewed`의 `from_impression_id`는 선택 필드입니다.
- 재전송할 때는 같은 `event_id`를 사용하세요. [정제 작업](../../data-pipelines/transforms/lake_daily.py)은 `event_id`로 중복을 거릅니다. 한 노출의 시청·상세·체류 기록이나 한 검색의 여러 클릭은 서로 다른 이벤트입니다. `impression_id`와 `search_id`는 이들을 연결합니다.
- [검색 결과 정제](../../data-pipelines/transforms/LAKE_DAILY.md)는 같은 한국 날짜에 `search_id`·`scope`·`sort`·`rank_basis`·`first_position`·`post_ids`가 같은 응답 중 `occurred_at`, `event_id` 순으로 첫 번째 응답을 펼칩니다. 결과 한 행의 키는 `event_id`와 `rank`입니다.

## 1. 지금 있는 것과 없는 것

2026-12-28 develop 기준으로 코드를 확인했습니다.

| 기능 | 상태 | 비고 |
|---|---|---|
| 좋아요·팔로우 이벤트 | 있음 | Outbox에 기록 |
| 검색 이벤트 | 있음 | `search.completed`·`search.refined`·`search.served`·`search.result_clicked` |
| 광고 노출 기록 | 있음(서버만) | `ad.served`, 30분짜리 노출 토큰, 하루 횟수 제한 |
| 이벤트 수집 API | 있음 | `POST /api/events`(#244) |
| 화면 노출·체류 시간 측정 | 있음 | 홈 피드와 게시물 상세(#248) |
| 동영상 시청 측정 | 있음 | #249. 동영상은 직접 눌러 재생. 자동 재생 기능도 없음 |
| 저장(북마크) 이벤트 | 있음 | Outbox에 `bookmark.added`·`bookmark.removed`로 기록 |
| 광고 카드 화면 | 있음 | 피드의 광고 카드가 `ad.viewed`·`ad.exposed`·`ad.clicked`를 보냄 |
| 게시물 더보기, 이미지 확대, 관심 없음, 공유 버튼 | **기능 자체가 없음** | 잴 대상이 없어 이번에 넣지 않음. 채팅으로 공유한 것은 `message.created`의 `post_share`로 알 수 있음 |

재사용할 것: 무한 스크롤의 관찰 방식(`composables/infinite.js`), 공용 요청 함수(`api()`), 광고 노출 토큰(`modules/ads/token.py`), 이벤트 기록 함수(`common/event_log.py`), 횟수 제한(`common/ratelimit.py`).

웹 화면은 로그인해야 볼 수 있으므로, 화면에서 나오는 이벤트에는 항상 회원이 있습니다.

## 2. 원칙

| 원칙 | 이유 |
|---|---|
| **노출 한 번에 요약 이벤트 하나**만 보냄 | 노출·유효 노출·체류·이탈을 따로 보내면 양이 약 4배가 됨 |
| 화면은 **잰 값**만 보내고, "관심 있음"이나 "건너뜀"은 나중에 계산 | 기준이 바뀌어도 옛 데이터로 다시 계산할 수 있음 |
| MariaDB에 저장하지 않음 | 5천 명이면 하루 60만 건. Outbox에 넣으면 글쓰기와 같은 DB에 부담이 감 |
| 측정이 실패해도 **서비스는 그대로** 동작 | 부가 기능이 화면을 막으면 안 됨 |
| 보인 시간과 실제로 본 시간을 구분 | 화면에 있었다고 읽은 것은 아님. 이 값은 "보인 시간"임 |

## 3. 이벤트

공통 겉모양은 Kafka 명세와 같고, 아래 세 필드를 더합니다. 이름은 기존 규칙(`대상.동작한`)을 따릅니다.

| 필드 | 만드는 곳 | 뜻 |
|---|---|---|
| `event_id` | **화면** | UUID. 다시 보내도 같아서 중복을 거를 수 있음 |
| `session_id` | 화면 | 탭 하나의 이용 단위. 30분 동안 쓰지 않으면 새로 만듦. 로그인 세션과 관계없음 |
| `received_at` | 서버 | 서버가 받은 시각 |

`user_id`는 서버가 로그인 정보로 채우며, 화면이 보낸 값은 무시합니다. `author_id`와 `campaign_id`도 화면이 보내지 않습니다. 글 번호나 광고 토큰으로 알 수 있습니다.

### 3.1 1차 (P0)

**`post.exposed`**: 게시물이 화면에 보였다가 사라질 때 한 번

```json
{ "impression_id": "5b0c…", "post_id": 50605, "content_type": "image",
  "surface": "home_recommended", "position": 12, "nth": 1,
  "visible_ms": 5210, "max_continuous_ms": 4800, "primary_ms": 4900,
  "max_ratio": 1.0, "exit_reason": "scroll" }
```

| 필드 | 뜻 |
|---|---|
| `impression_id` | 이번에 보인 것의 번호. 동영상·광고 이벤트와 연결 |
| `content_type` | `text`·`image`·`video` |
| `surface` | `home_recommended`·`home_latest`·`home_following`·`post_detail` |
| `position` | 목록에서 몇 번째(1부터). 상세는 `null` |
| `nth` | 이 세션에서 같은 글을 몇 번째 보는지. 2 이상이면 다시 본 것 |
| `visible_ms` | 기준 이상 보인 시간의 합 |
| `max_continuous_ms` | 끊기지 않고 보인 가장 긴 시간 |
| `primary_ms` | 화면에서 **가장 크게 보인 글**이었던 시간. 여러 글이 함께 보일 때 구분 |
| `max_ratio` | 가장 많이 보였을 때의 비율(0~1) |
| `exit_reason` | `scroll`·`navigate`·`hidden`(탭 전환·종료)·`removed` |

**`post.viewed`**: 상세를 열었을 때 바로 한 번. 기존 명세와 같습니다. 상세에 머문 시간은 닫을 때 `post.exposed`(`surface: post_detail`)로 보냅니다.

**`video.watched`**: 동영상을 한 번이라도 재생했을 때, 게시물이 사라질 때 한 번

```json
{ "impression_id": "5b0c…", "post_id": 50605, "surface": "home_recommended",
  "duration_ms": 31000, "watched_ms": 18200, "covered_ms": 17000,
  "max_progress_pct": 55, "play_count": 1, "pause_count": 1, "seek_count": 0,
  "replay_count": 0, "autoplay": false, "completed": false }
```
- `watched_ms`는 실제로 재생된 시간, `covered_ms`는 **겹치지 않게 본 구간의 길이**입니다. 건너뛴 구간은 둘 다에 들어가지 않습니다.
- 25·50·75% 도달은 `covered_ms / duration_ms`로 계산합니다. 재생·정지·진행마다 이벤트를 보내지 않습니다.
- `completed`는 전체의 95% 이상을 봤을 때 `true`입니다.
- 탭을 숨기거나, 다른 창을 쓰거나, 메뉴에 가리거나, 화면 밖으로 나간 동안 재생된 것은 넣지 않습니다. 버퍼링으로 멈춘 시간도 뺍니다.
- 재생 중에 탭이나 화면을 벗어났다 돌아오면 새 노출로 이어서 재고, `play_count`는 1부터 셉니다.
- 한 게시물에서 동영상을 여러 개 재생하면 동영상마다 하나씩 보냅니다. `impression_id`는 같습니다.
- 재생 위치는 약 0.25초마다 확인하므로, 건너뛰기 한 번마다 최대 0.25초가 빠질 수 있습니다.

**`bookmark.added`, `bookmark.removed`**: 서버가 Outbox로 기록합니다.

### 3.2 광고

| 이벤트 | 언제 | 내용 |
|---|---|---|
| `ad.viewed` | 유효 노출 조건을 채운 순간 한 번 | `impression_token`, `visible_ms` |
| `ad.exposed` | 사라질 때 한 번 | `impression_token` + `post.exposed`의 시간 필드 |
| `ad.clicked` | 눌렀을 때 | `impression_token` |

- 서버가 토큰을 확인해 `impression_id`, `creative_id`, `campaign_id`를 채우고 토큰은 지웁니다. 위조·만료·다른 회원의 토큰은 버립니다. 모았다가 다시 보내는 시간을 고려해 만료 뒤 2분까지는 받습니다.
- `ad.exposed`에는 `surface`, `position`, `nth`도 들어갑니다. `nth`는 이 세션에서 같은 소재를 몇 번째 보는지입니다.
- `ad.viewed`는 받은 광고 하나에 한 번입니다. 목록을 되살려 같은 광고를 다시 봐도 보내지 않습니다.
- 측정 방법은 게시물과 같은 모듈을 쓰고 기준만 다르게 둡니다.

### 3.3 검색 행동

| 행동 | 이벤트 | 기록 기준 |
|---|---|---|
| 검색 결과 첫 조회 | `search.completed` | 결과가 없어도 성공한 조회마다 새 `search_id`를 한 번 발급 |
| 탭 또는 정렬 변경 | `search.refined` | 같은 검색에서 달라진 항목(`change=scope` 또는 `sort`)과 변경 후 범위·정렬을 기록 |
| 검색 결과 한 쪽 반환 | `search.served` | [서버가 보낸 순서](../../data-pipelines/transforms/LAKE_DAILY.md#검색-결과와-클릭)를 기록. 실제 화면 노출은 `post.exposed`로 따로 측정 |
| 게시글·사용자·태그 열기 | `search.result_clicked` | 선택한 항목의 종류·번호·순위와 당시 범위·정렬을 기록 |

검색 완료·조건 변경·결과 반환 이벤트는 서버가 만듭니다. 검색어는 기존 검색어 사전의 `keyword_id`로만 연결합니다. 클릭은 화면이 [검색 API](api-spec-user.md#get-apisearch)에서 받은 결과 토큰만 공용 전송 대기열에 넣습니다. 검색어, 핸들, 태그 이름과 토큰은 행동 메시지에 넣지 않습니다.

- `rank`는 해당 범위 안에서 1부터 셉니다. 전체 탭은 유형별로 따로 세고 다음 쪽은 앞서 반환한 항목 수만큼 이어 셉니다. `sort`는 게시글 탭에서만 바뀌며 다른 범위에서는 기본값 `latest`를 씁니다.
- 정상 응답 한 쪽마다 `search.served`를 남깁니다. 멘션·채팅용 사용자 제안과 실패한 응답은 제외합니다. 글이 없는 쪽과 사용자·태그 탭에서는 `post_ids=[]`입니다. 광고, 사용자·태그 번호, 검색어, 본문, 커서, 방문 번호, 토큰은 넣지 않습니다.
- 같은 검색에서 여러 결과를 열 수 있습니다. 클릭은 같은 `event_id`를 다시 받은 경우만 중복으로 처리합니다. 검색량은 완료 이벤트로 셉니다. [기획서 S11](../planning/tmi-service-spec.md)의 클릭률을 계산할 때는 결과가 있는 검색 중 10분 내 유효한 클릭이 있는 `search_id`를 한 번씩 셉니다. 토큰 수명과 지표 관찰 시간은 별도로 적용합니다.
- 결과에서 돌아올 때는 같은 계정의 목록을 보관하는 동안(10분) 이전 검색을 이어갑니다. 이어 받기, 동일 탭 재조회, 멘션 자동완성, 채팅 상대 찾기와 실패한 검색은 검색량에서 제외합니다. 태그 결과를 누르면 클릭만 남고 직접 태그 주소 방문과 추천 태그는 제외합니다.
- SNS 서버 모두에 같은 `IMPRESSION_SIGNING_KEY`를 설정합니다. 서명 대상은 광고와 구분합니다. 문맥은 첫 결과 발급 후 30분간 같은 계정·방문·검색어에서 유효합니다. 클릭은 전송 지연에 한해 120초를 더 허용합니다. 서명 키가 없으면 첫 검색만 검색량에 반영합니다. 문맥을 검증할 수 없는 후속 응답은 이전 검색과 연결하지 않고 해당 쪽 안의 순위만 기록합니다.
- 배포할 때 MongoDB 수집기와 Spark 정제 로직을 먼저 갱신합니다. 행동 Outbox를 쓰는 환경에서는 [발행기와 커넥터](../../infra/debezium/README.md)도 먼저 갱신합니다. 이후 SNS 백엔드, 화면 순으로 반영합니다.

### 3.4 후속 (P1)

탐색·검색·프로필의 격자 화면 노출, 화면별 이용 시간(`screen.left`), 댓글 영역 체류, 상세의 사진 넘기기, 프로필 방문, 스크롤 깊이.

격자는 한 화면에 15개 안팎이 함께 보여 체류 시간의 뜻이 약하고 이벤트가 크게 늘어납니다. 그래서 1차에서 뺐습니다.

## 4. 재는 방법

### 4.1 기준값

코드의 한 파일(`services/sns/frontend/src/tracking/config.js`)에 모아 둡니다. **업계 표준이 아니라 처음 써 보는 값**입니다. 데이터가 쌓이면 분포를 보고 고칩니다.

| 대상 | "보인다"의 기준 | 유효 노출 |
|---|---|---|
| 게시물 | 게시물의 50% 이상, **또는** 화면 높이의 50% 이상을 차지 | 화면에서 판정하지 않음 |
| 광고(이미지) | 50% 이상 | 끊기지 않고 1초 |
| 큰 광고(242,500px² 이상) | 30% 이상 | 끊기지 않고 1초 |
| 광고(동영상) | 50% 이상이고 재생 중 | 끊기지 않고 2초 |

- 화면보다 긴 게시물은 50%를 채울 수 없어 "화면 높이의 50%" 조건을 함께 씁니다.
- 광고 기준은 [Google Active View](https://support.google.com/displayvideo/answer/3214556)를 따랐습니다. 이미지 광고의 "끊기지 않고"는 이 문서에 없고 요청서의 기준입니다.
- 건너뜀·관심 같은 등급은 화면에서 정하지 않고 [9장](#9-모은-데이터로-계산할-지표)에서 계산합니다. [LinkedIn](https://www.linkedin.com/blog/engineering/feed/leveraging-dwell-time-to-improve-member-experiences-on-the-linkedin-feed)도 실제 데이터를 분석해 건너뜀 기준을 정했습니다.

### 4.2 시간을 멈추는 경우

| 상황 | 처리 |
|---|---|
| 다른 탭으로 이동, 창 최소화 | 돌아올지 알 수 없으므로 그때까지 잰 것을 `exit_reason: hidden`으로 보냄. 돌아오면 새 노출로 잼(`nth`가 1 늘어남) |
| 다른 창을 쓰는 중(포커스 없음) | 멈추고, 돌아오면 이어서 잼. 연속 시간은 새로 시작. [Google Analytics](https://support.google.com/analytics/answer/11109416)와 같은 기준 |
| 60초 동안 입력·스크롤 없음 | 마지막 입력 뒤 60초까지만 인정. **동영상 재생 중이면 계속 잼** |
| 게시물 메뉴·신고 창, 알림 패널이 열림 | 멈춤. 브라우저는 다른 것에 가려진 상태를 알려 주지 않으므로 화면 코드가 알려 줌 |
| 상세를 엶 | 피드가 사라지므로 피드 측정이 끝나고 상세 측정이 시작됨 |
| 0.5초 안에 사라졌다 다시 보임 | 같은 노출로 봄. 스크롤 떨림이나 다시 그리기로 늘지 않게 함 |

### 4.3 화면 모듈

```
services/sns/frontend/src/tracking/
  config.js      기준값
  clock.js       탭·포커스·입력·가림을 보고 지금 시간을 재도 되는지 판단
  exposure.js    관찰자 하나로 모든 게시물의 보인 시간을 잼
  visit.js       이용 단위 번호(session_id)와 글마다 본 횟수(nth)
  queue.js       모아서 보내기, 다시 보내기
  index.js       위를 연결하고 브라우저 이벤트를 받음
  video.js       동영상 하나의 시청 시간을 잼
composables/exposure.js   게시물 카드의 useExposure(), 가리는 창의 useCover()
```

- 관찰자(`IntersectionObserver`)는 **전체에 하나만** 두고 타이머를 게시물마다 만들지 않습니다. 보이는 상태가 바뀔 때 `performance.now()`의 차이만 더합니다.
- 본 구간은 재생 위치가 이어지는 동안만 직접 더합니다. 브라우저의 `video.played`에는 탭을 숨긴 동안 재생된 구간도 들어가 쓰지 않습니다.
- 게시물 카드가 사라질 때 관찰을 해제합니다. 화면 디자인은 바꾸지 않습니다.
- 지원하지 않는 브라우저에서는 아무것도 하지 않습니다.
- 메뉴에 가려져 있던 동안만 떠 있던 글처럼 보인 시간이 0이면 보내지 않습니다.
- 로그아웃하면 남은 이벤트를 먼저 보내고(최대 1초 기다림) 이용 단위를 새로 만듭니다. 다음에 로그인한 회원의 기록과 섞이지 않게 합니다.

### 4.4 보내기

| 항목 | 값 | 이유 |
|---|---|---|
| 보내는 때 | **30초마다** 또는 20건이 모이면, 그리고 탭을 떠날 때 | 10초로 하면 요청이 3배가 됨([6장](#6-데이터량과-성능)) |
| 떠날 때 | `visibilitychange`에서 `fetch`의 `keepalive`로 전송 | [종료 이벤트보다 확실함](https://developer.mozilla.org/en-US/docs/Web/API/Navigator/sendBeacon). 한 번에 64KB까지 |
| 실패하면 | 같은 `event_id`로 최대 3번, 간격을 늘려 다시 보냄. 그래도 안 되면 버림 | 서버 장애 때 요청이 몰리지 않게 함 |
| 모아 두는 양 | 최대 200건. 넘으면 오래된 것부터 버림 | 메모리 제한. 새로고침하면 사라짐 |
| 4xx 응답 | 다시 보내지 않음 | 다시 보내도 같음 |

기존 명세의 "프론트는 다시 보내지 않고 버립니다"를 바꾸는 것입니다. `event_id`를 화면이 만들어 중복을 거를 수 있게 됐기 때문입니다.

## 5. 수집 API

새 경로를 만들지 않고 명세에 있던 `POST /api/events`를 구현합니다.

```json
{ "session_id": "a1b2…", "sent_at": "2026-12-23T02:05:21.000Z", "device": "mobile",
  "events": [ { "event_id": "…", "event_type": "post.exposed", "occurred_at": "2026-12-23T02:05:07.123Z", "payload": { } } ] }
```

응답은 `202 { "accepted": 19, "rejected": 1 }`입니다. 한 건이 잘못돼도 나머지는 받습니다.

| 항목 | 규칙 |
|---|---|
| 크기 | 한 번에 20건, 64KB까지 |
| 횟수 | 회원당 1분에 30번. 넘으면 429 |
| 허용 이벤트 | 화면에서 생기는 것만. `like.added`처럼 서버가 확정하는 이벤트를 보내면 거절 |
| 값 검사 | 시간은 0 이상 1시간 이하, `max_continuous_ms ≤ visible_ms`, 비율은 0~1 |
| 시각 | 사용자 기기의 시계가 틀릴 수 있어, `sent_at`과 받은 시각의 차이만큼 `occurred_at`을 보정. 하루보다 오래된 것은 거절 |
| 글이 있는지 | 확인하지 않음. DB 조회가 늘어남. 받는 쪽에서 걸러냄 |
| 보내기 | Kafka 전송 대기열에 넣고 바로 202. 대기열이 가득 차면 503 |

- 로그인 확인에만 DB를 쓰고, **확인이 끝나면 바로 DB 연결을 돌려줍니다.** 이벤트마다 DB를 쓰지 않습니다. 예외로 CPC 광고 클릭만 예산에서 비용을 빼려고 씁니다(#286).
- Kafka 전송은 `common/event_log.py` 한 곳에서 합니다. `KAFKA_BOOTSTRAP_SERVERS`가 없으면 표준 출력에 남기므로 Kafka보다 먼저 만들 수 있습니다.
- 값을 조작해 보낼 수 있으므로 **광고 과금이나 순위에 바로 쓰지 않습니다.**

## 6. 데이터량과 성능

가정: 한 사람이 하루 게시물 100개를 평균 5초씩 봄. 이벤트는 노출 1건에 동영상·상세 등을 더해 1.2건. 이벤트 하나는 실제로 만들어 재니 약 520바이트. 하루의 15%가 가장 바쁜 1시간에 몰리고, 그 안에서 순간 최대는 평균의 2배.

| 하루 이용자 | 이벤트/일 | 평균 / 최대(초당) | Kafka 7일 보관 | MongoDB 30일(압축 전, 색인 포함) |
|---:|---:|---:|---:|---:|
| 5,000 | 60만 | 7 / 50 | 2.6GB | 14GB |
| 10,000 | 120만 | 14 / 100 | 5.3GB | 28GB |
| 50,000 | 600만 | 69 / 500 | 26GB | 141GB |

**모아 보내면 API 요청이 얼마나 줄어드나 (최대 시점, 초당)**

| 하루 이용자 | 한 건씩 | 10초마다 | **30초마다** |
|---:|---:|---:|---:|
| 5,000 | 50 | 21 | **7** |
| 10,000 | 100 | 42 | **14** |
| 50,000 | 500 | 208 | **69** |

- 백엔드(1 vCPU)는 검색 초당 25건에서 CPU가 가득 찼습니다. 수집 요청은 검색보다 가볍지만 **10초 간격은 부담이 커서 30초로 정했습니다.** 화면은 이미 30초마다 알림·메시지 수를 확인하고 있어 이용자당 요청이 크게 늘지는 않습니다.
- 5만 명이면 백엔드 한 대로 부족합니다. 백엔드를 늘리거나 수집을 분리해야 합니다.
- MongoDB에는 원본을 **30일만** 두고, 그 뒤에는 하루 단위 집계만 남기는 것을 제안합니다. 180일을 그대로 두면 이용자 5천 명에도 약 84GB입니다.
- 요청이 몰리면 멈추던 문제([#216](https://github.com/encore-ai-campus/mlo-03-p3-team3/issues/216))는 v0.12.0으로 운영에 배포했습니다. 64명 이상에서 멈추지 않는지는 부하 테스트로 확인해야 합니다.

**켜기 전에 확인할 것:** 수집 요청을 섞은 부하 테스트에서 피드와 검색의 p95가 10% 넘게 늘지 않는지, 게시물 100개를 스크롤할 때 화면이 끊기지 않는지.

## 7. 개인정보

- 글 내용, 검색어, IP, 로그인 토큰은 넣지 않습니다. `device`는 `mobile`·`desktop`만 구분합니다.
- 누가 무엇을 얼마나 봤는지는 민감한 기록입니다. 다른 회원에게 보이지 않고, 관리자 화면에도 개인별로 보여 주지 않습니다.
- 맞춤형 광고를 끈 회원의 행동은 광고를 고르는 데 쓰지 않습니다.
- 탈퇴한 회원의 기록은 MongoDB에서 지웁니다.

## 8. 시험할 상황

| # | 상황 | 기대하는 결과 |
|---:|---|---|
| 1 | 5초 보고 스크롤 | `visible_ms` 약 5,000, `exit_reason: scroll` |
| 2 | 0.2초 만에 지나감 | 이벤트는 남고 `visible_ms` 약 200 |
| 3 | 보던 중 다른 탭에 30초 | 30초가 들어가지 않음 |
| 4 | 같은 글을 다시 봄 | `impression_id`가 다르고 `nth: 2` |
| 5 | 광고 0.6초씩 두 번 | `ad.viewed` 없음, `ad.exposed`의 합은 1,200 |
| 6 | 광고 1.5초 연속 | `ad.viewed` 한 번 |
| 7 | 동영상 재생 후 정지 | 정지한 시간은 `watched_ms`에 없음 |
| 8 | 동영상을 건너뜀 | 건너뛴 구간은 `covered_ms`에 없음, `seek_count` 1 |
| 9 | 동영상을 두 번 봄 | `watched_ms`는 두 배, `covered_ms`는 그대로, `replay_count` 1 |
| 10 | 새로고침·창 닫기 | 보던 글까지 전송 |
| 11 | 네트워크 끊김 | 같은 `event_id`로 다시 보냄 |
| 12 | 같은 이벤트를 두 번 받음 | MongoDB에 한 건 |
| 13 | 화면보다 긴 글, 두 글이 함께 보임 | 긴 글도 재짐, `primary_ms`로 구분 |
| 14 | 로그인하지 않음 | API는 `user_id: null`로 받음. 지금 웹에서는 생기지 않음 |
| 15 | 수집 API 장애 | 피드·댓글이 정상 동작하고 오류를 보이지 않음 |

시간 계산은 가짜 시계로 단위 테스트하고, 1·3·10·15번은 실제 브라우저에서 확인합니다.

## 9. 모은 데이터로 계산할 지표

화면은 잰 값만 보내고, 아래는 모두 나중에 계산합니다. 기준이 바뀌면 원본(30일)으로 다시 계산합니다.

### 9.1 게시물

| 지표 | 계산 |
|---|---|
| 관심 등급 | `visible_ms` 기준. 건너뜀 0.5초 미만, 훑어봄 0.5~2초, 조회 2~5초, 관심 5~15초, 높은 관심 15초 이상 |
| 건너뜀 비율 | 건너뜀 노출 수 ÷ 전체 노출 수 |
| 대표 체류 시간 | `visible_ms`의 **중앙값**. 평균은 켜 둔 채 자리를 비운 기록 하나에 크게 흔들려 쓰지 않음 |
| 정규화 체류 시간 | `visible_ms` ÷ 예상 소비 시간. 3을 넘으면 3으로 봄 |
| 동영상 시청 비율 | `covered_ms` ÷ `duration_ms` × 100 |
| 동영상 완주율 | `completed`인 시청 수 ÷ 시청 수 |

**예상 소비 시간**은 길이가 다른 글을 비교하려고 씁니다. 20자 글을 8초 본 것과 2,000자 글을 8초 본 것은 뜻이 다릅니다.
- 처음에는 정해 둔 값으로 계산합니다. **피드에 보이는 글자 수**(제목 + 본문 앞 120자) ÷ 초당 13자, 사진 글은 3초를 더하고, 최소 1초입니다.
- 초당 13자는 한국어를 소리 없이 읽는 속도가 [분당 평균 약 202어절](https://synapse.koreamed.org/articles/1010565)이었다는 연구에, 한 어절이 띄어쓰기를 포함해 약 4자라는 **가정**을 곱한 값입니다. 사진 3초는 근거가 없는 가정입니다.
- 동영상은 계산하지 않고 시청 비율로 봅니다.
- 데이터가 쌓이면 **같은 유형·비슷한 길이의 글들이 실제로 받은 체류 시간의 중앙값**으로 바꿉니다.
- 노출이 50번보다 적은 글은 값을 보여 주지 않습니다(제안). 몇 명만 본 글의 값은 믿기 어렵습니다.

**집계** (#256, [`post_dwell.py`](../../data-pipelines/transforms/post_dwell.py))
- 한국 시간 하루마다 글별로 계산해 `tmi_admin.post_dwell_daily`에 넣습니다. 그날 행을 통째로 바꾸므로 다시 돌려도 결과가 같습니다.
- 서버에서는 [systemd 타이머](../../data-pipelines/transforms/README.md)가 매일 새벽 4시에 전날 것을 계산합니다.
- **피드에서 본 것과 상세에서 본 것을 따로 셉니다.** 관심 등급, 건너뜀, 대표 체류 시간은 피드 노출만 씁니다. 섞으면 상세를 연 글의 노출이 두 배가 됩니다.
- 동영상 시청 비율도 재생이 50번보다 적으면 비워 둡니다.
- 가입해서 쓰는 가상 회원은 실제 회원처럼 셉니다. 시뮬레이터 이벤트(`session_id`가 `feed0257`로 시작) 중 DB에 없는 회원(90억번대)의 것만 뺍니다. 광고 집계(9.2)는 시뮬레이터 이벤트를 모두 뺍니다.
- MongoDB의 `user_activities`에서 그날의 이벤트를 읽습니다(`--mongo`). 파일로도 계산할 수 있습니다(`--file`). 광고 집계(9.2)도 같습니다.
- MongoDB의 원본은 30일 뒤 지워집니다. 시작한 지 30일이 지난 날은 줄어든 숫자로 덮어쓰지 않도록 계산을 거절합니다.
- 유형별 열람 수(`content_hourly.views`)는 [시간별 Spark 배치](../../data-pipelines/transforms/CONTENT_HOURLY.md)가 채웁니다. 글별 열람 수는 `detail_views`에 있습니다.

### 9.2 광고

CTR·CVR·CPM의 정의는 [기획서 §4.15](../planning/tmi-service-spec.md)를 따릅니다. CTR과 CPM은 **유효 노출**을 기준으로 하므로, 전체 노출로 나누는 일반적인 CTR·CPM과 다릅니다.

| 지표 | 계산 |
|---|---|
| 유효 노출률 | 유효 노출 ÷ 화면에 나타난 노출 × 100 |
| 대표 노출 시간 | 노출 하나가 보인 시간(`ad.exposed`의 `visible_ms` 합)의 중앙값 |
| 광고 피로도 | 같은 회원이 같은 소재를 본 횟수(1번째, 2번째, …)별 유효 노출률과 대표 노출 시간의 변화 |

매출 정보가 없으므로 ROAS와 CPA는 계산하지 않습니다. 화면이 보낸 `ad.viewed`를 그대로 믿지 않고, `max_continuous_ms`와 `max_ratio`가 [4.1](#41-기준값)의 기준을 넘는지 집계할 때 다시 확인합니다.

**집계** (#259, [`ad_performance.py`](../../data-pipelines/transforms/ad_performance.py))
- 노출은 `impression_id`로 셉니다. 스크롤해서 다시 봐도 같은 노출이고, 보인 시간은 더합니다.
- **유효 노출:** 끊기지 않고 1초 이상 보였고 광고의 50% 이상이 보인 노출입니다. 0.6초씩 두 번은 아닙니다. 30~50%만 보였으면 `ad.viewed`가 함께 있을 때만 인정합니다. 큰 광고(30% 기준)인지는 화면만 알기 때문입니다.
- **무효 클릭:** 같은 노출의 두 번째 클릭과, 같은 회원이 같은 소재를 30초 안에 다시 누른 것입니다. 이상 행동 계정의 클릭은 빼지 않고 [검토 대기열(N09)](../../data-pipelines/transforms/AD_MART.md#이상-클릭-검토n09)에 올립니다.
- 광고 피로도는 하루 안에서 몇 번째로 봤는지로 셉니다. 날짜가 바뀌면 1번째부터 다시 셉니다.
- 단가와 예산은 집계할 때의 값을 씁니다. 단가를 바꾼 뒤 지난날을 다시 계산하면 지출이 달라집니다.
- 리포트는 [관리자 API §3.4](api-spec-admin.md#34-get-apiadminadsreports)에 있습니다.

### 9.3 실시간

최근 5분의 체류 시간이 평소보다 급증한 글, 좋아요는 적지만 정규화 체류 시간이 긴 글, 노출은 많은데 건너뜀 비율이 높은 글을 찾습니다. 데이터가 적으면 우연한 변화와 구분하기 어려우므로 최소 노출 수를 둡니다.

실시간 도배 탐지는 [따로 있는 작업](../../data-pipelines/transforms/ABUSE_WATCH.md)이 맡습니다. 급증한 글 찾기는 [Spark 작업](../../data-pipelines/transforms/POST_SURGE.md)으로 만들었고, 관리자 화면의 콘텐츠·상호작용에서 봅니다(#261). 서버 설치는 남아 있습니다. 나머지 두 목록은 하루 집계로 같은 화면에 있습니다(#258).
