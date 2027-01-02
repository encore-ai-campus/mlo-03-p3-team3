# TMI 서비스 아키텍처

새 글이 검색 결과에 나타나는 과정과 검색 통계가 갱신되는 과정은 서로 다릅니다. 이 문서에서는 브라우저 요청부터 게시물 저장, 검색 색인, 관리자 통계까지 두 경로가 어디에서 갈라지는지 설명합니다.

[문서 홈](README.md) · [프로젝트 폴더 구조](project-structure.md) · [아키텍처 결정 기록](adr/README.md)

## 화면과 API 요청

[HAProxy 설정](../infra/haproxy/README.md)에서는 HAProxy가 HTTPS 연결을 처리하고 호스트 이름으로 SNS·관리자·광고주 앱을 구분합니다. 각 앱의 Vue 화면은 같은 출처의 `/api`를 호출합니다.

| 브라우저 요청 | HAProxy가 전달하는 곳 | 담당 작업 |
| --- | --- | --- |
| 화면 경로와 정적 파일 | 해당 앱의 [Nginx](../infra/nginx/README.md) | Vue 화면과 JavaScript·CSS 파일 제공 |
| `/api`, `/api/*`, `/docs`, `/redoc`, `/openapi.json` | 해당 앱의 FastAPI | API 접근 권한 확인, 업무 처리, API 문서 제공 |
| SNS의 `/api/ws/*` | SNS FastAPI | 실시간 채팅 연결 |
| `/media/*` | 저장 방식에 따라 Nginx 또는 SNS FastAPI | 기본 구성에서는 Nginx가 공유 파일을 제공합니다. [비공개 MinIO로 전환](minio-media.md)하면 세 호스트 모두 SNS API를 통해 미디어를 제공합니다. |

[로컬 Compose 환경](../infra/local/README.md)에서는 앱별 개발 서버가 API 요청을 전달합니다. 로컬 포트와 배포 환경의 내부 포트는 각각의 실행 안내에서 확인하세요.

## 게시물 저장과 검색 색인

2026년 12월 29일의 [이벤트 발행 결정](../infra/debezium/README.md)에 따르면 게시물처럼 DB 상태를 변경하는 이벤트는 Outbox와 Debezium을 거칩니다. 검색·조회·클릭 같은 행동 이벤트는 Kafka를 설정한 FastAPI에서 직접 발행합니다.

```mermaid
flowchart TD
    P["게시물 작성"] --> T["MariaDB에 게시물과 Outbox 행 저장"]
    T --> D["Debezium"]
    D --> K["Kafka"]
    S["검색과 클릭"] --> A["SNS FastAPI에서 행동 이벤트 발행"]
    A --> K
    K -->|게시물 변경| L["Logstash"]
    L --> E["Elasticsearch 게시물 색인"]
    K -->|행동 기록| U["Spark 이용 집계"]
    U --> M["관리자 검색량 통계"]
    K -->|행동·댓글·채팅| C["Python 컨슈머"]
    C --> B["MongoDB"]
```

1. **작성** · [SNS 화면](../services/sns/frontend/src/App.vue)에서 [게시물 편집기](../services/sns/frontend/src/views/posts/ComposeView.vue)가 [API 클라이언트](../services/sns/frontend/src/api/user.js)를 통해 `POST /api/posts`를 호출합니다.
2. **저장** · [게시물 라우터](../services/sns/backend/tmi_sns/modules/posts/router.py)가 작성자와 입력을 확인합니다. [게시물 서비스](../services/sns/backend/tmi_sns/modules/posts/service.py)는 게시물·태그와 `post.created` 이벤트를 한 트랜잭션에 기록합니다. 트랜잭션을 롤백하면 [Outbox](../services/sns/backend/tmi_sns/common/outbox.py)의 이벤트도 함께 사라집니다.
3. **색인** · Debezium이 `tmi.event_outbox`의 새 행을 Kafka로 보냅니다. [Logstash](../infra/logstash/README.md)는 게시물 변경을 `tmi-posts-v2`에 반영합니다. DB 저장과 색인 갱신은 별도로 진행되므로 두 시점에 차이가 생길 수 있습니다.
4. **검색** · `GET /api/search`의 게시물 검색은 [기본 설정](../services/sns/backend/tmi_sns/core/config.py)에서 MariaDB를 사용합니다. v2 색인 구성에서는 `SEARCH_BACKEND=elasticsearch`와 `ELASTICSEARCH_POST_INDEX=tmi-posts`를 함께 지정합니다. 색인 이름의 기본값은 `tmi-posts-v1`입니다. [검색 서비스](../services/sns/backend/tmi_sns/modules/search/service.py)는 읽기 별칭으로 후보를 찾고 [MariaDB에서 원문과 공개 여부](../services/sns/backend/tmi_sns/modules/search/es_repository.py)를 다시 확인합니다. 한 글자 검색어는 MariaDB에서 처리합니다.

