# 요청서 2. 검색 품질 개선과 콘텐츠 수요 분석

**TMI 검색기획팀 → 데이터팀** · 데이터 협조 요청서 v3.3 · 2026-12-30

> **회원이 자주 찾는 글을 실제로 읽을 수 있게 해 주세요.** 관련 글이 적으면 운영자가 글감을 제안합니다. 글이 충분하면 검색 담당자가 결과에서 빠진 글이 있는지, 순위가 낮아 찾기 어려운지 확인합니다.

**[구현 흐름과 확인 방법](../../../data-pipelines/README.md#2-검색-품질과-콘텐츠-수요)**

**구성도:** [데이터 흐름](../../design/diagrams/data-flow.png) · [서비스 흐름](../../design/diagrams/service-flow.png) · [통합 파이프라인](../../design/diagrams/pipeline.png) (이 요청서는 2번)

[검색 이벤트](../../design/behavior-events.md)에서 시작해 [정제와 품질 검사](../../../data-pipelines/transforms/LAKE_DAILY.md), [검색별 `mart.fact_search`](../../../data-pipelines/transforms/SEARCH_DAILY.md), [시간·검색어별 품질](../../../data-pipelines/transforms/SEARCH_QUALITY_HOURLY.md) 순서로 확인하세요.

- **관리자 화면**에서 [순위](../../design/search-ranking.md)를 해석할 때는 [소수 보호](../../design/search-comparison-privacy.md), [집계 시각](../../design/search-freshness.md), [내보내기 상태](../../design/search-export-status.md)를 함께 확인하세요.
- **서비스 노출**은 [재검색어 후보](../../../data-pipelines/transforms/SEARCH_REFORMULATIONS_DAILY.md)와 [수요·공급 집계](../../../data-pipelines/transforms/keyword_gap_daily.py)를 거쳐 각각 [검색어 교정](../../design/search-corrections.md)과 [승인된 글감](../../design/approved-writing-topics.md)에 정한 조건을 따릅니다.
- **인수 기준**은 아래 v3.3 요청 범위를 따릅니다. [예약과 재처리](../../../data-pipelines/transforms/README.md#검색-배치-예약)는 코드의 실행 조건을 설명합니다. [4차 ML 평가와 운영](#9-4차-ml에서-비교할-검색-방식과-평가-기준)은 후속 계획입니다.

## 데이터가 서비스에 반영되는 과정

같은 검색 기록을 두 가지 속도로 처리합니다. Spark 스트리밍은 지금 검색이 얼마나 들어오는지 보여 줍니다. 일 배치는 늦게 들어온 클릭과 반응을 모아 검색 품질을 평가합니다. 아래는 3차에서 완성할 흐름입니다.

```mermaid
flowchart TD
    IN["SNS → Kafka · 검색 완료·목록·클릭·열람·반응"] --> ST["Spark 스트리밍 · 1분마다 검색량 집계"]
    IN --> DA["Spark 일 배치 · 검색량 확정·트렌드 집계"]
    IN --> LA["Spark 일 배치 · HDFS 원본 저장·정제"]
    ST --> VO["MariaDB · 시간대별 검색량"]
    DA --> VO
    DA --> GO["HDFS Gold · 검색별 행동·주제·재검색 통계"]
    LA --> GO
    VO --> CA["관리자 · 현재 시간 검색 현황"]
    GO --> DB["MariaDB · 품질·주제·추천어"]
    GO --> ML["AI-ready · 4차 학습·평가용 자료"]
    DB --> AD["관리자 · 검색 품질 확인·주제 심사"]
    DB --> RQ["회원 · 무결과 화면에서 재검색"]
    AD --> WR["회원 · 승인된 주제로 글쓰기"]
```

**추천 효과 확인**　운영자가 주제 승인 → 회원이 추천을 선택해 글 게시 → 검색 색인에 등록 → 다른 회원이 검색 결과에서 클릭 → 관리자 화면에서 유입 확인

### 이번에 보강하는 세 가지 기능

| 우선순위와 담당 | 기능 | 완료를 판단할 증거 |
| --- | --- | --- |
| P0 · 데이터·인프라 | SRC-D15 검색 배치 자동 실행 | 선행 작업이 끝나면 검색 통계 자동 갱신. 실패한 날짜만 다시 처리해도 중복 0건 |
| P0 · 콘텐츠·탐색·데이터 | SRC-F6 추천 글의 검색 유입 추적 | 추천 주제로 작성한 글이 색인에 등록되고, 다른 회원이 검색해서 누른 사실을 글 번호로 확인 |
| P1 · 관리자·데이터 | SRC-F7 실시간 검색 현황 카드 | 이번 시간의 검색 수·무결과율·갱신 시각을 한 화면에 표시하고 지연이나 미집계를 구분 |

**3차 범위**　데이터 요구사항 15개, 서비스 기능 7개, 4차 ML에 넘길 자료 5종입니다. 표의 세 기능도 이 수에 포함합니다. 모델 학습·배포·운영은 4차에 진행합니다.

## 1. 요청 범위와 담당

한 번 검색해서 글 20개를 받아도 검색 횟수는 1회입니다. 검색 횟수와 결과로 받은 글 수를 따로 기록해 주세요. 글마다 실제로 화면에 보였는지, 회원이 눌러서 얼마나 읽었는지, 어떤 반응을 남겼는지 확인할 수 있어야 합니다. 검색어를 바꾼 뒤 글을 찾았는지도 확인합니다.

| 담당 | 요청 산출물 | 검수 기준 |
| --- | --- | --- |
| 데이터·인프라팀 | 여러 팀이 함께 쓰는 정제 데이터(Silver), 검색 통계와 상세 기록(Gold) 4종, 머신러닝(ML)용 자료 5종과 설명 파일 | 자동 실행과 복구, 원본과 집계 수치 일치, 같은 입력으로 재실행한 결과 일치, 학습·평가 자료 분리 |
| 서비스팀 | 검색 행동 수집, 실시간 검색 현황, 관리자 심사, 글쓰기 주제와 대체 검색어 추천 | 집계와 화면의 수치 일치, 권한별 노출, 추천 출처와 다른 회원의 클릭 연결 |
| 검색기획·운영팀 | 주제 선정 근거, 지표 검수 결과, 검색 품질을 평가할 검색어와 글별 관련도 판정 | 글이 부족한 경우, 검색에서 빠진 경우, 순위가 낮은 경우를 구분하고 판단을 보류한 사유 명시 |

**3차에서 완료할 범위**는 데이터 요구사항 15개와 서비스 기능 7개입니다. 향후 개선 효과를 비교할 수 있도록 현재 검색 성능을 측정하고 학습·평가 자료와 함께 인계합니다. 글의 의미를 숫자로 표현하는 임베딩 계산과 모델 학습·비교, 배포, 운영은 **4차 ML**에서 진행합니다.

## 2. 업무 활용 사례

‘**방한 텐트**’를 찾는 회원이 늘었다고 가정합니다. 검색 결과와 회원의 행동에 따라 담당자가 확인할 사항이 달라집니다.

| 관찰한 상황 | 확인할 내용 | 조치 |
| --- | --- | --- |
| 검색 결과에 글이 2건만 나오고 클릭도 드묾 | 관련 공개 글 수와 작성자 수, 검색 색인에 등록됐는지 여부 | 실제 글이 부족한지 심사하고, 작성자가 적으면 5.1절에 따라 수치를 숨김 |
| 검색 결과가 없어 ‘겨울 캠핑’으로 바꿔 검색한 뒤 글을 클릭 | 다른 회원도 추천을 거치지 않고 같은 말로 바꿔 검색했는지 | 기준을 충족하면 결과가 없는 화면에 승인된 대체 검색어를 제안 |
| 기존 공개 글 20건, 새 글 0건 | 기존 글이 검색 결과에 나오는지 | 공개 글 20건을 모두 집계하고 검색 결과에서 빠진 원인을 점검 |
| 회원이 상위 글을 자주 건너뜀 | 실제 화면에 보인 글의 순위와 클릭한 글의 열람 시간 | 검색 순위를 평가할 사례로 선정 |

승인한 주제로 회원이 글을 쓰면 그 글이 검색 색인에 등록됐는지, 다른 회원이 검색 결과에서 눌렀는지 추적합니다. 클릭이 없어도 검색에 실패했다고 단정하지 않습니다. 문서의 사례 수치는 검수용 예시입니다.

> **어디서 확인하나요?**　관리자 첫 화면은 지금 몇 번 검색했는지, 검색 품질 화면은 얼마나 많은 검색이 클릭과 반응으로 이어졌는지 보여 줍니다. 운영자가 심사한 주제는 공개 조건을 충족하면 글쓰기 화면에 뜹니다. 8.6절에서 두 사례를 따라 검증합니다.

## 3. 현재 구현과 운영 환경에서 확인할 사항

[develop ea889854](https://github.com/encore-ai-campus/mlo-03-p3-team3/tree/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb) 기준입니다. **구현 완료**는 해당 코드가 저장소에 반영됐다는 뜻입니다. **운영 검증 필요**는 배포된 버전과 실제 처리 결과를 확인할 항목입니다. **추가 개발 필요**는 현재 코드로 충족하지 못하는 요구입니다.

| 확인 대상 | 구현 완료 · 코드 기준 | 운영 검증 필요 | 추가 개발 필요 |
| --- | --- | --- | --- |
| 검색 행동 수집 | [#408](https://github.com/encore-ai-campus/mlo-03-p3-team3/issues/408)과 [PR #422](https://github.com/encore-ai-campus/mlo-03-p3-team3/pull/422)의 완료·조건 변경·클릭 기록에 [결과 목록](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/data-pipelines/transforms/LAKE_DAILY.md#L15-L22) 기록이 추가됨 | 검색 1회·조건 변경 2회·클릭 1회가 정제 자료에 같은 검색 번호로 남는지 확인 | 응답별 목록 번호로 실제 화면 노출과 클릭을 연결 |
| 결과 수 | [통합 검색](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/services/sns/backend/tmi_sns/modules/search/service.py#L355-L399)은 글·회원·태그별 최대 100건을 합산해 이벤트에 기록 | 글 0건·회원 3건·태그 2건이면 전체 결과가 5건인지 확인 | 유형별 건수와 상한 도달 여부를 저장해 글만 0건인 검색을 구분 |
| 1분 집계 | [usage_hourly](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/data-pipelines/transforms/usage_hourly.py#L238-L244)가 Kafka를 읽음. [첫 화면](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/services/admin/frontend/src/views/admin/pages/overview.vue#L17-L23)은 조회 기간의 ‘유효 검색’을 표시 | 같은 시간대에 Kafka에서 받은 `search.completed` 중 중복과 제외 대상을 뺀 건수를 DB·API의 검색 수와 대조 | 이번 시간의 검색 수·무결과율·갱신 시각과 지연 상태 표시(F7) |
| 클릭과 반응 | [검색별 Gold](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/data-pipelines/transforms/SEARCH_DAILY.md#L9-L24)와 [시간별 품질 표](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/data-pipelines/transforms/SEARCH_QUALITY_HOURLY.md#L3-L15)를 [검색 통계 화면](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/services/admin/frontend/src/views/admin/pages/search.vue#L81-L102)에 연결 | 운영 DB의 [품질 표](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/database/migrations/027_add_search_quality_hourly.sql#L5-L20)와 API·화면 대조. 검색량 표의 `clicks`는 0으로 고정되므로 품질 표의 클릭 수 사용 | 첫 클릭 글의 열람 시간과 관찰 종료 때 남은 반응을 구분 |
| 자동 실행 | [설치 스크립트](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/infra/jenkins/install_spark.sh#L15-L21)에 공통 스트리밍과 일 배치가 등록됨 | 설치된 타이머와 실행 이력에서 작업별 성공 날짜 확인 | 검색 배치 5개를 예약하고 실패한 날짜만 재실행(D15) |
| 주제 추천 | [심사 화면](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/services/admin/frontend/src/components/admin/ContentGaps.vue#L21-L85)과 [회원 API](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/services/sns/backend/tmi_sns/modules/search/topics.py#L62-L92), [글쓰기](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/services/sns/frontend/src/views/posts/ComposeView.vue#L104-L123)가 연결됨. 현재 승인·보류를 지원하며 게시 시 선택한 주제를 태그로 전달 | 승인·보류 전후 글쓰기 추천과 기존 글·새 글의 집계 기준 확인 | 전체 공개 글 수 분리, 작성자 기준 적용, 주제 반려와 추천 글 유입 추적(F2·F6) |
| 대체 검색어 | [재검색 제안](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/services/sns/backend/tmi_sns/modules/search/reformulations.py#L24-L57)은 전날 집계한 승인 검색어 쌍을 고유 회원 수 순으로 조회 | 무결과 화면에서 추천을 누르면 새 검색이 1건만 생기는지 확인 | 직접 바꾼 검색과 제안을 누른 검색을 구분하고 성공률을 순위에 반영 |
| 글 변경과 본문 | [게시글 변경의 Kafka 발행 기록](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/docs/handoff/debezium-outbox-cutover.md#L398-L418)이 있음. [DB 사본](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/data-pipelines/transforms/db_daily.py#L23-L34)은 글자 수만 저장 | 수정·숨김·복원·삭제 후 Elasticsearch(ES)와 HDFS를 대조 | [개인정보를 가린 본문](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/contracts/lake/tables.json#L52-L54)을 별도 관리하고 최신 공개 글만 문서로 제공 |

**수집 경로**　SNS가 [Kafka 행동 토픽](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/services/sns/backend/tmi_sns/common/event_log.py#L19-L23) `tmi.activity.recorded.v1`에 기록을 보냅니다. Spark는 [검색 완료·조건 변경·결과 클릭](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/data-pipelines/transforms/lake.py#L162-L192) 이벤트(`search.completed`, `search.refined`, `search.result_clicked`)를 각각 `searches`, `search_refinements`, `search_clicks`로 정리합니다.

**집계와 화면 반영**　1분은 스트리밍 실행 주기입니다. 실제 화면 갱신까지 걸린 시간은 수신·저장·조회 시각으로 확인합니다. `search_quality_hourly`는 일 배치 결과를 검색이 시작된 시간별로 나눠 저장합니다.

### 운영 환경 확인 절차

1. [행동 이벤트 명세](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/docs/design/behavior-events.md#L109-L123)와 수집기·Spark 버전을 대조하고 SNS 서버의 서명 설정을 확인합니다.
2. 격리된 환경에서 통합 검색 → 게시글 탭 → 인기순 → 다음 페이지 → 글 클릭을 실행합니다. Kafka와 정제 데이터에서 검색 완료 1건, 조건 변경 2건, 클릭 1건을 확인합니다.
3. 글 한 건을 작성하고 수정·숨김·복원·삭제합니다. 단계마다 실제 검색 결과와 저장 상태를 대조합니다.

> **증거**　단계별 배포 버전, 최초 정상 처리 시각과 건수를 기록합니다. 수집을 시작하기 전이거나 수집이 실패했다면 미측정입니다. 통계 화면에는 개인별 검색 경로와 검색어 원문을 표시하지 않습니다.

### 3.1 다른 팀과 함께 처리하는 데이터

데이터팀이 원본 기록을 정리하고 중복을 제거해 공통 Silver에 저장합니다. 각 팀은 같은 날짜와 버전의 자료를 쓰고, 지표마다 집계 대상과 관찰 시간을 확인합니다. 기록이 늦게 도착하면 공통 자료를 먼저 수정하고 영향을 받은 통계만 다시 계산합니다.

| 협업 대상 | 함께 쓰는 데이터와 처리 방법 | 팀별로 다르게 적용할 기준 |
| --- | --- | --- |
| [1 추천 피드](01-feed-personalization.md) · REC-D1~2 | 글 노출(`post.exposed`)에 검색 화면을 뜻하는 `surface=search`와 결과 목록 번호를 남깁니다. 상세 열람(`post.viewed`)·반응·댓글도 함께 정제합니다. | 피드는 노출 후 30분 내 반응과 5초 관심 기준을 씁니다. 검색은 클릭 후 30분 미만의 반응과 글별 상세 열람 15초를 기준으로 삼습니다. |
| [3 안전 관제](03-safety-review.md) · SAF-D2~3 | 검색 데이터 담당자는 제목과 본문에서 전화번호·이메일·주소·멘션을 가립니다. 글이 바뀌었는지 확인하기 위해 원문에서 비교용 값(해시)을 계산합니다. 검색팀과 안전팀이 같은 작업을 반복하지 않도록 처리한 본문과 해시를 `clean.post_bodies`에 저장해 함께 씁니다. | 검색팀은 현재 공개된 글의 최신 버전만 씁니다. 안전팀은 심사 당시의 글 중 보관이 허용된 버전만 조회합니다. 댓글에 포함된 개인정보는 안전팀이 가립니다. |
| [4 광고](04-ad-performance.md) · ADS-D1~5 | [날짜 분할·품질 검사](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/data-pipelines/transforms/feed_ranking.py#L15-L46) 함수와 자료 설명 파일(`_card.json`) 형식을 공유합니다. 검사할 날짜와 조건은 각 팀이 정합니다. | 광고팀은 마지막 유효 클릭을 기준으로 전환과 과금을 판단합니다. 검색팀은 광고를 일반 글의 순위와 학습 점수에서 제외합니다. |
| [5 회원 유지](05-member-retention.md) · GRW-F4 | `clean.searches`와 [가상 회원 명단](https://github.com/encore-ai-campus/mlo-03-p3-team3/issues/436) `clean.virtual_members`를 함께 씁니다. 명단이 없거나 오래돼 확인할 수 없는 회원은 ‘판별 불가’로 둡니다. | 회원 유지팀은 한 회원의 하루 활동을 한 행에 담고, 검색팀은 검색할 때마다 한 행을 만듭니다. `fact_member_day`와 비교할 때는 로그인 회원의 정상 검색만 셉니다. 실험군 배정은 4차에 연결합니다. |
| [6 작성자 성장](06-creator-growth.md) · CRG-D2 | 같은 [글 사본](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/data-pipelines/transforms/db_daily.py#L23-L34)에서 작성자·공개 상태·태그를 확인합니다. 회원 유지팀과 작성자 성장팀은 작성자가 받은 반응을 공동 집계해 나눠 씁니다. | 작성자 성장팀은 홈 화면 세 곳에서 다른 회원에게 글이 보인 횟수를 셉니다. 추천 주제로 쓴 글을 검색 결과에서 클릭한 횟수는 따로 셉니다. |

### 3.2 검색 기록을 추가한 뒤 기존 통계 확인하기

1. [상세 열람 시간](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/data-pipelines/transforms/post_dwell.py#L89-L109)은 상세 화면(`post_detail`)에서만 잽니다. 목록을 3초, 글을 12초 봤다면 12초입니다. [중앙값](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/data-pipelines/transforms/post_dwell.py#L130-L150)은 상세 열람이 50건 이상일 때만 계산합니다. 상세 49건에 목록 1건을 더해도 값은 비워 둡니다(NULL). 상세 50건이 모두 12초라면 중앙값은 12초입니다.
2. [서버가 보낸 결과 목록](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/data-pipelines/transforms/daily.py#L18)에 포함된 `search.served`의 분류를 유지합니다. 같은 목록을 다시 전송해도 검색 수·[세션](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/data-pipelines/transforms/usage_hourly.py#L139-L162) 수·일간 [활동 회원](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/data-pipelines/transforms/members_daily.py#L86-L99) 수는 늘지 않아야 합니다.
3. [공통 활동 집계](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/data-pipelines/transforms/mart.py#L14-L63)에서 홈과 검색 화면을 구분합니다. 검색 노출이 늘어도 홈 피드 노출과 [홈 기준 급증 건수](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/data-pipelines/transforms/post_surge.py#L145-L165)는 그대로여야 합니다. 안전팀이 검색 화면까지 분석하면 화면별로 따로 검증합니다.

> **공동 검수 예시**　한 번 검색해서 글 20개를 받았고 그중 3개만 한 번씩 보였다면 검색 1행, 결과 20행, 노출 3행입니다. 검색 횟수는 검색 기록에서만 셉니다. 검색 노출이 추가돼도 광고 과금액과 홈 노출 수는 그대로여야 합니다.

## 4. 데이터 요구사항

**P0와 P1 모두 3차에서 완료합니다.** P0는 기본 수집과 통계, 배치 자동 실행, 추천 글의 출처 기록과 ML 자료 준비를 우선합니다. 검색 후 반응률(S11), 주제 분석 화면(TR04), 추천 전후 효과 분석과 현황 카드는 P1입니다.

| 번호 | 데이터팀 요청 | 완료 기준 | 우선순위 |
| --- | --- | --- | --- |
| SRC-D1 | 검색 한 번을 한 행에 기록 | 정상적으로 첫 결과를 받은 검색 수와 행 수가 일치하고 `search_id` 중복은 0건 | P0 |
| SRC-D2 | 검색 품질 집계 | 무결과율·클릭률·검색 후 반응률의 분자와 분모를 각각 저장. 클릭 횟수와 클릭이 발생한 검색 수를 구분 | P0·P1 |
| SRC-D3 | 검색에 비해 글이 적은 주제 찾기 | 실제 검색자가 5명 이상인 주제만 선정. 전체 공개 글과 새 글을 나누고 검색어 제외, 소수 작성자 보호, 자료 누락 사유를 구분 | P0 |
| SRC-D4 | 5분이 되기 전에 바꿔 검색한 말 집계 | 최초 검색일에 실제 회원 5명 이상이 직접 A에서 B로 바꾼 쌍만 저장. 추천을 눌러 검색한 경우는 따로 집계 | P1 |
| SRC-D5 | 검색어와 글의 관련도 산정 및 문서 생성 | 개인정보를 가린 공개 글, 검색 당시 글 버전, 행동으로 추정한 관련도 점수(라벨) 0~2점과 자료 설명 파일을 함께 검증 | P0 |
| SRC-D6 | 검색 결과를 글별로 기록 | 서버가 보낸 목록의 일반 글 한 건당 한 행을 저장. 목록 번호와 순위로 노출·클릭·상세 열람·반응을 연결 | P0 |
| SRC-D7 | 모델 입력을 검색 당시 정보로 제한 | 모델에 제공할 값(입력 특징)에 검색 결과를 보낸 뒤 발생한 정보가 포함된 사례 0건 | P0 |
| SRC-D8 | 검색이 어려웠던 원인 구분 | 글 부족, 검색 누락, 순위 점검, 판단 보류로 분류하고 근거를 표시. 다시 검색한 뒤 글을 클릭했는지도 기록 | P0 |
| SRC-D9 | 입력 특징과 라벨의 계산 규칙 관리 | 적용한 규칙의 버전을 기록하고 같은 자료와 규칙으로 다시 계산했을 때 행 식별자·행 수·점수가 일치 | P0 |
| SRC-D10 | 시간순으로 학습·검증·평가 자료 분리 | 한 검색이 둘 이상의 자료에 포함된 사례 0건. 관찰 시간이 두 구간에 걸치는 검색은 제외 | P0 |
| SRC-D11 | 현재 검색 성능 측정 | 다른 담당자가 같은 결과를 재현할 수 있도록 평가 검색어·문서·사람의 판정·검색 설정·측정값을 저장 | P0 |
| SRC-D12 | 회원 유형 구분 | 시험 기록 제외. 로그인 여부와 `is_virtual` 값에 따라 실제 회원·가상 회원·판별 불가·비회원으로 구분 | P0 |
| SRC-D13 | 주제 추천 효과 분석 | F6에서 기록한 주제 선택·작성·색인·검색 클릭을 집계. 주제 승인 전후의 분자와 분모를 함께 제공 | P1 |
| SRC-D14 | 데이터 분포 변화 점검 | 기록끼리 연결되지 않은 비율, 값이 빠진 비율, 점수별 비율, 가상 회원 비중을 날짜별로 비교 | P1 |
| SRC-D15 | 검색 배치 자동 실행과 복구 | 선행 작업 성공 후 날짜별로 자동 처리. 실패한 날짜를 재실행해도 중복 0건, 확정값과 심사 이력 유지 | P0 |

**검수 담당**　데이터팀은 입력 버전·실행 이력·재처리 결과를, 서비스팀은 API와 화면 대조표를 제출합니다. 검색기획팀은 지표 계산과 추천 순위를 검수합니다. 제외한 표본 수와 이유도 남깁니다.

### 4.1 SRC-D15 · 검색 배치 자동 실행

**데이터팀과 인프라팀이 함께 맡습니다(P0).** 데이터팀은 작업별 입력과 출력이 맞는지 검사합니다. 인프라팀은 기존 systemd 타이머와 [Spark 실행 절차](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/infra/spark/README.md#L109-L128)를 활용해 작업을 예약합니다. 검색 전용 작업은 신규 예약 대상입니다. 일 배치는 매일 전날 자료를 대상으로 예약하고 해당 날짜의 입력이 준비됐을 때 시작합니다.

#### 어떤 작업이 끝나야 다음 작업을 실행하나요?

| 실행할 작업 | 먼저 확인할 내용 | 처리 결과와 사용처 |
| --- | --- | --- |
| 공통 자료 준비 | Kafka 수신 기록과 DB 사본의 기준일 확인. [기존 예약 작업](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/infra/jenkins/install_spark.sh#L15-L21)을 재사용 | `lake_daily`는 원본과 정제 자료, `usage_daily`는 전날 검색량, `trend_daily`는 확정 트렌드, `db_daily`는 글·태그 사본을 준비 |
| 검색별 기록 `search_daily` | 같은 검색일의 `lake_daily`와 `usage_daily`가 성공하고 정제 자료를 읽을 수 있음 | 검색 한 번당 한 행으로 `mart.fact_search` 작성. 완료 표지와 실행 이력의 행 수 대조 |
| 검색 품질 `search_quality_hourly` | 해당일 검색별 기록의 최신 실행이 성공하고 중복·누락 검사를 통과 | 클릭·반응을 검색 시작 시간별로 집계해 관리자 검색 품질 화면에 반영 |
| 순위 확정 `search_rank_hourly` | 같은 날짜의 검색별 기록과 실행 번호 확인 | 반복 검색을 분당 한 건으로 제한한 [검색어 순위](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/data-pipelines/transforms/search_rank_hourly.py#L266-L290)를 확정. 이후 잠정값으로 덮어쓰지 않음 |
| 재검색 제안 `search_reformulations_daily` | 검색별 기록을 검증하고 이동 방향별 회원 수와 양쪽 검색어 승인 상태 확인 | 조건을 통과한 쌍을 저장해 무결과 화면에 제안. 7.4절의 성공 기준 적용 |
| 주제 후보 `keyword_gap_daily` | [검색별 기록과 트렌드](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/data-pipelines/transforms/keyword_gap_daily.py#L45-L69)의 최신 성공 및 산출물, 글·태그 사본의 상태 확인 | HDFS와 `trend_topics`에 반영. 사본이 없으면 ‘미집계’로 표시하고 추천을 보류. 기존 심사 이력은 유지 |

**실행 순서**　현재 [검색별 집계](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/data-pipelines/transforms/search_daily.py#L126-L155)는 정제 작업의 성공 여부를 확인하고 검색량을 대조합니다. 예약할 때는 같은 날짜의 이용 통계 확정까지 확인합니다. 검색별 기록이 완성되면 품질·순위·재검색은 각각 그 기록을 읽습니다. 주제 후보는 트렌드도 필요합니다. 동일한 입력을 쓰는 작업은 차례로 실행하되 트렌드에 문제가 생겨도 검색 품질처럼 영향이 없는 작업은 계속합니다.

**시간별 잠정 순위**　매시 정각이 지나면 [최근에 끝난 두 시간](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/docs/design/search-keyword-trends.md#L16-L21)은 `search_rank_hourly --recent 2`로 처리하고 태그는 `hourly_tags`의 기존 작업을 공동으로 예약합니다. 현재 시간의 1분 집계와 구분합니다. [실행 스크립트](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/data-pipelines/transforms/run_batch.sh#L14-L23)가 인자 유무로 재처리를 판단하므로 정기 실행과 수동 복구를 구분해 이력에 남깁니다.

#### 장애가 나면 어디서부터 다시 시작하나요?

- [공통 잠금](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/data-pipelines/transforms/run_batch.sh#L16-L22)으로 동시 실행을 한 개로 제한합니다. [기존 재시도 설정](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/infra/systemd/tmi-spark-batch@.service#L9-L25)을 적용하고 한도를 넘기면 담당자가 실패한 작업과 날짜를 확인할 수 있게 합니다.
- `pipeline_runs`에 기준일·작업·실행 결과·행 수를 남기고 `dq_check_runs`에 오류를 기록합니다. 선행 자료가 빠지면 직전 정상 결과와 지연 상태를 표시합니다. 정상적으로 조회한 결과가 0건이면 0건으로 갱신합니다.
- 자정을 넘긴 클릭이나 지연 기록으로 [검색별 집계가 바뀐 날짜](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/data-pipelines/transforms/search_daily.py#L200-L221)를 찾아 해당 날짜의 후속 작업을 다시 실행합니다. 같은 입력으로 두 번 실행해도 키·행 수·지표와 승인 상태가 같아야 합니다.

## 5. 서비스 연동 요청 사항

| 번호 | 기능과 동작 | 담당 영역 | 관련 항목 |
| --- | --- | --- | --- |
| SRC-F1 | 결과를 클릭하면 검색 번호, 목록 번호, 클릭한 대상의 종류·번호·순위를 기록하고 수집기에 도착했는지 확인 | 탐색·소통 | [#408](https://github.com/encore-ai-campus/mlo-03-p3-team3/issues/408) [#449](https://github.com/encore-ai-campus/mlo-03-p3-team3/issues/449) |
| SRC-F2 | 검색 수, 검색한 회원 수, 현재 공개 글 수, 새 글 수, 검색 증가율, 게시글 무결과율을 표시하고 승인·보류·반려 지원 | 안전·운영 | [#452](https://github.com/encore-ai-campus/mlo-03-p3-team3/issues/452) [#453](https://github.com/encore-ai-campus/mlo-03-p3-team3/issues/453) |
| SRC-F3 | 글쓰기 화면에 승인된 주제를 최대 5개 제안. 주제 선택을 취소해도 작성 중인 글과 첨부 파일을 유지 | 콘텐츠 | [#454](https://github.com/encore-ai-campus/mlo-03-p3-team3/issues/454) |
| SRC-F4 | 오류 없이 검색을 마쳤고 결과가 0건일 때만 ‘이 말로 찾아보세요’를 표시. 제안을 누르면 새 검색 1회로 기록 | 탐색·소통 | [#458](https://github.com/encore-ai-campus/mlo-03-p3-team3/issues/458) |
| SRC-F5 | 서버가 결과 한 페이지를 보낼 때마다 `search.served`를 기록. 목록 ID·글 버전·순위로 화면에 보인 글과 연결 | 탐색·데이터 | [#459](https://github.com/encore-ai-campus/mlo-03-p3-team3/issues/459) [#255](https://github.com/encore-ai-campus/mlo-03-p3-team3/issues/255) |
| SRC-F6 | 추천 주제로 게시한 글의 `topic_id`와 `post_id`를 연결하고 색인 등록·다른 회원의 검색 클릭을 추적 | 콘텐츠·탐색·데이터 | P0 · SRC-D13 |
| SRC-F7 | 관리자 첫 화면에 이번 시간의 검색 수·무결과율·갱신 시각과 지연 상태를 표시 | 관리자·데이터 | P1 · SRC-D2 |

### 5.1 검색에 비해 글이 적은 주제를 고르는 방법

**검색 수**　실제 회원이 로그인해 승인된 검색어로 실행한 통합·게시글 검색을 한국 시간 기준으로 셉니다. 하루에 서로 다른 회원 5명 이상이 검색한 말만 후보로 삼습니다. 가상·판별 불가 회원은 제외합니다. 순위에는 회원별로 같은 검색어를 분당 최대 1회만 반영합니다.

**공개 글 수**　운영자가 승인한 검색어·태그 연결을 기준으로 `clean.posts`와 `clean.post_hashtags`에서 공개 글을 찾습니다. 같은 글은 한 번만 세며 현재 공개 글 수(`available_post_count`)와 그중 기준일에 쓴 새 글 수(`new_post_count`)를 구분합니다.

- **글 한 건당 검색 횟수**(`search_to_post_ratio`)는 순위용 검색 수를 현재 공개 글 수로 나눈 값입니다. 검색 100회, 공개 글 20건이면 새 글이 없어도 5회입니다. 공개 글이 없으면 나눌 수 없으므로 값을 비워 둡니다(NULL).
- 공개 글이 없는 주제는 검색이 많은 순으로, 글이 있고 공개 기준을 충족한 주제는 글 한 건당 검색이 많은 순으로 정렬합니다. 동점이면 검색한 회원이 많은 주제, 검색어 번호가 작은 주제 순입니다.
- 태그 연결이 불분명하거나 글 사본이 누락됐거나 색인에 문제가 있으면 판단을 보류합니다. 작성자가 1~4명인 주제는 순위에서 뺍니다. 검색 횟수와 비율로 글 수를 알아낼 수 있어 글 수와 비율을 모두 숨깁니다.
- 전날 검색이 10건 이상이고 검색자가 5명 이상이면 증가율은 (기준일 검색 수 − 전날 검색 수) ÷ 전날 검색 수 × 100입니다. 그 밖에는 신규, 표본 부족, 누락을 구분합니다.
- **주제별 게시글 무결과율**은 실제 회원의 통합·게시글 검색 중 첫 응답에 글이 한 건도 없었던 비율입니다. 분당 제한은 적용하지 않습니다. 글 수를 확인하지 못한 검색은 분자와 분모에서 모두 뺍니다.

### 5.2 운영자 심사와 회원에게 보여 줄 주제

`trend_topics`는 집계 단위·기준일·검색어 번호별로 한 행을 유지합니다. 재집계할 때 `topic_id`와 심사 이력을 보존합니다. [관리자 API](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/docs/design/api-spec-admin.md#L296-L320)에서 분석가·관리자는 집계값을 보고, 운영자·관리자는 심사합니다. 현재 주제 심사는 승인과 보류를 지원합니다. 주제 반려는 이번 추가 개발 범위입니다. 검색어 사전의 반려·제외 이력과 구분해 저장합니다.

검색어와 주제가 모두 승인되고 [TR06](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/docs/planning/tmi-service-spec.md#L355-L361)에 따라 작성자가 5명 이상일 때만 회원에게 글감을 제안합니다. 글이 없는 주제는 별도 공개 정책이 승인될 때까지 관리자만 검토합니다. 보류·반려·승인 철회 시 추천에서 즉시 뺍니다.

### 5.3 SRC-F6 · 추천한 주제가 실제 검색 유입으로 이어졌는지 확인

**콘텐츠·탐색·데이터팀이 함께 맡습니다(P0).** 같은 태그가 붙은 글도 회원이 직접 입력했을 수 있습니다. 추천 목록에서 주제를 선택하고 게시까지 마친 경우만 추천 성과로 셉니다.

| 단계와 담당 | 남길 근거 | 성공으로 세는 조건 |
| --- | --- | --- |
| 선택·게시 · 콘텐츠 | [글쓰기 화면](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/services/sns/frontend/src/views/posts/ComposeView.vue#L104-L123)에서 선택한 `topic_id`를 게시 요청에 전달 | 서버가 주제와 검색어의 최신 승인을 확인하고 게시에 성공하면 `topic_id`와 `post_id`를 연결. 같은 게시 요청의 재시도는 한 건 |
| 색인 · 탐색 | 작성된 글 번호와 버전, ES 반영 결과 | 같은 버전의 공개 글이 색인에 반영됐음을 확인. Kafka 전송 여부와 구분 |
| 검색·클릭 · 탐색 | 검색 번호, 목록 번호, 글 번호, 순위, 실제 노출과 클릭 | 작성자 외 회원이 해당 글을 검색 결과에서 보고 10분이 되기 전에 누른 기록을 연결. 첫 클릭 이외의 클릭도 확인 |
| 집계 · 데이터 | 주제별 작성 글 수, 색인된 글 수, 검색 유입이 있는 글 수와 검색 수 | 같은 기간에 같은 글을 여러 번 클릭해도 유입 글 수는 한 건. 같은 검색에서 여러 번 클릭해도 해당 주제의 유입 검색 수는 한 건 |

**저장 방법**　게시가 성공하면 서버가 글 번호와 주제 번호를 함께 기록합니다. 기존 글 이벤트에 이 값을 담아 정제한 뒤, 검색 배치가 글 번호로 클릭 기록을 찾습니다.

**제외할 경우**　직접 입력한 태그, 선택 취소, 게시 실패는 추천 성과에서 뺍니다. 승인을 확인할 수 없으면 추천 연결만 생략하고 회원이 직접 작성한 본문과 첨부는 유지합니다. 게시 후 승인이 철회되면 새 추천을 중단합니다. 글을 숨기거나 삭제하면 6.1절의 사용 제한을 적용합니다.

**효과 확인**　관리자 주제 상세에 위 건수와 함께 ‘검색 유입이 있는 글 수 ÷ 추천으로 작성한 공개 글 수’를 표시합니다. 같은 기준일과 관찰 범위를 적용하고 분모가 없으면 비율은 비웁니다. SRC-D13에서 주제 승인 전후의 검색 수와 게시글 무결과율도 비교합니다. 개인별 경로는 제공하지 않습니다.

### 5.4 SRC-F7 · 현재 시간의 검색 현황 카드

**관리자 서비스팀과 데이터팀이 함께 맡습니다(P1).** [기존 대시보드](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/services/admin/backend/tmi_admin/modules/analytics/dashboard.py#L11-L31)의 기간 합계 옆에 ‘이번 시간 검색’을 표시합니다. 분석 권한이 있는 사용자가 볼 수 있도록 `GET /api/admin/dashboard` 응답을 확장합니다.

- **집계 범위**　한국 시간 매시 정각부터 마지막 처리 시점까지의 `search_hourly` 행만 사용합니다. 검색 수는 `searches`의 합계, 전체 무결과율은 `zero_results` 합계 ÷ 검색 수 × 100입니다. 순위용 분당 제한은 적용하지 않습니다.
- **갱신 시각**　[기존 스트리밍](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/data-pipelines/transforms/usage_hourly.py#L238-L259)이 검색량을 성공적으로 저장한 시각을 기록합니다. 화면은 1분마다 조회해 기준 시간대·잠정값·마지막 저장 시각을 표시합니다. 화면을 새로 고친 시각과 구분합니다.
- **지연**　[작업 상태](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/data-pipelines/transforms/usage_hourly.py#L93-L104)(`aggregation_freshness`)와 [지연 기준](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/services/admin/backend/tmi_admin/modules/analytics/search_freshness.py#L69-L88)을 재사용합니다. 상태 보고가 끊기거나 처리가 밀린 시간이 5분 이상이면 마지막 값에 ‘지연’을 표시합니다. 새 검색이 없는 것만으로 지연으로 보지 않습니다.
- **예외**　0건으로 확인된 구간은 검색 수 0, 비율은 ‘—’입니다. 행이 없거나 처리를 확인할 수 없으면 ‘미집계’, 조회에 실패하면 ‘조회 오류’로 표시합니다. 시간이 바뀌면 지난 시간 수치를 새 시간 수치로 표시하지 않습니다.

## 6. 데이터 저장과 ML 담당자에게 전달할 자료

아래는 분석 자료의 저장 경로입니다. 서비스는 MariaDB의 집계와 심사 결과를 읽습니다. 1분 스트리밍은 Kafka에서 MariaDB로 바로 집계합니다. 공통 원본은 기존 보관 정책을 따르며 ML 자료의 접근 권한과 삭제 기준은 별도로 관리합니다.

```mermaid
flowchart TD
    A["Kafka · 검색 행동과 게시글 변경"] --> B["Bronze · HDFS /raw"]
    C["MariaDB · 공개 글 초기 적재와 상태 대조"] --> D["공통 Silver · HDFS /clean"]
    B --> D
    D --> E["검색 Gold · HDFS /mart"]
    D --> F["AI-ready · HDFS /ai"]
    E --> F
    E --> G["MariaDB · 관리자 통계와 승인 주제"]
    F -.-> H["4차 · 모델 학습과 평가"]
```

| 저장 위치 | 저장할 데이터와 용도 | 보관 기준 |
| --- | --- | --- |
| Bronze · `/raw` | 검색과 글 변경 기록, 서버가 보낸 결과 목록을 Kafka에서 받은 날짜별로 저장 | 원본 보관 정책 |
| Silver · `/clean` | 검색·변경·클릭, 반환한 글 목록(`search_results`), 실제 노출·상세 열람·반응을 정리. 개인정보를 가린 본문(`post_bodies`) 추가 | Silver 정책 적용. 본문은 별도 협의 |
| Gold · `/mart` | 검색 한 번, 결과에 포함된 글 한 건을 각각 기록. 주제별·재검색별 통계를 계산해 매일 날짜별 Parquet 파일로 저장 | 자료별로 승인한 기준 |
| AI-ready · `/ai` | 학습·평가 자료와 입력 데이터, 생성 조건을 설명하는 `_card.json`을 버전별로 저장 | 자료별 보관 정책 |
| 서비스 조회용 DB | `search_hourly`, `search_quality_hourly`, `search_rank_hourly`, `trend_keywords_hourly`, `trend_topics`, `search_reformulations_daily` | 기존 DB 정책 |

### 6.1 공개 글을 검색용 문서로 만드는 방법

1. **처음 가져올 때**　별도 권한으로 DB의 공개 글을 읽고 기준 시각과 어디까지의 변경이 반영됐는지 남깁니다. 이후 수정·삭제를 빠뜨리거나 중복 처리하지 않기 위해서입니다. 공용 DB 사본에 원문은 넣지 않습니다.
2. **공개 상태 확인**　[삭제 처리](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/services/sns/backend/tmi_sns/modules/posts/service.py#L312-L335) 때는 본문 버전이 그대로입니다. 삭제한 글을 다시 쓰지 않도록 글 번호별로 변경 순서(`event_seq`)를 확인해 최신 공개 상태를 판단합니다.
3. **개인정보 가리기**　제목과 본문의 전화번호·이메일·주소·멘션을 알아볼 수 없도록 바꿉니다. 예를 들어 ‘문의는 `sample@example.com`’에서 주소를 가리면 ‘문의는 〈이메일〉’이 됩니다.
4. **원문 변경 확인**　개인정보를 가리기 전 원문에서 해시를 계산합니다. 같은 방식으로 계산한 해시가 이전과 다르면 원문이 바뀐 것입니다. 해시는 글 번호·본문 버전·개인정보 처리 규칙 버전과 함께 저장합니다.
5. **결과 재사용**　글 버전과 처리 규칙이 같으면 검색팀과 안전팀 모두 저장된 결과를 씁니다. 글을 수정하면 새 원문으로 해시를 계산하고 개인정보를 다시 가립니다. 규칙만 바뀌면 기존 해시를 쓰고 개인정보만 새 규칙에 맞게 다시 가립니다.
6. **긴 글 나누기**　문서 생성 규칙의 버전별로 조각 길이와 앞뒤 조각에 겹쳐 담을 범위를 정합니다. 원래 순서대로 읽을 수 있도록 조각마다 번호를 붙입니다.
7. **숨김·삭제·복원**　글을 숨기거나 삭제하면 즉시 사용을 막고 다음 실행에서 해당 글의 모든 조각을 검색·ML 자료에서 뺍니다. 복원한 글은 공개 상태와 버전을 다시 확인합니다.

개인정보를 가린 본문은 검색과 [안전 검토](03-safety-review.md) 작업 계정만 읽을 수 있습니다. 검색에는 최신 공개 글만 씁니다. 안전팀은 보관이 허용된 심사 당시 버전만 조회합니다. 사진·영상은 [요청서 1](01-feed-personalization.md)의 `post_media`를 통해 MinIO `tmi-media`에 저장된 위치만 참조합니다.

### 6.2 학습·평가 자료의 구성

[Gold 데이터 사전](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/docs/data/gold-dictionary.md#L319-L342)에 등록된 문서·관련도 2종에 순위·평가·재검색 자료 3종을 추가해 3차에서 총 5종을 전달합니다. 글은 공통 Silver에서, 회원 행동은 검색 Gold에서 가져옵니다. 사람이 관련도를 판정한 자료는 행동 점수와 분리해 관리합니다.

| 자료 | 한 행의 기준과 용도 | 단계 |
| --- | --- | --- |
| `ai.post_documents` | 특정 버전의 공개 글에서 잘라 낸 문서 한 조각. 뜻이 비슷한 글을 찾고 원래 글을 확인하는 데 사용 | 3차 필수 |
| `ai.search_relevance` | 한 번의 검색에서 사용한 검색어와 결과에 포함된 글 한 쌍. 클릭과 열람 시간으로 관련도를 0~2점으로 추정 | 3차 필수 |
| `ai.search_ranking` | 순위를 매길 글 한 건. 목록 번호가 같은 글끼리 묶고 관련도 자료의 입력값과 점수를 재사용 | 3차 필수 |
| `ai.search_evaluation` | 사람이 특정 검색어와 글 버전을 보고 내린 관련도 판정. 관련 글이 없거나 판단이 어려운 검색어도 구분 | 3차 필수 |
| `ai.search_reformulation` | 회원에게 제안할 수 있는 검색어 한 쌍과 변경 후 성공 통계. 대체 검색어의 추천 순위를 실험할 때 사용 | 3차 P1 |
| `ai.search_demand` | 검색어별 검색 수와 공개 글 수의 변화. 앞으로 얼마나 자주 검색할지 예측하는 실험에 사용 | 4차 후보 |

### 6.3 모델에 보여 줄 정보와 행동으로 추정한 관련도

검색 순위를 정할 때 모델이 참고하는 정보를 **입력 특징**, 검색 후 행동을 근거로 매긴 관련도 점수를 **라벨**이라고 합니다. 아래 v1 규칙은 관찰이 끝나고 결과 목록, 글 버전, 행동을 연결할 수 있는 일반 글에 적용합니다.

| 점수 | 글 한 건에 점수를 매기는 기준(v1) |
| --- | --- |
| 2 | 클릭한 글의 상세 화면이 실제로 보인 시간이 15초(15,000ms) 이상 |
| 1 | 클릭한 글의 상세 화면이 보인 시간을 측정했고 15초(15,000ms) 미만 |
| 0 | 같은 목록에서 회원이 클릭한 글보다 앞 순위에 있었고, 클릭 전에 화면에 보였지만 끝까지 누르지 않은 글 |
| 미측정 | 화면에 보이지 않았거나 목록·버전을 알 수 없거나 클릭과 상세 기록을 연결하지 못한 경우. 관찰 중인 경우도 학습에서 제외 |

같은 글을 여러 번 열면 가장 오래 읽은 한 번의 기록을 씁니다. 글 A와 B를 각각 8초씩 읽었다면 두 글 모두 1점입니다. 아무 글도 누르지 않은 목록은 전부 미측정입니다. 순위 학습에는 점수가 서로 다른 글이 2개 이상인 목록만 쓰고 원래 순위를 보존합니다.

- **입력 시점**　결과를 보낸 시각(`as_of_at`)에 알 수 있던 글 버전, 작성 후 경과 시간, 글자 수, 태그 수, 반응 수, 검색 점수만 씁니다. 점수가 없으면 NULL로 둡니다. 당시 버전을 찾지 못해도 최신 본문으로 채우지 않습니다.
- **이후 행동**　클릭·열람·반응은 점수를 정할 때만 씁니다. 검색어는 번호로 연결하고 권한이 있는 담당자만 사전에서 승인된 표현을 읽습니다. 연결이 불확실한 사례는 제외하고 그 비율을 보고합니다.
- **자료 분리**　수집과 관찰이 끝난 검색을 발생 순서대로 학습·검증·평가에 나눕니다. 한 `search_id`는 한 구간에만 둡니다. 관찰이나 재검색이 두 구간에 걸치면 제외합니다. 세 구간으로 나눌 수 없으면 ‘분할 불가’로 기록합니다.

## 7. 팩트 테이블과 집계 기준

### 7.1 Gold 테이블의 한 행은 무엇을 뜻하나요?

검색 횟수는 [기존 팩트 정의](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/docs/data/gold-dictionary.md#L105-L125)대로 셉니다. 한 번의 검색과 그 결과에 포함된 글을 서로 다른 표에 기록합니다. 아래는 개발을 마쳤을 때 갖춰야 할 구조입니다. 새 표와 열은 [표 목록](../../../contracts/lake/tables.json)과 데이터 사전에 등록합니다.

| Gold 테이블 | 한 행의 의미와 식별 기준 | 저장할 내용 |
| --- | --- | --- |
| `mart.fact_search` | 정상적으로 첫 결과를 받은 검색 1회 · `search_id` | 처음 선택한 검색 범위, 유형별 결과 수, 응답 시간, 조건 변경·클릭 횟수, 첫 클릭, 재검색·반응·집계 확정 여부 |
| `mart.fact_search_result` | 서버가 보낸 목록의 일반 글 1건 · `result_set_id + rank` | 검색 번호, 글 번호와 버전, 순위, 검색 점수, 추천 출처(해당 시), 노출·클릭·상세 열람 시간·반응, 검색 당시 입력 특징 |
| `mart.keyword_gap_daily` | 하루 동안의 검색어 한 개 · `dt + keyword_id` | 검색 횟수, 검색한 회원 수, 공개 글 수, 새 글 수, 소수 보호 여부, 검색 증가율, 게시글 무결과율 |
| `mart.search_reformulation_daily` | 최초 검색일과 변경 전·후 검색어 번호의 조합 한 쌍 | 검색어를 바꾼 횟수와 회원 수, 성공 횟수와 성공률을 추천 경유 여부별로 집계 |

**재검색어 저장**　Gold에는 전환 및 성공 통계를 보존하고, 회원 서비스는 공개 조건을 통과한 쌍을 MariaDB의 `search_reformulations_daily`에서 읽습니다. 기존 표의 고유 인원과 함께 순위에 필요한 성공 통계를 반영합니다.

### 7.2 검색부터 클릭과 열람까지 연결하는 방법

1. **첫 응답**　`search.completed`에 검색 번호(`search_id`), 최초 범위, 전체 결과 수(`result_count`), 글·회원·태그별 결과 수(`post_result_count`, `user_result_count`, `tag_result_count`)와 각각의 상한 도달 여부를 남깁니다. 조회하지 않은 유형은 NULL로 둡니다. 새 검색의 유입 경로(`entry_source`)를 기록하고, 추천을 눌렀다면 이전 검색 번호(`origin_search_id`)도 남깁니다.
2. **결과 목록**　탭이나 정렬을 바꾸면 `search.refined`에 기록합니다. 결과 한 페이지를 보낼 때마다 `search.served`에 범위·정렬·순위·응답 시각·글 버전과 검색 방식(`search_backend`)·순위 규칙 버전(`ranking_version`)을 남깁니다. 빈 목록은 글별 행을 만들지 않습니다.
3. **화면과 연결**　새 응답에는 새 목록 번호(`result_set_id`)를 주고 재전송 때는 기존 번호를 씁니다. 검색 화면(`surface=search`)의 노출·클릭에 목록 번호와 대상의 종류·번호·순위를 남깁니다. 통합 검색은 유형별 순위를 쓰고 광고를 뺍니다. 목록의 `impression_id`와 상세 화면의 `from_impression_id`로 두 기록을 연결합니다.
4. **검색별 집계**　`event_id`가 같은 기록은 한 건으로 처리한 뒤 조건 변경·클릭·반응을 셉니다. 첫 클릭의 유형·번호·순위·걸린 시간, 처음 클릭한 글의 열람 시간(`first_post_visible_ms`), 모든 글의 열람 시간 합계(`clicked_visible_ms`)를 구분합니다. 글별 점수는 목록과 순위별로 계산합니다.
5. **추천 출처**　게시 성공 기록에 남긴 주제와 글의 연결 정보를 글 번호로 결합합니다. 두 번째 이후 클릭도 확인하도록 `clean.search_clicks`와 결과별 기록을 사용합니다. 같은 글의 태그만 보고 추천 여부를 추정하지 않습니다.

> **검증 예시**　한 번 검색해 조건을 2번 바꾸고 글 20개를 받았습니다. 3개가 화면에 보였고 2개를 눌렀습니다. 클릭 기록 하나를 다시 전송해도 검색 1행, 조건 변경 2건, 결과 20행, 노출 3건, 클릭 2건입니다. 클릭이 발생한 검색은 1건입니다.

### 7.3 검색 품질 지표

[서비스 기획서 4.5~4.6](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/docs/planning/tmi-service-spec.md#L221-L242)의 S11에 적용할 기준입니다. 한 검색에서 여러 번 눌러도 클릭한 검색 수는 `search_id`별 1건입니다. 기간별 비율은 분자 합계 ÷ 분모 합계 × 100으로 구합니다. 시간은 시작 시각을 포함하고 끝 시각은 제외합니다.

| 지표 | 조건에 해당하는 건수(분자) | 비교 기준이 되는 전체 건수(분모) |
| --- | --- | --- |
| 전체 무결과율 | 첫 응답에서 모든 유형의 결과를 합해도 0건인 검색 | 정상적으로 완료한 검색 |
| 게시글 무결과율 | 첫 응답에서 글이 0건인 검색 | 통합 또는 게시글 검색으로 시작했고 첫 응답의 글 수를 확인한 검색 |
| 전체 클릭률 | 첫 응답에 결과가 있고 검색 후 10분이 되기 전에 결과를 클릭한 검색 | 첫 응답에 결과가 한 건 이상 있는 검색 |
| 게시글 클릭률 | 첫 응답에 글이 있고 검색 후 10분이 되기 전에 글을 클릭한 검색 | 첫 응답에 글이 한 건 이상 있는 검색 |
| 검색 후 반응률 | 첫 응답에 결과가 있고 글을 누른 회원이 클릭 후 30분이 되기 전에 그 글에 반응한 검색 | 첫 응답에 결과가 있고 유효한 클릭이 발생한 검색. 회원·태그를 클릭한 검색도 포함 |
| 재검색률 | 5분이 되기 전에 다른 검색어로 다시 검색한 경우 | 회원을 식별할 수 있고 검색 후 5분간 관찰할 수 있는 검색 |
| 재검색 성공률 | 검색어를 바꾼 뒤 새 검색에서 10분이 되기 전에 글을 클릭한 경우 | 검색어를 바꾼 뒤 새 검색의 클릭 관찰을 마친 경우 |

- **집계 대상**　오류·페이지 이동·자동완성·채팅 상대 찾기·시험 기록은 뺍니다. 순위를 매길 때 쓰는 분당 제한은 적용하지 않습니다. 첫 결과가 0건인데 탭을 바꿔 클릭했다면 실제 클릭과 ‘탭 변경 후 성공’에만 더합니다. S11 클릭률·반응률과 재검색 성공에는 넣지 않습니다.
- **반응을 연결하는 방법**　좋아요·북마크 추가와 댓글 작성은 발생한 시점에 `is_reacted`로 기록합니다. 취소해도 발생 기록은 남기고 관찰 종료 때 남은 반응은 따로 셉니다. 같은 회원이 같은 글을 여러 번 눌렀다면 반응 직전의 유효 클릭 한 건에만 연결합니다. 연결할 근거가 부족하면 미측정입니다.
- **미클릭과 미측정**　클릭 기록이 정상 수집됐고 10분간 유효 클릭이 없을 때만 ‘미클릭’(`is_abandoned`)으로 표시합니다. 분모가 없는 경우, 수집 누락, 관찰 중, 실제 0%를 구분합니다.

### 7.4 검색어를 바꾼 경우와 집계 확정 시점

한 회원이 A를 검색한 뒤 5분이 되기 전에 처음으로 다른 말 B를 검색하면 A→B로 연결합니다. 같은 말 반복과 탭 변경은 건너뜁니다. 방문 번호가 있으면 같은 방문 안에서만 연결합니다. 회원과 시각으로 추정한 경우는 표시하고 비회원은 제외합니다.

A→B와 B→A는 다른 쌍입니다. 처음 검색한 날짜를 기준으로 실제 회원 5명 이상이 직접 A에서 B로 바꾼 쌍만 저장합니다. 추천을 눌렀거나 경로를 알 수 없는 경우는 인원과 순위 계산에서 뺍니다. 두 검색어가 모두 승인됐고 직접 바꾼 뒤 글을 클릭한 사례가 있어야 추천합니다. 성공률이 높은 쌍을 먼저 제안하고, 동률이면 회원이 많은 쌍을 먼저 제안합니다.

**왜 40분 뒤에 확정하나요?** 검색 후 10분이 되기 직전에 클릭해도 그때부터 30분간 반응을 살펴야 합니다. 검색 후 40분이 지나고 그 구간의 정제 자료가 모두 준비돼 원본 검증을 통과하면 `is_final=true`로 둡니다. 시각은 UTC로 저장하고 날짜는 한국 시간으로 정합니다. 23시 58분에 검색하고 다음 날 00시 05분에 클릭해 00시 28분에 좋아요를 눌렀다면 모두 처음 검색한 날에 셉니다.

## 8. 검증 및 인수 기준

### 8.1 데이터팀과 서비스팀의 공동 검증

| 시험 | 통과 조건 |
| --- | --- |
| 검색 집계 대조 | 검색 10건 중 첫 결과가 0건인 검색이 2건이고 나머지 8건 중 4건에서 클릭, 그중 1건에서 반응이 있었다면 무결과율 20%(2/10), 클릭률 50%(4/8), 반응률 25%(1/4). 첫 결과가 0건인 검색에서 탭을 바꿔 클릭하고 반응해도 세 비율은 그대로 유지 |
| 유형별 결과 수 | 글 0건·회원 3건·태그 2건이면 전체 결과는 5건이고 글을 못 찾은 검색은 1회. 회원만 검색했다면 게시글 무결과율 계산에서 제외 |
| 시간과 중복 | 5·10·30분이 되기 직전까지 포함하고 정확히 그 시각부터는 제외. 자정을 넘기거나 기록이 거꾸로 도착해도, 재전송·재실행을 해도 중복이나 확정값 손실이 없어야 함 |
| 원본과 집계 | 같은 시간대와 제외 조건으로 세면 Silver의 유효 검색 수와 Gold의 검색 행 수가 일치. `search_hourly.searches` 합계와 1% 넘게 차이 나면 원인과 영향을 기록 |
| 추천과 심사 | 검색자 수와 작성자 수가 각각 4명일 때와 5명일 때를 시험. 글 0건, 자료 누락, 보류·반려·철회를 구별하고 재실행 뒤에도 철회한 주제가 보이지 않는지 확인 |
| 실제 노출과 점수 | 글 20건 중 1~3위만 차례로 보였고 3위만 클릭했다면 1·2위만 0점 후보. 보이지 않은 17건과 클릭했어도 열람 시간을 모르는 글은 학습에서 제외 |
| 문서와 개인정보 | 수정·삭제 기록이 거꾸로 도착해도 숨기거나 삭제한 글은 한 조각도 사용할 수 없어야 함. 모든 문서의 버전을 대조하고 50건을 골라 사람이 개인정보가 남았는지 확인. 50건 미만이면 모두 확인 |
| 학습 자료 | 검색 이후의 정보를 입력값에 사용한 건수, 자료 구간 간 중복 검색 수, 시험 계정 포함 건수는 모두 0건. 검색과 연결되지 않은 클릭, 가상 회원, 판별 불가 표본은 따로 보고 |

### 8.2 늦게 들어온 기록과 집계 오류 처리

[매일 실행하는 집계 작업](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/data-pipelines/transforms/LAKE_DAILY.md#L38-L44)에서 어제·그제와 지연 기록이 영향을 준 검색일을 재검증합니다. 다음 날 기록이 더 필요하면 잠정값으로 둡니다. `search_hourly`는 검색량, `search_rank_hourly`는 순위, `search_quality_hourly`는 품질을 맡습니다. 각 담당 작업만 해당 값을 바꾸고 확정값을 잠정값으로 덮지 않습니다.

자료 누락, 연결 실패, 허용 범위를 벗어난 값, 중복과 재실행 결과를 `dq_check_runs`에 기록합니다. 중대한 오류가 발생하면 해당 구간의 통계 공개만 보류합니다. 최신 승인·공개 상태를 확인할 수 없으면 추천을 숨기고 검색·글쓰기는 유지합니다. 조건을 충족한 표본이 없으면 빈 자료와 제외 건수를 전달하고 모델 실험을 보류합니다.

### 8.3 인수 자료

- **데이터팀**　이벤트 항목과 표 정의서, 날짜별 검증 결과, 지연 기록 재처리 내역, 자동 실행과 장애 복구 시험 결과(SRC-D15)
- **서비스팀**　Gold·MariaDB·API·화면의 수치 대조표, F1~F7의 권한별 동작과 심사 결과 반영 기록
- **ML 담당자에게 전달할 자료**　핵심 4종과 재검색 1종, 자료 설명 파일, 사람의 판정 기준, 현행 검색 설정과 평가 결과

### 8.4 검색 1만 건을 처리하면 얼마나 저장해야 하나요?

[팀 시뮬레이션](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/simulation/loadtest/README.md#L145-L151)을 참고해 **검색 1만 건당** 저장할 결과 행 수와 파일 크기를 추정했습니다. 검색할 때마다 [통합 탭 최대 5건](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/services/sns/backend/tmi_sns/modules/search/service.py#L47-L51) 또는 [게시글 탭 기본 20건](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/services/sns/backend/tmi_sns/core/pagination.py#L14)만큼 글을 받는다고 가정했습니다.

| 검색 한 번에 받는 글 수 | 결과 행 수 | 복제 전 | 3중 복제 시 |
| --- | ---: | ---: | ---: |
| 5건 × 1페이지 | 5만 행 | 2.87 MB | 8.62 MB |
| 20건 × 1페이지 | 20만 행 | 7.69 MB | 23.06 MB |
| 20건 × 2페이지 | 40만 행 | 14.31 MB | 42.92 MB |

**추정한 범위**　표의 용량은 `fact_search_result` 한 개에 해당합니다. 가상 데이터 23개 열을 Parquet 파일로 저장하고 Snappy로 압축했습니다. 1 MB는 100만 바이트이며 복제 용량은 반올림 전의 값으로 계산했습니다. 실제 글 수, 압축률, 복제 수는 운영 환경에서 확인합니다. Kafka, 원본, Silver, 나머지 Gold, ML 자료와 임시 파일의 용량은 별도로 측정합니다.

### 8.5 기존 작업에 미치는 영향과 자원 사용량 확인

[저장소 설정](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/infra/spark/README.md#L80-L96)을 보면 워커 3대에서 YARN이 할당할 수 있는 메모리는 총 7,680 MB입니다. 상시 작업 3개와 배치 작업 1개에 4,992 MB를 배정하는 구성입니다. 일반 배치의 실행기 메모리는 768 MB입니다. [배치는 한 번에 1개](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/data-pipelines/transforms/run_batch.sh#L16-L22)만 실행합니다. [시작 제한 시간 30분](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/infra/systemd/tmi-spark-batch@.service#L12-L25)에는 앞선 작업이 끝날 때까지 기다리는 시간도 포함됩니다. 실제 가용 메모리와 실행 시간은 운영 환경에서 확인합니다.

1. **수집**　기존 수집기가 결과 목록에서 글 번호·버전·순위를 함께 기록하도록 합니다. 글마다 DB를 다시 조회하지 않습니다. 검색 전용 Spark 작업을 추가로 상시 실행하지 않습니다.
2. **매일 집계**　4.1절의 선행 조건에 따라 [데이터 레이크 자료](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/infra/systemd/tmi-spark-batch@lake_daily.timer#L6)와 이용 통계가 준비되면 검색별·글별 기록과 재검색 통계를 만듭니다. 주제별 통계에는 확정 트렌드와 글·태그 [DB 사본](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/infra/systemd/tmi-spark-batch@db_daily.timer#L6)도 필요합니다. 다시 계산할 날짜는 8.2절을 따릅니다. [이용 통계 확정](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/infra/systemd/tmi-spark-batch@usage_daily.timer#L6)·[광고](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/infra/systemd/tmi-spark-batch@ad_mart.timer#L6)·[피드](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/infra/systemd/tmi-spark-batch@feed_daily.timer#L6)·[피드 순위 자료](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/infra/systemd/tmi-spark-batch@feed_ranking.timer#L6)와 콘텐츠 집계가 늦어지지 않도록 실행 순서를 정합니다.
3. **중복 조회 줄이기**　[회원 유지 작업에서 쓰는 글 사본](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/data-pipelines/transforms/member_retention.py#L135-L157)을 재사용합니다. 글과 작성자가 연결된 비율을 함께 확인합니다. 모든 화면의 노출을 보관하되 [피드 통계 계산](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/data-pipelines/transforms/feed_daily.py#L255-L317) 직전에 피드 화면만 고릅니다. 행 수 검사 `DQ-C06`에도 같은 화면 기준을 적용합니다.
4. **ML 자료 생성**　결과 목록과 회원 행동을 연결한 자료로 관련도와 순위 자료를 함께 만듭니다. 시험용 자료를 만들 때와 최종본을 확정할 때만 전체 자료를 읽습니다. 본문 변경·숨김·삭제는 매일 반영합니다.

다른 날짜에 같은 `search_id`가 저장됐는지 확인하려면 [이전에 처리가 끝난 날짜의 검색 번호](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/data-pipelines/transforms/search_daily.py#L229-L253)도 읽어야 합니다. 검사할 날짜를 늘리며 읽은 데이터 양과 시간을 측정합니다. [주제 집계](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/data-pipelines/transforms/keyword_gap_daily.py#L237-L245)는 DB에 쓰기 전 후보 수와 Spark 드라이버의 최대 메모리 사용량도 확인합니다.

> **부하 시험**　같은 입력으로 기존 배치만 실행한 경우, 검색 Gold를 추가한 경우, ML 자료까지 만든 경우를 비교합니다. 대기·처리 시간, 읽고 쓴 데이터 양, 메모리, 작업 간 데이터 이동량(셔플), 임시 디스크 사용량, 후속 작업 지연, 검색 API 요청의 95%가 응답을 받는 데 걸리는 시간(P95)을 기록합니다. 한도를 넘으면 중복 읽기를 줄이고 실행 순서를 조정해 다시 시험합니다.

### 8.6 수집부터 화면까지 같은 자료로 확인하는 인수 시험

**시험 조건**　아래 수치는 검수용 예시입니다. 격리된 환경에서 실제 집계 조건을 충족하는 승인 검색어 한 개와 회원 6명을 준비합니다. 운영 통계에는 시험 기록을 섞지 않습니다. 기준일·시간대·검색어 번호·배포 버전을 고정하고, 같은 입력의 처리 결과를 단계마다 대조합니다. 사례 A의 시간대에는 예시 외의 검색을 넣지 않습니다.

#### 사례 A · 지금 검색한 10건은 언제 어디에서 보이나요?

한국 시간 14시부터 14시 35분까지 정상 검색 10건이 발생했습니다. 2건은 첫 결과가 없었습니다. 나머지 8건 중 4건에서 글을 클릭했습니다. 이 중 한 검색에서 글을 두 개 눌러 **클릭은 5회, 클릭이 발생한 검색은 4건**입니다. 클릭한 글에 반응한 검색은 1건입니다.

| 확인 시점 | 대조할 자료와 화면 | 기대 결과 |
| --- | --- | --- |
| 검색 직후 | [Kafka 행동 기록](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/docs/design/behavior-events.md#L109-L123)에서 최초 검색과 후속 행동 확인 | 검색 완료 10건. 페이지 이동과 클릭 재전송이 검색 수를 늘리지 않음 |
| 14:35 이후 처리 완료 | `search_hourly` → `GET /api/admin/dashboard` → 이번 시간 검색 카드 | 잠정 10건, 전체 무결과 2건, 무결과율 20%. 마지막 집계 저장 시각과 상태가 보임 |
| 15:00 이후 | [완료된 시간대의 순위](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/services/admin/backend/tmi_admin/modules/analytics/keywords.py#L82-L109)와 `GET /api/admin/keywords` | 14시 구간이 조회 대상이 됨. 순위는 분당 중복을 제거하므로 10건과 다를 수 있음. 품질이 없으면 ‘미집계’ |
| 일 배치 완료 | HDFS `mart.fact_search` → `search_quality_hourly` → 관리자 검색 품질 화면 | 검색 10행, 중복 0건. 무결과율 2/10 = 20%, 클릭률 4/8 = 50%, 반응률 1/4 = 25% |
| 장애와 재실행 | 동일 날짜의 실행 이력, 직전 정상 통계, 복구 후 DB와 API 비교 | 선행 실패 시 잘못된 0건을 게시하지 않음. 복구 후 10행과 세 비율 유지. 확정값을 잠정값으로 덮지 않음 |

#### 사례 B · 운영자가 승인한 ‘방한 텐트’가 검색에 도움이 됐나요?

1. **주제 판정**　기존 공개 글이 20건이고 새 글이 0건이면 관리자 화면에서도 두 수가 구분돼야 합니다. 글 사본을 읽지 못했다면 ‘미집계’로 표시합니다.
2. **승인과 작성**　5.1~5.2절의 검색자·작성자 기준을 충족한 주제를 승인합니다. 추천을 선택해 글 B를 게시하고, 같은 태그를 직접 붙인 비교 글도 하나 게시합니다. 추천 출처는 B에만 남아야 합니다.
3. **색인과 노출**　B의 제목이나 본문에 ‘방한 텐트’를 넣습니다. [검색 후보를 찾는 조건](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/services/sns/backend/tmi_sns/modules/search/es_repository.py#L17-L27)이 제목·본문을 확인하므로 태그만으로 검색된다고 가정하지 않습니다. ES에 등록된 버전, 검색 결과의 B, 화면에 보인 B를 차례로 확인합니다.
4. **다른 회원의 클릭**　다른 회원이 글 A를 먼저 누른 뒤 B를 누릅니다. B의 클릭 기록을 다시 보내도 추천 작성 글 1건, 유입 글 1건, 유입 검색 1건입니다. 작성자 본인의 클릭은 제외합니다.
5. **철회와 삭제**　승인을 철회한 뒤 다시 집계해도 주제를 추천하지 않습니다. B를 숨기면 검색에서 제외하고 다음 문서 생성 후에도 사용 가능한 문서 조각이 없는지 확인합니다.

> **인수 기록**　데이터팀은 실행 번호와 건수, 서비스팀은 API 응답과 화면, 운영팀은 승인·철회 결과를 같은 검증표에 남깁니다. 발생·수신·저장·화면 확인 시각을 구분하고 개인별 기록은 공유하지 않습니다.

## 9. 4차 ML에서 비교할 검색 방식과 평가 기준

### 9.1 3차에서 미리 측정할 검색 성능

일반적인 검색어, 결과가 적거나 없는 검색어, 같은 뜻을 다르게 표현한 검색어를 고릅니다. 공개 글과 회원이 검색어를 바꿔 찾은 글을 살펴 현재 검색에서 빠진 관련 글을 확인합니다. 사람이 최종 평가에 사용할 검색어와 글의 조합은 학습이나 설정 조정에 쓰지 않습니다.

- **사람의 판정**　같은 검색어와 같은 버전의 글을 보고 ‘관련 없음·부분 관련·직접 관련’ 중 하나를 고릅니다. 관련 글이 실제로 없는 경우와 판정 근거가 부족한 경우는 구분합니다. 아직 판정하지 않은 글에는 임의로 0점을 주지 않습니다.
- **순위 평가**　상위 10건에서 관련성 높은 글이 앞에 나오는지(NDCG@10), 첫 관련 글이 얼마나 빨리 나오는지(MRR), 상위 10건 중 관련 글이 몇 퍼센트인지(Precision@10), 관련 있다고 판정한 글 중 몇 퍼센트를 상위 10건에서 찾았는지(Recall@10)를 기록합니다. 관련 글이 있는데 결과가 0건이면 순위 점수도 0입니다.
- **비교 조건**　실제 회원과 가상 회원을 구분하고 부하 시험 기록은 제외합니다. 표본 수와 한계를 밝히고 같은 검색어·글 버전·접근 권한·요청량에서 P95 응답 시간과 무결과율을 비교합니다.

### 9.2 검색 방식별 비교 실험

| 실험 | 방식 | 검증할 질문 |
| --- | --- | --- |
| A | 현재 Elasticsearch 검색 | 어떤 검색어에서 관련 글을 놓치는가? |
| B | 제목·본문·태그 가중치 조정 | 기존 검색 설정만 조정해도 충분한가? |
| C | 키워드로 찾은 글과 임베딩으로 찾은 글을 함께 제시 | 표현이 달라도 뜻이 가까운 글을 더 찾는가? |
| D | C에서 찾은 글의 순서를 모델로 다시 정함(Learning to Rank) | 관련 글의 순위가 오르고 응답 시간과 비용은 허용 범위에 드는가? |

순위 모델 후보는 LightGBM LambdaRank와 XGBoost입니다. 4차에서는 6.3절의 점수와 별도로 0~4점 기준을 시험합니다. 화면에서 보고 건너뛴 글은 0점입니다. 클릭 후 열람 시간이 5초 미만이면 1점, 5초 이상 15초 미만이면 2점, 15초 이상이면 3점입니다. 반응이 있으면 열람 시간보다 우선해 4점을 줍니다. 근거가 부족한 기록은 뺍니다.

### 9.3 서비스 적용과 운영

‘자취 요리’를 검색해 뜻이 비슷한 ‘혼밥 레시피’를 찾아도 [검색어가 그대로 들어 있는지](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/services/sns/backend/tmi_sns/modules/search/service.py#L93-L100)를 [최종 검사](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/services/sns/backend/tmi_sns/modules/search/es_repository.py#L75-L102)에서 다시 확인하면 이 글은 빠질 수 있습니다. 뜻으로 찾은 글에는 문구 일치 조건을 다르게 적용해 비교합니다. 공개 여부·차단·삭제·글 버전은 모든 방식에서 확인합니다.

임베딩을 만든 모델의 이름·버전과 계산 비용을 기록하고 모델은 MinIO `tmi-models/search_relevance/`에 저장합니다. 관련도·지연·비용 기준을 통과하면 [요청서 5의 GRW-F4](05-member-retention.md)에 따라 회원을 나눠 A/B 테스트를 합니다. 회원을 배정하기 전에는 오프라인 결과만 보고합니다. 오류가 나거나 삭제 글이 보이거나 응답 시간 한도를 넘으면 기존 검색으로 돌아갑니다.

**게시글 검색 성공률**은 관찰을 마친 통합·게시글 검색 중 클릭한 글을 15초 이상 읽었거나 그 글에 반응한 검색의 비율입니다. 유효한 클릭만 인정합니다.

## 부록. 협의 사항과 인계 확인

### A. 데이터 버전과 변경 이력

자료는 `/ai/<name>/v=<YYYY-MM-DD>`에 저장합니다. 같은 날 수정해도 확정본을 덮어쓰지 않도록 새 버전 번호를 부여합니다. 이전 버전을 쓰지 않게 된 이유도 기록합니다.

| 기록 위치 | 필수 기록 |
| --- | --- |
| 행동 기반 학습 자료 | `sample_id`, `as_of_at`, `f_*`, `label`, `split`, `v`. 어떤 검색에서 함께 제시된 글인지 확인할 수 있도록 검색어·목록·글 번호를 기록 |
| 각 버전의 `_card.json` | 생성 시각, 대상 기간, 입력 경로와 버전, 코드 버전, 행 수, 점수 분포, 사유별 제외 건수, 회원 유형별 비중, 학습·검증·평가를 나눈 시점. 입력 특징·라벨·개인정보 처리·자료 분할에 적용한 규칙별 버전 |
| 평가 기록 | 검색어 유형별 건수, 판정 기준, 글과 색인의 버전, 검색 설정, 요청량 등 시험 조건, 실측값과 측정하지 못한 항목 |

행동 기록에는 검색어 원문·인증값·IP·글 본문을 넣지 않습니다. 회원별 검색 경로는 화면과 데이터 품질 로그에 남기지 않습니다. 과거 자료를 읽을 때도 현재의 접근 권한과 글의 삭제·숨김 상태를 확인합니다.

### B. 업무별 관련 이슈

2026-12-30 확인 기준입니다. 이슈의 종료 여부와 운영 환경의 검증 결과를 구분합니다. 최신 상태는 각 이슈에서 확인합니다.

| 영역 | 확인 항목 | 열린 이슈 | 종료된 이슈 |
| --- | --- | --- | --- |
| 수집 | 수집 여부 확인, 서버가 보낸 페이지와 실제 화면에 보인 글 연결 | [#255](https://github.com/encore-ai-campus/mlo-03-p3-team3/issues/255) | [#408](https://github.com/encore-ai-campus/mlo-03-p3-team3/issues/408) [#459](https://github.com/encore-ai-campus/mlo-03-p3-team3/issues/459) |
| 통계 | 검색 Gold, 품질 집계, 관리자 품질 화면과 배치 실행 이력 | [#449](https://github.com/encore-ai-campus/mlo-03-p3-team3/issues/449) [#450](https://github.com/encore-ai-campus/mlo-03-p3-team3/issues/450) [#451](https://github.com/encore-ai-campus/mlo-03-p3-team3/issues/451) [#471](https://github.com/encore-ai-campus/mlo-03-p3-team3/issues/471) | — |
| 주제 | 검색어 심사, 순위 집계, 글이 부족한 주제 검토와 글쓰기 연결 | [#456](https://github.com/encore-ai-campus/mlo-03-p3-team3/issues/456) | [#452](https://github.com/encore-ai-campus/mlo-03-p3-team3/issues/452) [#455](https://github.com/encore-ai-campus/mlo-03-p3-team3/issues/455) [#453](https://github.com/encore-ai-campus/mlo-03-p3-team3/issues/453) [#454](https://github.com/encore-ai-campus/mlo-03-p3-team3/issues/454) |
| 품질 | 검색어 변경과 변경 뒤 클릭 분석, 품질 경고와 기록 지연 확인 | [#468](https://github.com/encore-ai-campus/mlo-03-p3-team3/issues/468) | [#458](https://github.com/encore-ai-campus/mlo-03-p3-team3/issues/458) [#466](https://github.com/encore-ai-campus/mlo-03-p3-team3/issues/466) [#465](https://github.com/encore-ai-campus/mlo-03-p3-team3/issues/465) [#467](https://github.com/encore-ai-campus/mlo-03-p3-team3/issues/467) |
| ML | 기존 검색 측정 및 AI 자료 인계. 모델 비교는 4차로 분리 | [#460](https://github.com/encore-ai-campus/mlo-03-p3-team3/issues/460) [#464](https://github.com/encore-ai-campus/mlo-03-p3-team3/issues/464) | [#461](https://github.com/encore-ai-campus/mlo-03-p3-team3/issues/461) |

검색 배치 예약, 추천 글의 검색 유입, 이번 시간 검색 카드는 각각 4.1절, 5.3절, 5.4절에서 별도로 검수합니다. 예를 들어 #471에서 다루는 실행 이력 조회만으로는 자동 실행을 확인할 수 없습니다.

### C. 담당별 협의 사항

- [ ] **검색기획·데이터팀**　5.1절의 검색어·태그 연결과 실제 회원 기준, 7.3절의 시간 범위와 분모를 지표 사전과 자동 시험에 똑같이 반영합니다.
- [ ] **데이터·안전팀**　Gold·본문 이력·ML 자료마다 열람 계정, 보관 만료 시점, 삭제 담당자를 정합니다. 예를 들어 심사를 마친 글을 작성자가 수정한 뒤 숨기면 검색에서 뺍니다. 안전팀은 심사 당시 버전을 보관할 권한이 있을 때만 그 버전을 조회합니다.
- [ ] **검색기획·ML팀**　실험 전에 검색어 유형별 표본 수, 판정자, 자료 분할 기준, 목표 관련도와 허용 가능한 응답 시간·비용을 정합니다.
- [ ] **운영팀**　글이 없는 주제의 공개 여부와 승인 전후 비교에 쓸 검색 범위·대상·최소 표본 수를 정합니다. 외부 트렌드는 [저장 허용 범위](../../../data-pipelines/ingestion/trends/README.md)를 확인하고 검토합니다.

### D. 인계 및 효과 검증

ML 담당자는 전달받은 자료로 행 수, 점수 분포, 기존 검색의 평가 점수를 재현합니다. 글의 공개 상태가 바뀌면 평가 자료와 기준 점수도 함께 갱신합니다. 운영팀은 주제 승인 전후의 검색량, 게시글 무결과율, 추천 주제로 작성한 글의 검색 유입을 같은 조건에서 비교합니다. 표본이 적으면 효과 판단을 보류합니다.

[서비스 기획서](../tmi-service-spec.md) · [Gold·AI 데이터 사전](../../data/gold-dictionary.md) · [행동 이벤트 명세](../../design/behavior-events.md)

### E. 현재 코드와 이번 요청의 차이

아래는 [develop ea889854](https://github.com/encore-ai-campus/mlo-03-p3-team3/tree/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb)의 구현과 대조한 내용입니다. 변경하는 데이터 항목과 계산식은 해당 변경 요청(PR)에 사전과 시험 결과를 함께 첨부합니다.

| 대상 | 현재 확인한 동작 | 추가 개발과 검수 기준 |
| --- | --- | --- |
| [#449 검색 Gold](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/data-pipelines/transforms/SEARCH_DAILY.md#L18-L24) | 5·10·30분의 끝 시각 제외. 좋아요·북마크·댓글은 발생 시 세고 [열람 시간은 검색별로 합산](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/data-pipelines/transforms/search_daily.py#L33-L63) | 취소 후 남은 반응과 처음 누른 글의 열람 시간은 별도 기록. 학습 점수와 추천 유입은 결과별 행동으로 확인 |
| [#450 품질](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/data-pipelines/transforms/SEARCH_QUALITY_HOURLY.md#L7-L15) · [#451 조회](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/services/admin/backend/tmi_admin/modules/analytics/keywords.py#L82-L153) | 검색량과 품질을 UTC 기준 시간·검색어 번호로 연결. [첫 무결과 후 클릭](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/data-pipelines/transforms/SEARCH_QUALITY_HOURLY.md#L28-L41)은 클릭 횟수에만 포함 | 1분 갱신 카드와 완료된 시간의 순위를 구분. 품질이 일부만 집계됐을 때도 상태 표시 |
| [#453 주제 집계](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/data-pipelines/transforms/keyword_gap_daily.py#L110-L161) | 당일 새 글 수와 전체 무결과 사용. [트렌드 원천](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/data-pipelines/transforms/trend_daily.py#L180-L200)은 검색 범위 미구분 | `post_count`의 새 글 의미를 유지. 현재 공개 글 수와 통합·게시글 검색의 게시글 무결과율을 별도 집계 |
| [#454 주제 선택](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/services/sns/frontend/src/views/posts/ComposeView.vue#L104-L123) | 글을 공유할 때 선택한 주제를 태그로 추가. [회원 조회 조건](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/services/sns/backend/tmi_sns/modules/search/topics.py#L62-L71)은 글 0건도 허용 | 5.2절의 승인·작성자 조건 적용. 게시 성공 시 출처를 남기고 직접 입력과 구분 |
| [#458 재검색](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/data-pipelines/transforms/search_reformulations_daily.py#L26-L64) | 전날의 승인된 쌍을 [고유 회원 수 순으로 최대 3개](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/services/sns/backend/tmi_sns/modules/search/reformulations.py#L14-L56) 제안 | 실제 회원이 직접 바꾼 검색만 순위에 반영. 클릭 성공률과 추천 경유 여부를 별도 계산 |
| [#459 결과 목록](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/contracts/events/search.served.v1.json#L4-L69) | [Silver](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/data-pipelines/transforms/LAKE_DAILY.md#L17-L22)는 `event_id + rank`로 글을 구분하고 여러 속성으로 클릭을 연결 | 목록 번호를 노출·클릭까지 전달. 같은 응답을 구별할 수 있으면 기존 이벤트 ID 재사용. 글 버전·점수 확인 |

### F. 여러 팀이 함께 바꾸는 표와 장애 복구 시험

- **공통 정의**　데이터팀은 [표 목록](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/contracts/lake/tables.json#L51-L84)에 결과별 기록·재검색 통계와 순위·평가·재검색 ML 자료를 등록합니다. 행을 구분하는 키와 생성 작업을 명시하고 PR에 [표 검증](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/scripts/verify_lake_tables.py#L146-L177) 결과를 첨부합니다.
- **HDFS 복구**　[기존 파일을 새 파일로 교체하는 과정](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/data-pipelines/transforms/search_daily.py#L158-L182)의 직전·직후에 오류를 재현합니다. 이전 자료 복구와 조회 공백 여부를 확인하고 두 번 실행해도 중복 0건, 키와 행 수가 같은지 점검합니다.
- **DB 반영 실패**　Gold를 만들었지만 DB 저장에 실패하면 직전 통계와 실패 상태를 표시합니다. 승인 철회·글 숨김·삭제는 즉시 반영합니다. 재처리 후 Gold·DB·API의 건수와 심사 상태를 대조합니다.

### G. 기록과 후속 개선

인수 기준은 요청서와 데이터 사전에 둡니다. [팀 위키 작성 기준](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/ea889854a9a528daeb1c7fbc5151e0ef78c1edbb/README.md#L82-L92)에 맞춰 문제·원인·해결·시험 결과를 요약하고 상세 수치와 재현 절차는 검증 문서에 남깁니다. 추가 실험은 목적과 채택 기준을 기록해 별도 이슈로 관리합니다.
