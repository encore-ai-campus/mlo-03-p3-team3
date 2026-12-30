# 프로젝트 폴더 구조

코드를 찾을 때는 **앱 3개**(SNS·관리자·광고주) 중 하나를 고르세요. 담당자를 찾을 때는 **기능 영역 5개**(계정·관계, 콘텐츠, 탐색·소통, 데이터·통계, 안전·운영)로 나눈 [서비스 분담](team/service-roles.md)을 확인하세요. 예를 들어 검색 화면은 SNS 앱에, 검색 통계 화면은 관리자 앱에 있습니다.

[문서 홈](README.md) · [요청과 데이터 흐름](TMI-service-architecture.md) · [로컬 실행](../infra/local/README.md)

## 저장소 최상위

| 경로 | 용도 |
| --- | --- |
| [services/](../services/) | SNS·관리자·광고주 앱의 Vue 프론트엔드와 FastAPI 백엔드 |
| [tests/backend/](../tests/backend/) | 앱별 API, 앱 간 연동, 데이터 파이프라인 회귀 테스트 |
| [database/](../database/) | MariaDB 신규 설치와 기존 DB 마이그레이션 |
| [contracts/events/](../contracts/events/) · [contracts/lake/](../contracts/lake/) | 이벤트 JSON 스키마와 데이터 레이크의 테이블 목록 |
| [data-pipelines/](../data-pipelines/) | 이벤트 발행·수집, Spark 집계, 이상 행동 탐지, 재처리 안내 |
| [simulation/](../simulation/README.md) | 페르소나, 가상 사용자 실행기, 부하 테스트 도구. 서비스 배포 대상에서 제외 |
| [infra/](../infra/) | 로컬 환경, 프록시, 배포, 메시징, 검색, Spark, 모니터링 |
| [scripts/](../scripts/) | 전체 검사(`verify.py`), 팀 공용 스킬 검사(`verify_team_skills.py`), 레이크 테이블 검사(`verify_lake_tables.py`), 릴리스·미디어 도구 |
| [.github/workflows/](../.github/workflows/) | GitHub Actions 검사(`ci.yml`), 배포 라벨 검사(`deploy-labels.yml`), 릴리스(`release.yml`) |
| [docs/](README.md) · [meetings/](../meetings/) | 기획·규칙·기능 문서와 일별 회의록 |
| [CONTRIBUTING.md](../CONTRIBUTING.md) · [AGENTS.md](../AGENTS.md) · [.agents/skills/](../.agents/skills/) | 기여 절차, AI 도구와 팀의 공통 작업 지침, 공용 스킬 8종 |

`.gitkeep`만 있는 폴더는 향후 사용할 경로입니다. 구현 위치는 아래 표에서 확인하세요.

## 배포 프로젝트

| 앱과 실행 방법 | 프론트엔드 | 백엔드 | 주요 기능 |
| --- | --- | --- | --- |
| [SNS](../services/sns/README.md) | [services/sns/frontend/](../services/sns/frontend/) | [services/sns/backend/](../services/sns/backend/) | 가입·프로필·피드·게시물·검색·채팅·광고 노출 |
| [관리자](../services/admin/README.md) | [services/admin/frontend/](../services/admin/frontend/) | [services/admin/backend/](../services/admin/backend/) | 관제·신고 처리·통계·전체 광고 관리 API |
| [광고주](../services/advertiser/README.md) | [services/advertiser/frontend/](../services/advertiser/frontend/) | [services/advertiser/backend/](../services/advertiser/backend/) | 로그인·본인 캠페인 조회와 편집·심사 요청·성과 보고서·과금 내역 |

각 앱은 같은 출처에서 Vue 화면과 `/api`를 제공합니다. 앱별로 빌드할 수 있으며, [Jenkins 배포 스크립트](../infra/jenkins/README.md)는 프론트엔드 3개 또는 백엔드 3개를 한 묶음으로 설치하고 전환합니다. 앱별 독립 배포와 롤백은 향후 분리할 때의 목표입니다.

- **프론트엔드** · 각 `frontend/`에 Vue 소스와 별도의 npm 잠금 파일이 있습니다. 화면은 `src/views/`에 있습니다. API 호출은 SNS와 관리자 앱의 `src/api/`, 광고주 앱의 `src/api.js`에서 확인하세요. SNS 앱은 공통 상태를 `src/stores/`에서 관리합니다.
- **백엔드** · 각 `backend/`에 FastAPI 앱, 인증, ORM, 설정, Python 의존성, Dockerfile이 있습니다. HTTP 진입점은 `uvicorn main:app`입니다. 라우터 등록은 `tmi_<서비스>/main.py`, 기능 구현은 `tmi_<서비스>/modules/`에서 확인하세요.
- **데이터베이스** · 세 앱이 MariaDB의 회원·세션과 업무 테이블을 공유합니다. [신규 설치](../database/schema/README.md)는 `database/schema/`에서, 기존 DB 변경은 [database/migrations/](../database/migrations/)의 단일 번호 이력으로 관리합니다.
- **테스트** · 앱별 프론트엔드의 `tests/unit/`에서 단위 테스트를 관리합니다. [교차 서비스 테스트](../tests/backend/)는 각 FastAPI 앱을 별도 클라이언트로 호출합니다.

## 데이터·인프라

### 데이터 계약과 처리

