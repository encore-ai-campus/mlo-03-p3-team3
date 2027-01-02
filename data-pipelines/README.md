# 데이터 처리 흐름

기획 요청서에서 정의한 지표가 어디서 만들어지고 어떤 화면이나 후속 작업에 쓰이는지 설명합니다. 작업 시각은 [집계와 탐지 작업](transforms/README.md)에서, 누락된 구간은 [실행 이력과 재처리](workflows/README.md)에서 확인하세요.

## 이벤트에서 지표까지

1. FastAPI는 검색처럼 읽기 과정에서 생긴 행동을 Kafka로 직접 보냅니다. 글·댓글·채팅처럼 DB 상태가 바뀌면 같은 트랜잭션에서 Outbox에 남깁니다. 행 번호와 유형에 따라 [Python 발행기](ingestion/kafka/README.md) 또는 [Debezium](../infra/debezium/README.md)이 전달합니다.
2. 같은 Kafka 이벤트라도 소비 목적이 다릅니다. [MongoDB 컨슈머](ingestion/mongodb/README.md)는 행동 이력과 댓글·채팅 사본을 저장합니다. [Logstash](../infra/logstash/README.md)는 게시물 변경을 검색 색인에 반영합니다. Spark는 소비 대상 토픽을 직접 읽어 집계합니다.
3. [레이크 일 배치](transforms/LAKE_DAILY.md)는 HDFS에 원본(Bronze, `raw`)과 정제 결과(Silver, `clean`)를 저장합니다. DB의 현재 상태가 필요한 작업은 별도 사본을 사용합니다. 분석 표(Gold, `mart`)와 학습용 자료(`ai`)의 단위와 보존 기간은 [데이터 사전](../docs/data/gold-dictionary.md)과 [표 계약](../contracts/lake/tables.json)을 확인하세요.
4. 관리자 API는 작업별로 MariaDB의 `tmi_admin`에 기록한 지표와 실행 이력을 읽습니다. HDFS 저장, 관리자 표 반영, 서비스 공개는 각각 확인해야 합니다. 예를 들어 검색 수요가 높아도 승인 조건을 통과한 주제만 글쓰기 화면에 표시합니다.

## 1. 피드 개인화

[요청서 1](../docs/planning/data-requests/01-feed-personalization.md)은 어떤 노출 뒤에 관심을 보였는지 묻습니다. [글과 관계 사본](transforms/db_daily.py)에는 제목과 본문의 길이를 남깁니다. 폴더 날짜는 마감일이고 `captured_at`은 DB를 실제로 읽은 시각입니다.

[피드 일 배치](transforms/feed_daily.py)는 노출 뒤 30분 안의 반응을 `mart.fact_feed_impression`에 한 노출당 한 행으로 기록하고, 회원별 최근 28일의 관심을 `mart.user_interest_daily`에 집계합니다. 자정 이후의 반응을 반영하려고 어제와 그제를 다시 계산합니다. [지금 관심도](transforms/user_interest_live.py)는 이 값에 오늘의 행동을 더해 `tmi_admin.user_interest_scores`에 저장하고, 추천 피드가 이 표를 읽습니다. [순위 학습 자료](transforms/feed_ranking.py)는 노출 시점까지 알 수 있던 값으로 `/ai/feed_ranking`을 만듭니다. 모델 학습과 서비스 배포는 별도 단계입니다.

## 2. 검색 품질과 콘텐츠 수요

[요청서 2](../docs/planning/data-requests/02-search-content-gap.md)는 검색량, 결과 품질, 공개 글의 공급을 구분합니다. 게시물이 검색되지 않을 때는 먼저 [색인과 조회 경로](../docs/design/search-architecture.md)를 확인하세요. 아래는 검색한 뒤에 남는 기록입니다.

| 확인할 질문 | 계산과 결과 | 확인 위치 |
| --- | --- | --- |
| 몇 번 검색했나요? | `search.completed`를 [이용 집계](transforms/USAGE_HOURLY.md)가 분 단위로 반영하고 다음 날 `usage_daily`가 다시 계산합니다. | `tmi_admin.search_hourly`, [검색 순위](../docs/design/search-ranking.md) |
| 검색 결과를 눌렀나요? | [검색 일 배치](transforms/SEARCH_DAILY.md)가 첫 검색에 조건 변경과 클릭을 연결해 `mart.fact_search` 한 행을 만듭니다. | [시간·검색어별 품질](transforms/SEARCH_QUALITY_HOURLY.md), `tmi_admin.search_quality_hourly` |
| 검색어를 바꿨나요? | [재검색어 배치](transforms/SEARCH_REFORMULATIONS_DAILY.md)가 바꿔 찾은 검색어 쌍을 집계합니다. | [교정 후보와 적용 조건](../docs/design/search-corrections.md) |
| 찾는 글이 부족한가요? | [일별 트렌드](transforms/TREND_DAILY.md)와 검색 결과를 [수요·공급 배치](transforms/keyword_gap_daily.py)가 비교합니다. | `tmi_admin.trend_topics`, [글감 승인과 공개](../docs/design/approved-writing-topics.md) |

