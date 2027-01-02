# 요청서 6. 꾸준히 쓰는 작성자를 찾는 주간 성장 리포트

> 콘텐츠운영팀이 데이터팀에 보내는 협조 요청서입니다. 부서는 가상이고, 기능과 데이터의 현재 상태는 2026-12-29 develop 코드에서 확인했습니다. 목표값은 모두 제안입니다.
>
> **이번 개발은 AI-ready 데이터까지입니다.** 모델 학습, 배포, 운영(MLOps)은 [추후 단계](#9-추후-단계-mlops)에서 합니다.

**[구현 흐름과 확인 방법](../../../data-pipelines/README.md#6-작성자-성장)**

**구성도:** [데이터 흐름](../../design/diagrams/data-flow.png) · [서비스 흐름](../../design/diagrams/service-flow.png) · [통합 파이프라인](../../design/diagrams/pipeline.png) (이 요청서는 6번)

[주간 집계](../../../data-pipelines/transforms/CREATOR_WEEKLY.md)에서 직전 주 잠정치와 전전 주 확정치를 구분하세요. [관리자 표 게시](../../design/creator-growth-admin-serving.md)와 [심사 API](../../design/creator-growth-admin-api.md)에서 조회할 수 있는 주와 판정 조건을 확인하세요.

| 요청 부서 | 받는 부서 | 팩트 테이블 | AI가 쓸 데이터 |
| --- | --- | --- | --- |
| 콘텐츠운영팀 | 데이터팀 | `fact_creator_week` 작성자 한 명의 한 주가 한 행 | 작성자 성장 학습 자료 |

## 1. 협조 배경

콘텐츠운영팀은 꾸준히 글을 쓰는 작성자를 찾아 보상하려 합니다. 하지만 **누가 노출과 반응을 실제로 만들고 있는지 알 수 없습니다.** 글의 하루 표(`post_daily`)에는 작성자가 없고, 회원의 하루 표(`user_daily`)는 그 회원이 한 일만 셉니다. 받은 반응은 어디에도 없습니다.

팔로워 수도 프로필을 열 때 DB에서 세는 지금 값뿐입니다. 지난주보다 늘었는지 줄었는지는 남지 않습니다.

## 2. 시나리오

1. 한 회원이 매주 두세 개씩 캠핑 장비 후기를 올립니다. 좋아요는 많지 않지만 북마크와 댓글이 꾸준히 붙습니다.
2. 다른 회원은 한 달 전 글 하나가 크게 퍼졌고, 그 뒤로는 글을 쓰지 않습니다.
3. 지금 운영자는 두 사람을 구분할 수 없습니다. 좋아요 수만 보면 두 번째 회원이 앞섭니다.
4. 데이터팀이 매주 월요일 작성자마다 지난주의 노출, 열람, 받은 반응, 팔로워 증감, 쓴 글 수를 한 행으로 만듭니다.
5. 운영자는 활동 주 기준을 설정해 꾸준한 작성자를 찾고, 반응률 상승 추이를 참고합니다. 예를 들어 잠정 검토값인 최근 8주 중 6주를 적용하면 기준을 충족한 작성자만 목록에 남습니다. 운영 기본값은 운영 데이터를 확인한 뒤 정합니다.
6. **보상할지는 운영자가 정합니다.** 목록에는 그 주에 숨겨진 글 수와 제재 여부를 함께 보여 줘, 반응을 부풀린 작성자를 거를 수 있게 합니다.

## 3. 지금 있는 것과 없는 것

| 항목 | 상태 |
| --- | --- |
| 글별 하루 노출, 열람, 동영상, 좋아요, 북마크, 댓글, 본 사람 수(`post_daily`) | 작업은 있음. **작성자 열이 없음** |
| 활동마다 회원과 글을 한 행으로 모으는 계산(`mart.py`의 `acts()`) | 있음. 여기에 작성자를 붙이면 됨 |
| 글의 작성자 | 글 이벤트(`post.*`의 `author_id`)에만 있음. **노출, 열람, 좋아요, 북마크 이벤트에는 없음** |
| 팔로우와 취소(`relations`) | 있음. **차단과 탈퇴로 지워진 팔로우는 이벤트가 없음** |
| 작성자의 주간 표, 팔로워 수의 과거 값 | **없음** |
| 보상 후보를 보는 화면 | **없음** |

이벤트별로 담긴 값은 아래와 같습니다. 모두 [이벤트 계약](../../../contracts/events)과 [레이크 표 정의](../../../data-pipelines/transforms/lake.py)에서 확인했습니다.

| 이벤트 | 토픽 | 작성자를 아는 방법 | 레이크의 표 |
| --- | --- | --- | --- |
| `post.created` 등 글 변경 6종 | `tmi.posts.changed.v1` | `author_id`가 있음 | `post_changes` |
| `comment.created` 등 댓글 변경 6종 | `tmi.comments.changed.v1` | `author_id`는 **댓글을 쓴 회원**. 글의 작성자는 `post_id`로 찾음 | `comment_changes` |
| `post.exposed`, `post.viewed`, `video.watched` | `tmi.activity.recorded.v1` | `post_id`만 있음. 글로 찾음 | `post_exposures`, `post_views`, `video_watches` |
| `like.*`, `bookmark.*` | `tmi.activity.recorded.v1` | `user_id`, `post_id`만 있음. 글로 찾음 | `reactions` |
| `follow.created`, `follow.removed` | `tmi.activity.recorded.v1` | `followee_id`가 작성자 | `relations`의 `target_user_id` |
| `account.withdrawn`, `block.*`, `moderation.*` | `tmi.ops.recorded.v1` | `user_id`, `target_id` | `account_events`, `relations`, `safety_events` |

**메워야 할 빈 곳**

- **글과 작성자를 잇는 표가 오래가지 않습니다.** `post_changes`는 Silver에 180일, Bronze에는 30일만 있습니다. 그보다 오래된 글은 처음 옮긴 기록(`post.captured`)도 지워져 작성자를 찾을 수 없습니다. 그래서 [요청서 1](01-feed-personalization.md)이 만들 글의 하루 사본 `clean.posts`(`author_id`, `post_status`)를 함께 씁니다. 사본을 뜨려면 Spark 계정에 `tmi.posts.author_id` 읽기 권한이 더 필요합니다.
- **팔로워가 줄어든 것을 다 셀 수 없습니다.** 차단하면 양쪽 팔로우를, 탈퇴하면 그 회원의 팔로우를 DB에서 지우지만 `follow.removed`를 남기지 않습니다. `block.created`와 `account.withdrawn`은 있지만, 그때 팔로우였는지는 이벤트만으로 알 수 없습니다. 그래서 요청서 1의 팔로우 하루 사본 `clean.follows`로 주말의 팔로워 수를 재고, 잃은 팔로워는 지난주 팔로워 + 새 팔로워 − 이번 주 팔로워로 셉니다.
- **자기 글에 한 반응이 섞입니다.** 자기 글에 좋아요를 누를 수 있고, 자기 글에 댓글도 답니다. 작성자를 붙인 뒤 뺍니다. [요청서 5](05-member-retention.md)의 받은 반응도 같은 함수로 세고 똑같이 뺍니다.
- **가상 회원은 실제 회원처럼 셉니다(2026-12-29 결정).** 작성자로도, 반응한 회원으로도 빼지 않습니다. 요청서 5의 `clean.users`에 있는 `is_virtual`은 참고용 열로만 둡니다.
- MongoDB의 `user_activities`는 30일 뒤 지워지므로 이 리포트의 원천으로 쓰지 않습니다. HDFS의 `/clean`을 씁니다.

## 4. 데이터 요구사항

| 번호 | 요구사항 | 완료 기준 | 순위 |
| --- | --- | --- | --- |
| CRG-D1 | 작성자 한 명의 한 주(월요일~일요일, 한국 시간)를 한 행으로 만든다. 그 주에 글을 썼거나 받은 활동이 있는 회원만 | `dt`, `author_id` 중복 0건 | P0 |
| CRG-D2 | 노출, 열람, 좋아요, 북마크, 받은 댓글을 글의 작성자에 붙인다. **자기 글에 한 것은 뺀다** | 자기 활동을 빼기 전 합계가 그 주 `post_daily`의 합과 같음 | P0 |
| CRG-D3 | 새 팔로워와 잃은 팔로워, 주말의 팔로워 수를 붙인다 | 작성자 20명을 골라 같은 날 `clean.follows` 사본의 수와 차이 0 | P0 |
| CRG-D4 | 반응률과 성장 지표를 낸다: 지난 4주 대비 변화, 반응률이 연속으로 오른 주 수, 최근 8주 중 글을 쓴 주 수 | 회원에게 받은 노출이 100번보다 적은 주는 반응률을 비움 | P0 |
| CRG-D5 | 작성자 성장 학습 자료를 만든다 | [6장](#6-저장-위치와-ai가-쓸-데이터)의 조건을 모두 지킴 | P1 |

- **노출**은 피드 화면 세 곳(`home_recommended`, `home_latest`, `home_following`)의 `post.exposed`만 셉니다. 상세 화면은 **열람**(`post.viewed`)으로 셉니다. 섞으면 상세를 연 글의 노출이 두 배가 됩니다([행동 이벤트 명세 9.1](../../design/behavior-events.md#91-게시물)). `post_daily`는 상세 화면의 노출도 세므로 대조할 때 맞춥니다.
- **노출과 본 사람은 회원의 것만 셉니다.** 비회원은 같은 사람이 여러 번 셀 수 있어 뺍니다.
- **좋아요와 북마크는 (회원, 글) 쌍마다 한 번만 셉니다.** 껐다 켜기를 되풀이해 늘리는 것을 막습니다.
- **반응률**은 (좋아요 + 북마크 + 받은 댓글) ÷ 회원에게 받은 노출입니다. 본 사람 수는 [`post_daily`의 `viewers`](../../data/gold-dictionary.md#martpost_daily)처럼 날짜끼리 더하면 안 되므로 한 주를 한 번에 셉니다.
- 취소한 좋아요와 북마크는 세지 않고, 처음 옮긴 글과 댓글(`*.captured`)도 세지 않습니다. [`user_daily`](../../../data-pipelines/transforms/LAKE_DAILY.md#분석-표)와 같은 규칙입니다.
- 운영자와 광고 글(`status = 'ad'`)은 뺍니다. 광고주 프로필(`business_profiles`)이 쓴 일반 글은 셉니다.

## 5. 함께 개발할 기능

| 번호 | 기능 | 만들 것 | 맡을 영역 |
| --- | --- | --- | --- |
| CRG-F1 | 지워진 팔로우 기록(선택) | 차단과 탈퇴로 팔로우를 지울 때도 `follow.removed`를 남김. 이유(`unfollow`, `block`, `withdraw`)를 더하고 이벤트 버전을 올림. 잃은 팔로워 수는 사본으로 셀 수 있어, **이유별로 나눠 볼 때만** 필요 | 계정·관계 |
| CRG-F2 | 작성자 성장 화면 | 관리자 통계에 주간 작성자 목록. 반응률, 꾸준함, 팔로워 증감으로 정렬. 그 주에 숨겨진 글 수와 제재 여부를 함께 표시 | 데이터·통계 |
| CRG-F3 | 보상 후보 심사 | 관리자·운영자가 확정 주의 후보를 승인하거나 보류. 재집계로 근거가 바뀌면 기존 결정과 근거 변경을 표시. **자동으로 보상하지 않음** | 안전·운영, 데이터·통계 |

보상 자체(배지, 추천 자리 등)는 이 요청서에 넣지 않습니다. 후보를 고르는 근거까지만 만듭니다.

## 6. 저장 위치와 AI가 쓸 데이터

```mermaid
flowchart LR
    B1["Bronze · HDFS /raw<br/>글, 댓글, 행동, 운영 이벤트"] --> S["Silver · HDFS /clean<br/>기존 표 15개"]
    B2["요청서 1·5의 DB 사본<br/>clean.posts, follows, users"] --> S
    S --> G["Gold · HDFS /mart<br/>fact_creator_week"]
    P["Gold · HDFS /mart<br/>post_daily"] -.->|"대조"| G
    G --> A["AI-ready · HDFS /ai<br/>creator_growth_training"]
    A -.-> M["추후 · MinIO tmi-models<br/>학습한 모델"]
```

| 단계 | 저장 위치 | 새로 만들 것 | 이미 있는 것 |
| --- | --- | --- | --- |
| Bronze | HDFS `/raw` | 없음 | 토픽 4개 저장. 요청서 1의 `raw.db_posts`, `db_follows`, 5의 `raw.db_users`, 이 요청서의 `raw.db_moderation_actions` |
| Silver | HDFS `/clean` | 없음 | 요청서 1의 `clean.posts`, `follows`, 5의 `clean.users`, `post_exposures`, `post_views`, `reactions`, `comment_changes`, `relations`, `post_changes`, `account_events`, `safety_events` |
| Gold | HDFS `/mart` | `fact_creator_week` | `post_daily`, `user_daily` |
| AI-ready | HDFS `/ai` | `creator_growth_training`: 작성자의 8주와 그 뒤 4주의 결과 | 없음 |
| 모델(추후) | MinIO `tmi-models/creator_growth/` | 추후 학습한 모델을 버전별로 저장 | 없음 |

이 요청서의 데이터는 모두 표라서 HDFS에만 둡니다. 글의 사진은 쓰지 않습니다. 나누는 이유는 [요청서 1](01-feed-personalization.md#6-저장-위치와-ai가-쓸-데이터)에 있습니다.

**표 결정** · `python scripts/verify_lake_tables.py --find`로 `posts`, `follows`, `users`, `authors`, `moderation`, `creator`, `virtual`, `received`를 찾았습니다(2026-12-29).

| 단계 | 표 | 결정 | 만드는 작업 | 이유 |
| --- | --- | --- | --- | --- |
| Bronze | `raw.db_posts`, `raw.db_follows` | 활용 | `db_daily`(요청서 1) | 같은 DB 표의 사본은 하나(T1) |
| Bronze | `raw.db_users` | 활용 | `member_retention`(요청서 5) | |
| Bronze | `raw.db_moderation_actions` | 신규 | 이 요청서(`creator_weekly`, 2026-12-30 담당자 결정) | 조치 이벤트에 대상 종류(`target_type`)가 없어 사본으로 앎 |
| Silver | `clean.posts`, `clean.follows` | 활용 | `db_daily` | `author_id`, `post_status`(광고 글 포함), 팔로우한 시각 |
| Silver | `clean.users` | 활용 | `member_retention` | 운영자를 빼고, `is_virtual`은 참고용 |
| Silver | `post_exposures`, `post_views`, `reactions`, `comment_changes`, `relations`, `post_changes` | 활용 | `lake_daily` | |
| Gold | `mart.fact_creator_week` | 신규(`planned` 등록됨) | `creator_weekly` | 작성자의 주는 다른 표와 기간·기준이 다름(T3) |
| AI-ready | `ai.creator_growth_training` | 신규(`planned` 등록됨) | `creator_weekly` | |
| MariaDB | `tmi_admin.creator_weekly`, `creator_reviews`, `creator_weekly_publications` | 신규 | `creator_weekly`, 관리자 앱 | [제공 표 설계](../../design/creator-growth-admin-serving.md) 승인 완료. 마이그레이션은 후속 구현 PR, 운영 적용은 별도 승인. |
| 이벤트 | `follow.removed` | CRG-F1을 할 때만 값 추가(`reason`) | | 새 이벤트를 만들지 않음(T8) |

**만드는 방법**

- 새 Spark 작업(`creator_weekly.py`)을 [데이터 레이크](../../../data-pipelines/transforms/LAKE_DAILY.md)와 같은 방식으로 YARN에서 돌립니다. **매주 월요일, 데이터 레이크(05:20)와 DB 사본(`db_daily`, 05:50)이 끝난 뒤** 지난주를 만듭니다(제안).
- 활동을 모으는 부분은 `mart.py`의 `acts()`를 그대로 쓰고, `clean.posts`로 작성자를 붙입니다. 받은 반응은 요청서 5와 함께 쓰는 함수 하나로 셉니다. 같은 계산을 두 번 만들지 않습니다.
- 데이터 레이크는 늦게 온 기록이 있으면 일주일 안의 날을 다시 만듭니다. 그래서 **월요일에 만든 주는 잠정이고, 다음 월요일에 다시 만들어 확정합니다**(`is_final`). 한 주를 통째로 바꾸므로 다시 돌려도 결과가 같습니다.
- 관리자 화면은 `tmi_admin`의 주간 요약과 게시 상태를 읽습니다. [승인된 ERD](../../design/erd.md#103-계정-성장-분석-제공-표)를 기준으로 구현합니다.

**자료의 조건**

- **정답:** 기준 주 뒤 4주 가운데 3주 이상 글을 쓰고, 그 4주의 팔로워가 순증했으면 1입니다(제안). 그 사이 탈퇴하거나 정지된 작성자는 이유가 다르므로 뺍니다.
- **특징:** 기준 주까지 8주의 주별 쓴 글, 노출, 반응률, 받은 댓글, 팔로워 증감, 글을 쓴 주 수, 가입한 지 지난 주.
- **8주를 보고 4주를 기다려야 하므로, 12주가 쌓여야 첫 자료가 나옵니다.** 그동안은 CRG-D4의 규칙으로 후보를 고릅니다.
- **기준 주 뒤의 값을 특징에 넣지 않습니다.** 확정(`is_final`)된 주만 씁니다.
- **가상 회원도 빼지 않습니다.** `is_virtual`을 고르는 데만 쓸 수 있게 남기고, 가상 회원의 비율을 `_card.json`에 적습니다.
- 같은 작성자는 학습과 평가 가운데 한쪽에만 넣습니다. 앞의 주로 배우고 뒤의 주로 확인합니다.
- 글 제목, 본문, 별명, 자기소개는 넣지 않습니다. 탈퇴한 회원의 행은 지웁니다.
- 자료를 만들 때마다 기간, 행 수, 정답 비율, 뺀 조건을 적은 설명 파일(`_card.json`)을 같은 폴더에 둡니다. 폴더는 `/ai/<이름>/v=<만든 날짜>`로 나눕니다. 나중에 어떤 자료로 학습했는지 되짚을 수 있습니다.

## 7. 팩트 테이블

**`fact_creator_week`** · 한 행은 작성자 한 명의 한 주 · 주별 폴더(`dt`는 그 주의 월요일) · 365일 보관

- **담는 것:** 쓴 글 수, 회원에게 받은 노출과 열람, 본 회원 수, 받은 좋아요, 북마크, 댓글, 새 팔로워와 잃은 팔로워, 반응률, 지난 4주 대비 변화, 반응률이 오른 연속 주 수, 최근 8주의 꾸준함, 그 주에 숨겨진 글 수, 제재 수와 정지 여부.
- 열 이름과 타입은 [데이터 사전](../../data/gold-dictionary.md#martfact_creator_week)에 있습니다.
- 함께 쓰는 차원: 회원(작성자), 날짜.
- **통합 가능성:** [요청서 5](05-member-retention.md)의 `fact_member_day`에도 받은 좋아요, 댓글, 새 팔로워가 있습니다. 받은 반응을 작성자에 붙이는 계산은 한 곳에서 하고, 두 표가 함께 씁니다. **자기 글에 한 반응은 두 표 모두 뺍니다(2026-12-29 결정).**

## 8. 확인 방법과 정할 것

- 한 주를 골라 모든 작성자의 노출, 좋아요, 받은 댓글 합계를 같은 주 `post_daily`와 대조합니다. 자기 활동, 상세 화면의 노출, 작성자를 찾지 못한 글을 빼기 전의 값이 같아야 합니다.
- 작성자를 찾지 못한 글의 비율을 매주 남깁니다. 1%를 넘으면 원인을 찾습니다(제안).
- 작성자 20명의 주말 팔로워 수를 DB와 대조합니다.

| 먼저 풀려야 할 것 | 이유 |
| --- | --- |
| 요청서 1의 `clean.posts`, `clean.follows`(#429)와 Spark 계정의 `tmi.posts.author_id` 읽기 권한 | 180일보다 오래된 글의 작성자와 주말의 팔로워 수를 사본으로 찾음 |
| 요청서 5의 `clean.users`(#430)와 받은 반응을 세는 공용 함수 | 운영자를 빼고, 두 표가 같은 규칙으로 셈 |
| 데이터 레이크의 첫 실행(12월 30일 05:20) | `/clean`이 쌓여야 첫 주를 만들 수 있음. 학습 자료는 12주 뒤 |

글, 댓글, 팔로우 이벤트는 운영 전환이 끝나 Kafka로 옵니다([12월 29일 전환 기록](../../handoff/debezium-outbox-cutover.md#14-실행-기록-2026-12-29)). 그 전에 쓴 글이 있어 글 표의 사본은 그대로 필요합니다.

- [ ] 보상 후보 운영 기본값. 활동 주 기준은 설정 가능하며 최근 8주 중 6주는 잠정 검토값입니다. 운영 데이터 확인 뒤 소유자가 기본값을 정합니다.
- [x] 반응률의 분모: 회원에게 받은 노출(2026-12-29 결정)
- [x] 비회원의 노출: 넣지 않음(2026-12-29 결정)
- [ ] 후보 목록을 작성자 본인에게도 보여 줄지. 보여 주면 숫자를 부풀리려는 시도가 생길 수 있음

## 9. 추후 단계: MLOps

이번에는 만들지 않습니다. AI-ready 데이터의 완료 기준을 모두 지킨 뒤 시작합니다.

| 단계 | 할 일 |
| --- | --- |
| 시작 조건 | 확정된 주가 12주 이상 쌓이고 실제 작성자가 충분할 때. 모자라면 모델 없이 CRG-D4의 규칙만 사용 |
| 학습 | `creator_growth_training`으로 앞으로 성장할 가능성을 예측. CRG-D4의 규칙보다 나은지 뒤의 주로 채점 |
| 배포 | 매주 후보 목록의 순서에만 점수를 참고로 더함. **보상은 계속 운영자가 정함** |
| 운영 | 예측과 4주 뒤의 실제 결과를 비교하고, 맞는 비율이 떨어지면 다시 학습 |