[Python Outbox 발행기](../data-pipelines/ingestion/kafka/README.md)는 전환 경계 이전의 잔여 이벤트와 발행 확인·보관 정리를 담당합니다. [MongoDB 컨슈머](../data-pipelines/ingestion/mongodb/README.md)는 Kafka에서 행동·댓글·채팅 이벤트를 읽어 저장합니다. 두 프로그램의 역할과 전환 범위는 [Debezium 전환 절차](handoff/debezium-outbox-cutover.md)와 [ADR 0001](adr/0001-keep-python-mongodb-consumers.md)에서 확인할 수 있습니다.

## 검색량과 검색 품질

[검색 이벤트](design/behavior-events.md)를 읽는 작업마다 계산하는 값과 갱신 시점이 다릅니다. 검색량이 표시되더라도 같은 기간의 검색 품질 집계가 끝나지 않았을 수 있습니다.

| 지표 | 처리 방식 | 저장 결과 |
| --- | --- | --- |
| 검색량 | [이용 집계](../data-pipelines/transforms/USAGE_HOURLY.md)에서 `usage_hourly`가 1분마다 진행 중인 시간대의 잠정치를 갱신합니다. `usage_daily`는 매일 전날의 검색량을 다시 계산합니다. | `tmi_admin.search_hourly` |
| 검색별 행동 | [데이터 레이크 배치](../data-pipelines/transforms/LAKE_DAILY.md)가 HDFS에 원본과 정제 데이터를 저장합니다. [검색 일 배치](../data-pipelines/transforms/SEARCH_DAILY.md)는 검색 첫 페이지 조회 한 건에 조건 변경·클릭·후속 반응을 연결합니다. | `mart.fact_search` |
| 검색 품질 | [검색 품질 배치](../data-pipelines/transforms/SEARCH_QUALITY_HOURLY.md)가 일별 검색 결과를 검색 시작 시간과 검색어 번호별로 집계합니다. | `tmi_admin.search_quality_hourly` |

관리자 앱에서는 [검색 통계의 최신성](design/search-freshness.md)을 `GET /api/admin/freshness/search`로 확인합니다. 새 게시물이 검색되지 않으면 색인 경로를, 검색량만 늦으면 행동 이벤트 유입과 Spark 처리 상태를 먼저 확인하세요. [증상별 점검표](../infra/monitoring/SEARCH_PIPELINE.md)에서 두 경로의 지표를 비교할 수 있습니다.

## 배포 단위와 운영 확인

- **웹 앱** · [Jenkins 설치·전환 스크립트](../infra/jenkins/README.md)는 세 화면을 함께 배포하고 세 백엔드도 한 묶음으로 배포합니다. 계층별로 대기 슬롯을 검증한 뒤 트래픽을 전환합니다. 앱별 독립 배포와 롤백은 향후 분리 시의 목표입니다.
- **데이터 처리** · 발행기와 컨슈머는 웹 앱의 Blue/Green 전환과 별도로 배포합니다. Spark 작업은 [Gateway](../infra/spark/README.md)에서 YARN에 제출합니다. 타이머 활성 상태와 작업 성공 여부는 [예약표와 실행 이력](../data-pipelines/transforms/README.md#검색-배치-예약)을 기준으로 각각 확인하세요.
- **운영 상태** · 저장소의 구성 예시만으로 활성 슬롯, 실제 미디어 저장 방식이나 가장 최근의 배치 성공 여부를 알 수 없습니다. 배포 커밋, 서버 설정과 해당 시점의 실행 기록을 대조하세요.

## 이전 구조도

아래 그림은 [2026년 12월 24일에 문서에 추가한 서비스 구조도](https://github.com/encore-ai-campus/mlo-03-p3-team3/commit/8f11480246399887fd56819d35a1e40485b30e92)입니다. 이 그림과 [12월 28일의 v10](design/TMI-architecture-v10.png)은 12월 29일의 이벤트 발행 결정 이전 자료입니다. 지금 구조는 [구성도 v11](design/TMI-architecture-v11.png)에서 확인하세요.

<img width="863" height="662" alt="아키텍처" src="https://github.com/user-attachments/assets/28515a47-e47c-4f21-8b2b-94725b3e5840" />