예를 들어 첫 페이지를 열고 탭을 두 번 바꾼 뒤 두 글을 눌렀다면 검색 1건, 조건 변경 2건, 클릭 2건입니다. `tmi.activity.recorded.v1`에서 `search.completed`, `search.refined`, `search.result_clicked`를 구분하세요. `search.served`는 서버가 제공한 결과를 기록합니다. 실제 화면 노출과 클릭은 각각의 [이벤트 계약](../docs/design/kafka-event-spec.md)을 따릅니다.

관리자 화면과 내려받은 값이 다르면 [집계 시각과 비교 가능 여부](../docs/design/search-freshness.md), [내보내기 상태](../docs/design/search-export-status.md)를 먼저 대조하세요. 고유 검색자가 적어 가려진 값과 집계가 끝나지 않은 값을 모두 0건으로 처리하면 신규 검색어를 잘못 판정할 수 있습니다.

## 3. 안전 관제

[요청서 3](../docs/planning/data-requests/03-safety-review.md)에서 [반복 활동 탐지](transforms/ABUSE_WATCH.md)는 운영자가 검토할 사건을 찾습니다. 제재 여부는 검토자가 결정합니다. [안전 관제 일 배치](transforms/SAFETY_DAILY.md)는 신고·조치·이의제기를 사건 번호로 연결해 `mart.fact_safety_case`에 사건별로 저장하고 `tmi_admin.incident_summary`에 탐지일·규칙·심각도별로 집계합니다. 정책이 없는 사건은 상세 표에만 남으므로 두 표의 건수가 다를 수 있습니다.

## 4. 광고 성과

[요청서 4](../docs/planning/data-requests/04-ad-performance.md)의 [운영 성과 집계](transforms/ad_performance.py)와 [광고 노출 표](transforms/AD_MART.md)는 가상 회원 처리 방식이 다릅니다. 운영 집계에서는 시뮬레이터의 화면 기록을 제외합니다. [관리자 광고 리포트](../services/admin/backend/tmi_admin/modules/ads/admin/report.py)는 `ad_hourly`, `ad_exposure_daily`, `ad_reach_daily`를 사용합니다. Spark는 노출 한 건에 클릭·거래·전환을 연결하고 가상 회원 여부를 구분한 뒤, [화면이 읽는 숫자](transforms/AD_MART.md#화면이-읽는-숫자)를 `activity_hourly`에 넣습니다. 오늘의 값은 낮에 3시간마다 잠정치로 넣습니다. [클릭 학습 자료](transforms/ad_training.py)는 별도로 만듭니다. 수치를 대조할 때는 대상 회원과 노출 기간부터 맞추세요.

## 5. 회원 유지

[요청서 5](../docs/planning/data-requests/05-member-retention.md)의 [활동 회원과 재방문율](transforms/MEMBERS_DAILY.md)은 활동일과 가입일을 구분합니다. [회원 일 배치](transforms/MEMBER_RETENTION.md)는 회원 사본에 활동과 받은 반응을 연결합니다. 회원 팩트에는 가입한 가상 회원도 포함하고 이탈 학습에서는 제외합니다. [가상 회원 명단](transforms/VIRTUAL_MEMBERS.md)이 없으면 구분값이 `NULL`일 수 있습니다. 이 값을 실제 회원으로 간주하지 마세요.

## 6. 작성자 성장

[요청서 6](../docs/planning/data-requests/06-creator-growth.md)의 [주간 작업](transforms/CREATOR_WEEKLY.md)은 글, 반응, 팔로우, 회원과 제재 사본을 연결합니다. `mart.fact_creator_week`의 한 행은 한 작성자의 월요일부터 일요일까지의 활동입니다. 월요일에는 전전 주를 확정하고 직전 주를 잠정 집계합니다. [관리자 제공 표](../docs/design/creator-growth-admin-serving.md)에 게시한 주와 확정 여부를 확인한 뒤 심사에 사용하세요.
