# 프로젝트 폴더 구조

TMI 5개 서비스(계정·관계, 콘텐츠, 탐색·소통, 데이터·통계, 안전·운영) 기준으로 폴더를 나눴다. 서비스별 소유 경로와 공용 파일 조정은 [서비스 분담](team/service-roles.md)을 따른다. `.gitkeep`만 있는 폴더는 자리를 미리 만든 것이며, 그 기능이 구현됐다는 뜻이 아니다.

## 저장소 최상위

```text
.
├── AGENTS.md              # AI 도구·팀 공통 작업 지침
├── .agents/skills/        # 팀 공용 스킬 8종
├── .github/workflows/     # GitHub Actions CI (ci.yml)
├── backend/               # FastAPI API
├── frontend/              # Vue 사용자 웹 + 통합 관제 웹(/admin)
├── contracts/events/      # 서비스 간 이벤트 스키마
├── data-pipelines/        # Kafka·Spark 수집·집계·탐지
├── simulation/            # 가상 페르소나 생성·부하 테스트 도구(배포 대상 아님)
├── infra/                 # 서버·프록시·배포·모니터링 설정(비밀값 제외)
├── docs/                  # 기획·팀 규칙·기능 문서
├── meetings/              # 데일리 회의록
└── scripts/               # 검증 스크립트(verify.py, verify_team_skills.py)
```

## 백엔드

```text
backend/
├── pyproject.toml          # ruff·pytest 설정
├── requirements.txt        # 서버 배포 의존성(Jenkins 설치 대상)
├── requirements-dev.txt    # 개발·CI 도구(ruff 등)
├── app/
│   ├── main.py             # FastAPI 시작점, 라우터 등록, /api/health
│   ├── core/               # 공통 설정
│   ├── db/                 # MariaDB 연결과 세션
│   └── modules/
│       ├── accounts/       # [계정·관계] 가입·로그인·세션·프로필·역할
│       ├── social/         # [계정·관계] 팔로우·차단
│       ├── posts/          # [콘텐츠] 게시물·댓글·좋아요·해시태그 (구현: 작성·수정·삭제)
│       ├── media/          # [콘텐츠] 이미지·동영상 업로드
│       ├── feed/           # [탐색·소통] 최신·팔로잉 피드
│       ├── search/         # [탐색·소통] 통합 검색·검색어 사전
│       ├── notifications/  # [탐색·소통] 알림(P1)
│       ├── chat/           # [탐색·소통] 채팅·WebSocket(P1)
│       ├── events/         # [데이터·통계] Outbox·이벤트 수집 API
│       ├── analytics/      # [데이터·통계] 통계 조회 API
│       ├── moderation/     # [안전·운영] 신고·탐지 사건·조치·이의제기
│       └── admin/          # [안전·운영] 회원 관리·권한·감사·시스템 상태
├── schema/                 # 신규 설치 및 검증 SQL
├── migrations/             # 최초 설치 이후 승인된 변경 SQL을 번호순으로 관리
└── tests/
    ├── conftest.py         # 공용 픽스처(SQLite 메모리 DB)
    └── posts/              # 모듈별 테스트: tests/<모듈>/test_*.py
```

모듈 안 파일 역할은 AGENTS.md 4절을 따른다: `router.py`(HTTP), `schemas.py`(검증), `service.py`(로직), `models.py`(ORM), 커지면 `repository.py`.

## 프론트엔드

```text
frontend/
├── eslint.config.js        # ESLint(Vue essential + v-html 금지)
├── vite.config.js
├── src/
│   ├── main.js, App.vue
│   ├── api/                # 백엔드 호출(기능별 파일)
│   ├── router/             # [계정·관계] URL과 화면 연결
│   ├── stores/             # [계정·관계] 로그인 상태 등 공유 상태
│   ├── layouts/            # [계정·관계] 사용자·관제 레이아웃
│   ├── components/
│   │   ├── common/         # 두 화면 이상에서 쓰는 UI
│   │   └── admin/          # 관제 차트·표
│   ├── composables/        # 재사용 Vue 로직
│   ├── assets/
│   └── views/
│       ├── auth/           # [계정·관계] 가입·로그인
│       ├── profile/        # [계정·관계] 프로필·설정
│       ├── feed/           # [탐색·소통] 홈 피드
│       ├── search/         # [탐색·소통] 검색·무결과
│       ├── posts/          # [콘텐츠] 작성·상세 (PostCreateView.vue)
│       ├── safety/         # [안전·운영] 안전 센터(내 신고·차단·이의제기)
│       ├── system/         # [안전·운영] 배포 연결 확인 (DeployHomeView.vue)
│       └── admin/          # [안전·운영·데이터·통계] 통합 관제
└── tests/unit/             # Vitest 단위 테스트
```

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
