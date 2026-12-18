# Mlo-03-p3-team3

## TMI · 클린 SNS와 통합 관제 시스템

- **설명** 사용자 행동·콘텐츠 데이터로 유해 콘텐츠와 비정상 활동을 감지하고, 운영자가 서비스·안전 운영은 관리자 페이지에서, 시스템 상태는 Grafana에서 관제하는 SNS ([기획서](docs/planning/tmi-service-spec.md))
- **서비스 주소** [www.asoi.kro.kr](https://www.asoi.kro.kr)
- **팀명** tmi (12월 18일 회의 결정)

## 현재 진행 상태 (2026-12-18 기준)

| 영역 | 상태 | 내용 |
| --- | --- | --- |
| 인프라 | ✅ 완료  | HAProxy 1대, Nginx 2대, FastAPI 2대, MariaDB 1대 구성 및 SSL 설정. [브라우저에서 FastAPI로 직접 접속하는 설계 채택](#2-1-전체-아키텍처) |
| Backend | 🚧 진행 중 | 5개 서비스 모듈 구조, `GET /api/health`, 게시글 `POST /api/posts`·`PATCH·DELETE /api/posts/{id}` 구현 |
| Frontend | 🚧 진행 중 | Vue 3 패키지 구조 설정, 홈(`/`) 화면 구현 |
| Database | ⏳ 예정 | 테이블·제약 조건·인덱스·초기 데이터 SQL 파일 자리만 생성 |
| Pipeline | ⏳ 예정 | 데이터 수집·가공 자동화 |
| 협업 | ✅ 완료 | Git 컨벤션, 회의록 템플릿, GitHub → Discord 알림, 팀 공용 스킬 8종 |
| CI/CD | 🚧 진행 중 | GitHub Actions CI(ruff·pytest·ESLint·Vitest·build), Jenkins Blue/Green 배포 |

# 목차

- 개요
  - 1-1 프로젝트 배경과 목표
  - 1-2 주요 기능
  - 1-3 팀 구성과 역할
  - 1-4 사용한 데이터와 출처
- 설계와 구현
  - 2-1 전체 아키텍처
  - 2-2 기술 스택과 선택 이유
  - 2-3 저장소 구성
  - 2-4 데이터 수집과 파이프라인
  - 2-5 데이터 저장 구조와 ERD
  - 2-6 화면 구성
- 안정성 검증
  - 3-1 지연 이벤트 처리
  - 3-2 장애 복구
  - 3-3 성능과 처리량
- 실행 방법
- 협업 규칙
- 마무리
- 문서 모음

## 개요

### 1-1 프로젝트 배경과 목표

### 1-2 주요 기능

사용자 SNS(계정·피드·게시글·검색·차단·신고), 관리자 페이지(서비스 통계·검색 트렌드·신고·이상 행동 관제), 시스템 모니터링(Prometheus·Loki·Alloy·Grafana). 상세는 [TMI 기획서](docs/planning/tmi-service-spec.md) 3·4장.

### 1-3 팀 구성과 역할

| 이름 | 담당 역할 |
| --- | --- |
| 노진산|  |
| 목원준|  |
| 이하영|  |
| 오정민|  |
| 진세은|  |

### 1-4 사용한 데이터와 출처

## 설계와 구현

### 2-1 전체 아키텍처

<img width="1674" height="884" alt="image" src="https://github.com/user-attachments/assets/f84b1243-1ae1-4333-ba69-9b9b50212a7e" />


12월 17일 회의에서 채택한 직접 API 접속 설계입니다. HAProxy는 Vue 정적 파일 요청을 Nginx 2대로 분산합니다. 브라우저에서 실행되는 Vue 앱은 각 Nginx에 대응하는 FastAPI로 HTTP와 WebSocket 요청을 보냅니다. FastAPI 2대는 MariaDB 한 대를 공유합니다.

현재 저장소의 Vue 코드는 같은 출처의 `/api` 상대 경로를 사용합니다. 직접 접속 구성을 적용할 때는 API 주소, HTTP CORS 허용 출처, WebSocket 연결의 Origin 검증을 함께 설정해야 합니다.

아키텍처 선정 기록과 상세 흐름도는 [12월 17일 회의록](meetings/2026-12-17.md#안건-2-시스템-아키텍처-선정)을 참고하세요.

### 2-2 기술 스택과 선택 이유

### 2-3 저장소 구성

[프로젝트 폴더 구조](docs/project-structure.md)와 [서비스 분담](docs/team/service-roles.md)을 참고하세요.

### 2-4 데이터 수집과 파이프라인

### 2-5 데이터 저장 구조와 ERD

### 2-6 화면 구성

## 안정성 검증

### 3-1 지연 이벤트 처리

### 3-2 장애 복구

### 3-3 성능과 처리량

## 실행 방법

설치·실행과 검사(`python scripts/verify.py`)는 [공통 개발 규칙](docs/development-guide.md)을 참고하세요.

## 협업 규칙

[AGENTS.md](AGENTS.md), [공통 개발 규칙](docs/development-guide.md), [팀 추가 가이드라인](docs/team/guideline.md), [팀 공용 스킬](docs/team-skills.md)

## 마무리

## 문서 모음

| 문서 | 내용 |
| --- | --- |
| [TMI 기획서](docs/planning/tmi-service-spec.md) | 기준 기획서(v0.6) |
| [채용 공고 기반 추가 요구사항](docs/planning/job-market-requirements.md) | 데이터 엔지니어링·광고·빅데이터 분석·트렌드 분석 공고 조사와 구현 순서 |
| [ERD 초안](docs/design/erd.md) | MariaDB 테이블·관계 설계(초안) |
| [API 명세서: 공통 규칙](docs/design/api-spec.md) | 인증·커서·오류·빈도 제한 등 모든 API가 따르는 규칙(초안) |
| [사용자 서비스 API](docs/design/api-spec-user.md) | 회원용 SNS 엔드포인트 요청·응답 계약(초안) |
| [관리자 프로토타입](docs/admin-prototype.md) | 개인별 Compose 실행, 시연 계정 생성, 권한 및 검증 방법 |
| [관리자 API](docs/design/api-spec-admin.md) | `/api/admin/*` 전체 설계 초안 |
| [SNS 백엔드 기능 분할](docs/design/sns-backend-features.md) | ERD 기준 기능 ID·마이그레이션 순서·개발 묶음(초안) |
| [v0.3 검토와 CI 결정](docs/planning/tmi-spec-review.md) | 기획 검토, CI·린트·테스트 도구 선택 근거 |
| [서비스 분담](docs/team/service-roles.md) | 5개 서비스 소유 경로와 단계별 작업 |
| [팀 추가 가이드라인](docs/team/guideline.md) | API·DB·테스트·배포 규칙 |
| [게시글 API](docs/post-create.md) | 게시글 작성·수정·삭제 사용법 |