| 경로 | 구현과 기준 문서 |
| --- | --- |
| [contracts/events/](../contracts/events/) | 데이터·통계 영역의 이벤트별 JSON 스키마와 예시. 공통 필드는 v1부터 관리 |
| [contracts/lake/tables.json](../contracts/lake/tables.json) | 테이블별 행 단위, 키, 생성 작업, 구현 상태 |
| [data-pipelines/ingestion/](../data-pipelines/ingestion/) | [Outbox 발행기](../data-pipelines/ingestion/kafka/README.md), [MongoDB 컨슈머](../data-pipelines/ingestion/mongodb/README.md), [검색 트렌드 수집](../data-pipelines/ingestion/trends/README.md), 이전 Elasticsearch 동기화 도구 |
| [data-pipelines/transforms/](../data-pipelines/transforms/README.md) | Spark 스트리밍·배치, 도배 탐지, HDFS 저장, 품질 검사, 시간별·일별·주별 집계 |
| `data-pipelines/detection/` · `data-pipelines/reconciliation/` | 예약 경로. 도배 탐지는 [abuse_watch.py](../data-pipelines/transforms/abuse_watch.py), DB 대조는 [lake_daily.py](../data-pipelines/transforms/lake_daily.py)의 품질 검사에서 수행 |
| [data-pipelines/workflows/](../data-pipelines/workflows/README.md) | 집계 결과가 비거나 DB와 다를 때 원인 확인과 재처리 절차 |

### 실행 환경과 배포

| 경로 | 역할 |
| --- | --- |
| [infra/local/](../infra/local/README.md) | 세 앱과 MariaDB를 함께 실행하는 Docker Compose 환경 |
| [infra/haproxy/](../infra/haproxy/README.md) · [infra/nginx/](../infra/nginx/README.md) | 안전·운영 영역의 HAProxy 라우팅, Nginx 가상 호스트와 미디어 설정 사본 |
| [infra/jenkins/](../infra/jenkins/README.md) | Jenkins 작업이 호출하는 설치·패키징·전환 스크립트와 배포 절차. 작업 정의와 대상 서버 주소는 Jenkins에서 확인 |
| [infra/systemd/](../infra/systemd/) | Outbox 발행기, MongoDB 컨슈머, Logstash, Spark 등의 서비스 유닛과 타이머. 앱 배포에 쓰는 `sns-fastapi` 원본 유닛은 대상 서버에서 관리 |
| [infra/kafka/](../infra/kafka/README.md) · [infra/debezium/](../infra/debezium/README.md) | Kafka 토픽·권한 스크립트와 MariaDB Outbox 변경 이벤트 발행 설정 |
| [infra/elasticsearch/](../infra/elasticsearch/README.md) · [infra/logstash/](../infra/logstash/README.md) | 검색 색인 설정·전환 방법과 Kafka에서 Elasticsearch로 게시물 변경을 반영하는 파이프라인 |
| [infra/spark/](../infra/spark/README.md) | Gateway VM 준비, YARN 실행 환경, Spark 작업 설치와 점검 |
| [infra/monitoring/](../infra/monitoring/README.md) | Prometheus·Loki·Alloy 설정, Grafana 대시보드 JSON과 경보 규칙 |

서버 설정 사본에서 비밀값을 제거한 뒤 저장소에 추가하세요. 실제 서버를 변경할 때는 [공통 작업 지침 9절](../AGENTS.md#9-인프라-및-실행-규칙)을 따르세요.

## 문서

[문서 홈](README.md)에서 작업에 맞는 안내를 찾을 수 있습니다. 문서를 추가하거나 갱신할 때는 [문체와 표기 기준](style-guide.md)을 참고하세요.

| 위치 | 주요 문서 |
| --- | --- |
| `docs/` | [개발·Git·PR·라벨·배포 규칙](development-guide.md), [폴더 구조](project-structure.md), [팀 공용 스킬 예시](team-skills.md), [게시물 작성·수정·삭제](post-create.md) |
| [adr/](adr/README.md) | 아키텍처 결정 목록과 [MongoDB 적재에 Python 컨슈머를 유지한 이유](adr/0001-keep-python-mongodb-consumers.md) |
| [data/](data/) | [메타데이터](data/metadata.md), [테이블 중복 방지](data/table-rules.md), [Hive 버전과 설치 계획](data/hive.md), [Gold·AI-ready 데이터 사전 초안](data/gold-dictionary.md) |
| [design/](design/) | [ERD](design/erd.md), API 명세 초안([공통](design/api-spec.md)·[사용자](design/api-spec-user.md)·[관리자](design/api-spec-admin.md)), [SNS 백엔드 기능 분할 초안](design/sns-backend-features.md), [검색 성능·부하 시험 계획](design/search-performance-plan.md), [추천 알고리즘 참고 기록](design/recommendation-reference.md) |
| `design/`의 작성자 분석 | [주간 성장 파이프라인 설계](design/creator-growth-pipeline.md), [1단계 측정](design/creator-growth-phase1-record.md), [2단계 원천 확인](design/creator-growth-phase2-record.md), [3단계 반응 집계](design/creator-growth-phase3-record.md), [4단계 주간 Gold](design/creator-growth-phase4-record.md) |
| [handoff/](handoff/) | [사진 업로드 백엔드 인수인계](handoff/backend-media.md), [Debezium 전환 절차](handoff/debezium-outbox-cutover.md) |
| [planning/](planning/) | [기준 기획서](planning/tmi-service-spec.md), [검토 결과](planning/tmi-spec-review.md), [예시 대시보드](planning/sns-trend-demo.html), [데이터 요청서 6개](planning/data-requests/) |
| [team/](team/) | [서비스 분담](team/service-roles.md), [팀 추가 가이드라인](team/guideline.md) |
