# 프로젝트 폴더 구조

TMI 5개 서비스(계정·관계, 콘텐츠, 탐색·소통, 데이터·통계, 안전·운영) 기준으로 폴더를 나눴다. 서비스별 소유 경로와 공용 파일 조정은 [서비스 분담](team/service-roles.md)을 따른다. `.gitkeep`만 있는 폴더는 자리를 미리 만든 것이며, 그 기능이 구현됐다는 뜻이 아니다.

## 저장소 최상위

```text
.
├── AGENTS.md              # AI 도구·팀 공통 작업 지침
├── .agents/skills/        # 팀 공용 스킬 8종
├── .github/workflows/     # GitHub Actions CI (ci.yml)
├── services/              # sns, admin, advertiser의 Vue·FastAPI 프로젝트
├── tests/backend/         # 서비스별 API와 교차 서비스·데이터 파이프라인 회귀 검증
├── database/              # 신규 설치 및 마이그레이션 SQL
├── contracts/events/      # 서비스 간 이벤트 스키마
├── contracts/lake/        # 데이터 레이크의 표 목록(tables.json)
├── data-pipelines/        # Kafka·Spark 수집·집계·탐지
├── simulation/            # 가상 페르소나·가상 사용자 실행기·부하 테스트 도구(서비스 배포 대상 아님)
├── infra/                 # 서버·프록시·배포·모니터링 설정(비밀값 제외)
├── docs/                  # 기획·팀 규칙·기능 문서
├── meetings/              # 데일리 회의록
└── scripts/               # 검증 스크립트(verify.py, verify_team_skills.py, verify_lake_tables.py)
```

## 배포 프로젝트

각 프로젝트는 같은 출처에서 Vue 화면과 `/api`를 제공한다. 프로젝트 간 배포와 롤백을 독립적으로 수행한다.

| 프로젝트 | 프론트엔드 | 백엔드 | 기능 |
| --- | --- | --- | --- |
| SNS | `services/sns/frontend/` | `services/sns/backend/` | 가입·프로필·피드·게시물·검색·채팅·광고 노출 |
| 관리자 | `services/admin/frontend/` | `services/admin/backend/` | 관제 화면·신고 처리·통계·전체 광고 관리 API |
| 광고주 | `services/advertiser/frontend/` | `services/advertiser/backend/` | 광고주 로그인·본인 캠페인 조회 |

각 `frontend/`에는 Vue 소스와 독립적인 npm 잠금 파일이 있다. 각 `backend/`는 자체 FastAPI 앱, 인증, ORM, 환경 설정, Python 의존성, Dockerfile을 가진다. `uvicorn main:app`이 해당 서비스의 HTTP 진입점이다. 노출 경로는 `tmi_<서비스>/main.py`에서 등록한다. 세 앱은 같은 MariaDB의 회원·세션과 업무 테이블을 사용한다. 교차 서비스 테스트는 `tests/backend/`에서 실제 앱을 별도 클라이언트로 호출한다.

`database/schema/`와 `database/migrations/`는 공유 MariaDB의 설치 SQL과 단일 마이그레이션 이력을 관리한다.

## 데이터·인프라

```text
contracts/events/           # [데이터·통계] 이벤트 JSON 스키마(공통 필드 v1부터)
data-pipelines/
├── ingestion/              # Outbox 발행기, 수집기 → Kafka
├── transforms/             # Spark 스트리밍·배치, 도배 탐지, HDFS 저장과 품질 검사, 하루 단위 집계
├── detection/              # 비어 있음. 도배 탐지는 transforms/abuse_watch.py
├── reconciliation/         # 비어 있음. DB와의 대조는 transforms/lake_daily.py의 품질 검사
└── workflows/              # 재처리와 원인 찾기 안내
infra/
├── local/                  # 로컬 개발 환경
├── haproxy/                # [안전·운영] HAProxy 설정 사본
├── nginx/                  # Nginx 설정 사본
├── jenkins/                # Jenkins Job·파이프라인 정의 사본, 배포 절차
├── systemd/                # sns-fastapi 등 서비스 유닛
├── kafka/                  # Kafka 토픽·권한 스크립트
├── elasticsearch/          # 검색 색인 설정과 전환 방법
├── logstash/               # Kafka → Elasticsearch 색인 파이프라인
├── spark/                  # Spark VM 준비와 실행 환경
└── monitoring/             # Prometheus·Loki·Alloy 설정, Grafana 대시보드 JSON·경보 규칙
```

인프라 폴더에는 실제 서버 설정의 **비밀값을 제거한 사본**만 둔다. 실제 서버 변경은 AGENTS.md 9절의 승인 규칙을 따른다.

## 문서

```text
docs/
├── development-guide.md    # 설치·Git·PR·라벨·배포 공통 규칙
├── project-structure.md    # 이 문서
├── team-skills.md          # 팀 공용 스킬 사용 예시
├── adr/                    # 아키텍처 결정 기록(README.md 색인, 0001: MongoDB 적재 Python 컨슈머 유지)
├── post-create.md          # 게시글 작성·수정·삭제 API 사용법
├── data/                   # 데이터 레이크의 메타데이터 규칙(metadata.md), 표가 겹치지 않게 하는 규칙(table-rules.md), Hive 버전과 설치 계획(hive.md), 골드·AI-ready 데이터 사전(gold-dictionary.md) 초안
├── design/                 # ERD(erd.md)·API 명세서(api-spec.md 공통, api-spec-user.md 사용자, api-spec-admin.md 관리자)·SNS 백엔드 기능 분할(sns-backend-features.md) 초안, 검색 성능·부하 테스트 계획(search-performance-plan.md), 추천 알고리즘 참고 기록(recommendation-reference.md), 작성자 주간 성장 파이프라인 설계와 Phase 1 측정·Phase 2 원천 확인 기록(creator-growth-pipeline.md, creator-growth-phase1-record.md, creator-growth-phase2-record.md)
├── handoff/                # 담당 서비스에 넘길 후속 작업(backend-media.md: 사진 업로드 백엔드, debezium-outbox-cutover.md: Debezium 전환 런북)
├── planning/               # 기획서(tmi-service-spec.md가 기준), 검토 결과, 예시 대시보드, 데이터 요청서 6개(data-requests/)
└── team/                   # 서비스 분담, 팀 추가 가이드라인
```
