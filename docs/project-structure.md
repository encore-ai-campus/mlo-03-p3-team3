# 프로젝트 폴더 구조

TMI 5개 서비스(계정·관계, 콘텐츠, 탐색·소통, 데이터·통계, 안전·운영) 기준으로 폴더를 나눴다. 서비스별 소유 경로와 공용 파일 조정은 [서비스 분담](team/service-roles.md)을 따른다. `.gitkeep`만 있는 폴더는 자리를 미리 만든 것이며, 그 기능이 구현됐다는 뜻이 아니다.

## 저장소 최상위

```text
.
├── AGENTS.md              # AI 도구·팀 공통 작업 지침
├── .agents/skills/        # 팀 공용 스킬 8종
├── .github/workflows/     # GitHub Actions CI (ci.yml)
├── services/              # sns, admin, advertiser의 Vue·FastAPI 프로젝트
├── packages/tmi_backend/  # 공용 FastAPI 코드와 통합 테스트
├── database/              # 신규 설치 및 마이그레이션 SQL
├── contracts/events/      # 서비스 간 이벤트 스키마
├── data-pipelines/        # Kafka·Spark 수집·집계·탐지
├── simulation/            # 가상 페르소나 생성·부하 테스트 도구(배포 대상 아님)
├── infra/                 # 서버·프록시·배포·모니터링 설정(비밀값 제외)
├── docs/                  # 기획·팀 규칙·기능 문서
├── meetings/              # 데일리 회의록
└── scripts/               # 검증 스크립트(verify.py, verify_team_skills.py)
```

## 배포 프로젝트

각 프로젝트는 같은 출처에서 Vue 화면과 `/api`를 제공한다. 프로젝트 간 배포와 롤백을 독립적으로 수행한다.

| 프로젝트 | 프론트엔드 | 백엔드 | 기능 |
| --- | --- | --- | --- |
| SNS | `services/sns/frontend/` | `services/sns/backend/` | 가입·프로필·피드·게시물·검색·채팅·광고 노출 |
| 관리자 | `services/admin/frontend/` | `services/admin/backend/` | 관제 화면·신고 처리·통계·전체 광고 관리 API |
| 광고주 | `services/advertiser/frontend/` | `services/advertiser/backend/` | 광고주 로그인·본인 캠페인 조회 |

각 `frontend/`에는 Vue 소스와 독립적인 npm 잠금 파일이 있다. 각 `backend/`의 `main.py`가 해당 FastAPI 프로세스의 진입점이다. 세 백엔드는 기존 ORM·비즈니스 로직·인증을 설치 가능한 `packages/tmi_backend/` 패키지에서 재사용한다. API 노출 범위는 이 패키지의 `app/factory.py`에서 지정한다. 모듈 테스트도 이 패키지에 둔다.

`database/schema/`와 `database/migrations/`는 공유 MariaDB의 설치 SQL과 단일 마이그레이션 이력을 관리한다.

## 데이터·인프라

```text
contracts/events/           # [데이터·통계] 이벤트 JSON 스키마(공통 필드 v1부터)
data-pipelines/
├── ingestion/              # Outbox 발행기, 수집기 → Kafka
├── transforms/             # Spark Structured Streaming 집계
├── detection/              # 이상 행동 규칙(N01~N08)과 정책 설정
├── reconciliation/         # SQL 기준값과 스트리밍 결과 대조
└── workflows/              # 재처리·보정 작업
infra/
├── local/                  # 로컬 개발 환경
├── haproxy/                # [안전·운영] HAProxy 설정 사본
├── nginx/                  # Nginx 설정 사본
├── jenkins/                # Jenkins Job·파이프라인 정의 사본, 배포 절차
├── systemd/                # sns-fastapi 등 서비스 유닛
└── monitoring/             # Prometheus·Loki·Alloy 설정, Grafana 대시보드 JSON·경보 규칙
```

인프라 폴더에는 실제 서버 설정의 **비밀값을 제거한 사본**만 둔다. 실제 서버 변경은 AGENTS.md 9절의 승인 규칙을 따른다.

## 문서

```text
docs/
├── development-guide.md    # 설치·Git·PR·라벨·배포 공통 규칙
├── project-structure.md    # 이 문서
├── team-skills.md          # 팀 공용 스킬 사용 예시
├── post-create.md          # 게시글 작성·수정·삭제 API 사용법
├── design/                 # ERD(erd.md)·API 명세서(api-spec.md 공통, api-spec-user.md 사용자, api-spec-admin.md 관리자)·SNS 백엔드 기능 분할(sns-backend-features.md) 초안, 검색 성능·부하 테스트 계획(search-performance-plan.md), 추천 알고리즘 참고 기록(recommendation-reference.md)
├── handoff/                # 담당 서비스에 넘길 후속 작업(backend-media.md: 사진 업로드 백엔드)
├── planning/               # 기획서(tmi-service-spec.md가 기준), 검토 결과, 예시 대시보드
└── team/                   # 서비스 분담, 팀 추가 가이드라인
```
