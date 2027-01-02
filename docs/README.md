# TMI 문서

TMI에는 SNS·관리자·광고주 앱이 있습니다. 처음 실행한다면 [로컬에서 세 앱 시작하기](../README.md#로컬에서-실행하기)를 따라 하세요. 이미 실행 중이라면 아래에서 하려는 작업을 선택하세요.

| 하려는 작업 | 먼저 읽을 문서 | 다음 단계 |
| --- | --- | --- |
| 앱 하나를 직접 실행하기 | [SNS](../services/sns/README.md) · [관리자](../services/admin/README.md) · [광고주](../services/advertiser/README.md) | [환경 설정과 문제 해결](../infra/local/README.md) |
| 기능이나 문서 수정하기 | [기여 가이드](../CONTRIBUTING.md) | [공통 개발 규칙](development-guide.md) · [문서 작성 가이드](style-guide.md) |
| 요청이 처리되는 과정 이해하기 | [서비스 구조와 데이터 흐름](TMI-service-architecture.md) | [코드 위치](project-structure.md) · [설계 결정](adr/README.md) |
| 지표의 계산 기준 찾기 | [요청서별 데이터 흐름](../data-pipelines/README.md) · [처리 작업](#데이터-요청서와-처리-작업) | [이벤트와 테이블](#이벤트와-테이블) |
| 배포 결과 또는 장애 확인하기 | [배포와 문제 해결](#배포와-문제-해결) | [증상별 진단](../infra/README.md#증상별-진단) · [시스템 모니터링](../infra/monitoring/README.md) |

이 문서는 **현재 보고 있는 브랜치의 코드**를 기준으로 합니다. 특정 배포 버전의 동작을 확인할 때는 [릴리스](https://github.com/encore-ai-campus/mlo-03-p3-team3/releases)에서 해당 태그를 선택하세요. 운영 상태는 배포 기록과 실행 이력에서 확인합니다.

## 앱과 API

구현된 요청과 응답은 각 앱의 FastAPI 문서에서 확인하세요. 아래 주소는 [로컬 Compose](../infra/local/README.md)의 기본 포트를 사용합니다. [API 공통 규칙](design/api-spec.md)과 설계 초안에는 구현 전 제안도 포함됩니다.

| 앱 | 로컬 OpenAPI 문서 | 기능별 안내 |
| --- | --- | --- |
| SNS | [18000/docs](http://localhost:18000/docs) | [사용자 API 설계](design/api-spec-user.md) · [게시글 작성](post-create.md) · [게시글 라우터](../services/sns/backend/tmi_sns/modules/posts/router.py) |
| 관리자 | [18001/docs](http://localhost:18001/docs) | [관리자 API 설계](design/api-spec-admin.md) · [역할과 시연 계정](admin-prototype.md) · [안전 관제](admin-safety.md) |
| 광고주 | [18002/docs](http://localhost:18002/docs) | [캠페인 관리](../services/advertiser/backend/tmi_advertiser/modules/ads/editing.py) · [보고서](../services/advertiser/backend/tmi_advertiser/modules/ads/advertiser.py) · [과금 내역](../services/advertiser/backend/tmi_advertiser/modules/ads/billing.py) |

데이터베이스 설계는 [ERD](design/erd.md)를 기준으로 합니다. 새 DB를 만들거나 기존 DB를 변경하기 전에 [설치·업그레이드·검증](../database/schema/README.md)에서 환경에 맞는 순서를 확인하세요.

## 데이터 요청서와 처리 작업

요청서는 해결할 문제와 인수 기준을 설명합니다. [데이터 처리 흐름](../data-pipelines/README.md)에서 입력부터 사용처까지 확인하고, 아래 표에서 필요한 계산 기준을 찾으세요.

| 요청서 | 처리 작업과 결과 |
| --- | --- |
| [1. 피드 개인화](planning/data-requests/01-feed-personalization.md) | [피드 노출과 회원별 관심 집계](../data-pipelines/transforms/feed_daily.py) · [추천 순위 학습용 자료](../data-pipelines/transforms/feed_ranking.py) |
| [2. 검색 품질과 콘텐츠 수요](planning/data-requests/02-search-content-gap.md) | [검색별 행동](../data-pipelines/transforms/SEARCH_DAILY.md) · [검색 품질](../data-pipelines/transforms/SEARCH_QUALITY_HOURLY.md) · [수요와 공급](../data-pipelines/transforms/keyword_gap_daily.py) |
| [3. 안전 관제](planning/data-requests/03-safety-review.md) | [도배·반복 활동 탐지](../data-pipelines/transforms/ABUSE_WATCH.md) · [안전 관제 일 배치](../data-pipelines/transforms/SAFETY_DAILY.md) · [관리자 검토](admin-safety.md) |
| [4. 광고 성과](planning/data-requests/04-ad-performance.md) | [광고 집계](../data-pipelines/transforms/ad_performance.py) · [노출과 학습 자료](../data-pipelines/transforms/AD_MART.md) |
| [5. 회원 유지](planning/data-requests/05-member-retention.md) | [활동 회원과 재방문율](../data-pipelines/transforms/MEMBERS_DAILY.md) · [회원 일별 데이터](../data-pipelines/transforms/MEMBER_RETENTION.md) |
| [6. 작성자 성장](planning/data-requests/06-creator-growth.md) | [주간 집계](../data-pipelines/transforms/CREATOR_WEEKLY.md) · [관리자 제공 테이블](design/creator-growth-admin-serving.md) · [심사 API](design/creator-growth-admin-api.md) |

### 요구사항별 구성도

2027년 1월 2일 `develop` 기준입니다. 요구사항 여섯 개를 그림마다 같은 번호와 색으로 표시했습니다.

| 그림 | 볼 수 있는 것 |
| --- | --- |
| [데이터 흐름도](design/diagrams/data-flow.png) | 회원의 행동이 이벤트와 집계표를 거쳐 화면으로 돌아오는 과정 |
| [서비스 흐름도](design/diagrams/service-flow.png) | 회원, 운영자, 광고주가 화면에서 겪는 순서 |
| [통합 데이터 파이프라인](design/diagrams/pipeline.png) | 수집부터 집계표까지의 공통 줄기와 요구사항별 표 |

서버 배치는 [실제 배포 구조](design/TMI-architecture-v11.png)와 [목표 배포 구조](design/TMI-architecture-to-be.png)에서 확인하세요. 그림을 고치려면 같은 이름의 `.excalidraw` 파일을 [excalidraw.com](https://excalidraw.com)에서 여세요. 아이콘은 [devicon](https://github.com/devicons/devicon)(MIT)과 [Simple Icons](https://github.com/simple-icons/simple-icons)(CC0)의 로고를 손그림으로 바꾸거나 직접 그렸습니다.

### 검색 통계 읽기

1. [행동 이벤트](design/behavior-events.md)에서 검색 시작·조건 변경·클릭을 구분하세요. [시간별 이용 집계](../data-pipelines/transforms/USAGE_HOURLY.md)는 검색량을, [검색별 행동](../data-pipelines/transforms/SEARCH_DAILY.md)은 검색 이후의 반응을 다룹니다.
2. [검색 순위](design/search-ranking.md)와 [검색어·콘텐츠 트렌드](design/search-keyword-trends.md)를 비교하기 전에 [작업별 최신성](design/search-freshness.md)과 [소수 검색자 보호 기준](design/search-comparison-privacy.md)을 확인하세요.
3. 관리자 화면과 내려받은 파일의 수치가 다르면 [집계 상태와 내보내기 기준](design/search-export-status.md)을 확인하세요. 일부 시간대의 집계가 누락되면 그 구간을 0건으로 채우지 않습니다.

검색 개선 자료에는 [재검색어 제안](../data-pipelines/transforms/SEARCH_REFORMULATIONS_DAILY.md), [한국어 검색어 교정](design/search-corrections.md), [인기순 평가](design/search-popular-relevance.md), [새 글 주제 제안](design/approved-writing-topics.md)이 있습니다.

### 이벤트와 테이블

| 확인할 내용 | 문서와 계약 |
| --- | --- |
| 이벤트 발생 조건과 필드 | [이벤트 목록](design/event-catalog.md) · [이벤트 로그](design/event-log.md) · [Kafka 이벤트 명세](design/kafka-event-spec.md) · [JSON 스키마](../contracts/events/) |
| 발행과 적재 | [Debezium](../infra/debezium/README.md) · [Python 발행기](../data-pipelines/ingestion/kafka/README.md) · [MongoDB 컨슈머](../data-pipelines/ingestion/mongodb/README.md) |
| 실행 주기와 선행 조건 | [스트리밍·배치 목록](../data-pipelines/transforms/README.md) · [검색 배치 예약](../data-pipelines/transforms/README.md#검색-배치-예약) |
| 데이터 레이크 | [저장과 품질 검사](../data-pipelines/transforms/LAKE_DAILY.md) · [테이블 목록과 상태](../contracts/lake/tables.json) · [골드·학습 데이터 사전](data/gold-dictionary.md) |
| 표를 추가하기 전 확인할 사항 | [표 중복 확인](data/table-rules.md) · [메타데이터 규칙](data/metadata.md) · [Hive 도입 계획](data/hive.md) · [카탈로그 등록과 검증](../data-pipelines/transforms/HIVE_CATALOG.md) · [요청서 양식](planning/data-requests/TEMPLATE.md) |

## 배포와 문제 해결

[배포와 장애 진단](../infra/README.md)에서 앱과 데이터 작업의 [배포 단위와 복구](../infra/README.md#배포-단위와-복구)를 확인하세요. 검색 문제는 [게시물 조회와 색인](design/search-architecture.md), [사용 기록과 지표](../data-pipelines/README.md#2-검색-품질과-콘텐츠-수요) 중 어느 단계에서 발생했는지 먼저 구분하세요.

| 상황 | 확인 순서 |
| --- | --- |
| 코드가 병합됐지만 서비스에 반영되지 않음 | [릴리스와 슬롯 선택](development-guide.md#배포와-버전-관리) → [Jenkins 배포 경로](../infra/jenkins/README.md) → [HAProxy 전환](../infra/haproxy/README.md) |
| 화면이나 API가 열리지 않음 | [앱·DB 응답 구분](../README.md#연결-상태-확인) → [호스트별 라우팅](../infra/haproxy/README.md) → [Nginx 화면과 미디어](../infra/nginx/README.md) |
| 사진을 업로드했지만 표시되지 않음 | [저장 모드와 미디어 요청](minio-media.md) → [Nginx 파일 경로](../infra/nginx/README.md) |
| 새 글이 검색 결과에 나타나지 않음 | [색인 지연 확인](../infra/monitoring/SEARCH_PIPELINE.md#index) → [Logstash](../infra/logstash/README.md) → [Elasticsearch 읽기 별칭](../infra/elasticsearch/README.md) |
| 검색량이나 품질 통계가 늦음 | [행동 이벤트 입력과 처리율](../infra/monitoring/SEARCH_PIPELINE.md#spark) → [Spark 실행 이력](../infra/spark/README.md) → [검색 배치 예약과 재처리 조건](../data-pipelines/transforms/README.md#검색-배치-예약) |
| 특정 날짜의 집계가 누락됨 | [작업별 원본과 재처리 가능 기간](../data-pipelines/workflows/README.md) → [저장 및 품질 검사](../data-pipelines/transforms/LAKE_DAILY.md) |
| 이벤트가 누락된 것으로 보임 | [수집 상태](../infra/monitoring/SEARCH_PIPELINE.md#collect) → [Kafka 토픽과 권한](../infra/kafka/README.md) → [Outbox 전환 기록과 복구 절차](handoff/debezium-outbox-cutover.md) |

실험을 준비하려면 [시뮬레이션 도구](../simulation/README.md)에서 [가상 이벤트](../simulation/events/README.md), [가상 사용자](../simulation/live/README.md), [검색 부하 시험](../simulation/loadtest/README.md)의 목적과 실행 환경을 먼저 확인하세요. 과거 측정값은 [검색 성능](design/search-performance-requirements.md)과 [파이프라인 시험 결과](design/pipeline-test-results.md)에서 확인할 수 있습니다.

## 기획과 결정 기록

- [TMI 기준 기획서](planning/tmi-service-spec.md)
- [아키텍처 결정 목록](adr/README.md) · [MongoDB 적재에 Python 컨슈머를 유지한 이유](adr/0001-keep-python-mongodb-consumers.md) · [회의록](../meetings) · [날짜별 안건](../meetings/README.md)
- [기능 분담](team/service-roles.md) · [팀 추가 가이드라인](team/guideline.md) · [공통 작업 지침](../AGENTS.md) · [팀 공용 스킬](team-skills.md)

<details>
<summary>초기 설계, 대안 비교와 단계별 검증 기록</summary>

다음 자료는 작성 당시의 판단과 실험 조건을 설명합니다. 지금 기준으로 대체된 초기 기획서와 검토 기록은 [v0.31.0의 docs](https://github.com/encore-ai-campus/mlo-03-p3-team3/tree/v0.31.0/docs)에서 볼 수 있습니다. 실행과 배포에는 위의 앱별 안내와 운영 절차를 사용하세요.

- **서비스** · [미디어 인수인계](handoff/backend-media.md) · [추천 알고리즘 조사](design/recommendation-reference.md)
- **검색** · [색인 방식 검토 이력](design/search-architecture.md) · [한국어 분석기 비교](design/search-analyzers.md) · [검색 엔진 비교](design/search-es-mariadb-comparison.md) · [집계 DB 검토](design/search-storage-review.md)
- **작성자 성장** · [파이프라인 설계](design/creator-growth-pipeline.md) · [지표 계산 위치](design/creator-growth-phase1-record.md) · [원천 확인](design/creator-growth-phase2-record.md) · [작성자 연결과 제외 기준](design/creator-growth-phase3-record.md) · [주간 결과](design/creator-growth-phase4-record.md)

### 구성도와 기획 예제

기록을 비교할 때는 다음 파일을 원래 경로에서 열어 보세요. 날짜는 회의일 또는 해당 경로의 Git 변경일입니다. 서버별 배포 현황은 해당 릴리스의 배포 기록을 확인하세요.

| 날짜 | 관련 자료 |
| --- | --- |
| 2026-12-17 | [회의록](../meetings/2026-12-17.md) · [전체 흐름](architecture-flow.png) · [데이터 흐름](data-flow.png) · [서비스 흐름](service-flow.png) · [웹 서비스 구성](web-service-architecture.png) |
| 2026-12-18 | [검색 추이 화면 예제](planning/sns-trend-demo.html) |
| 2026-12-28 | [시스템 구성](system-architecture.png) · [구성도 v9](design/TMI-architecture-v9.png) · [구성도 v10](design/TMI-architecture-v10.png) |
| 2027-01-02 | [실제 배포 구조 v11](design/TMI-architecture-v11.png) · [목표 배포 구조](design/TMI-architecture-to-be.png) |

</details>
