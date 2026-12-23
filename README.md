# TMI · 클린 SNS와 운영 대시보드

TMI는 사용자가 글과 메시지를 주고받고, 운영자가 신고 접수부터 조치와 이의제기까지 추적할 수 있는 SNS입니다. 분석 담당자는 회원 활동, 콘텐츠, 검색어, 재방문 통계를 확인합니다.

[서비스](https://asoi.kro.kr/) · [FastAPI 문서](https://asoi.kro.kr/docs) · [릴리스](https://github.com/encore-ai-campus/mlo-03-p3-team3/releases) · [로컬 실행](infra/local/README.md) · [ERD](docs/design/erd.md)

> [v0.14.0](https://github.com/encore-ai-campus/mlo-03-p3-team3/releases/tag/v0.14.0) 기준 · 2026-12-23
> v0.10.0부터 댓글 답글, 사람 태그, 채팅 답장을 추가했고, 요청이 몰릴 때 멈추거나 실패하던 문제를 고쳤습니다. 버전별 변경은 [릴리스](https://github.com/encore-ai-campus/mlo-03-p3-team3/releases)에서 확인합니다.

## 주요 기능

| 영역 | 사용자가 할 수 있는 일 | 구현 위치 |
| --- | --- | --- |
| 계정·관계 | 회원가입, 세션 로그인, 프로필과 프로필 사진 편집, 팔로우·차단 | [계정](backend/app/modules/accounts) · [관계](backend/app/modules/social) |
| 콘텐츠 | 글 작성·수정·삭제, 사진 첨부(최대 4장), 사진·영상 보기, 댓글과 답글, `@아이디` 태그, 좋아요, 해시태그, 북마크 | [게시물](backend/app/modules/posts) · [미디어](backend/app/modules/media) |
| 탐색 | 추천·최신·팔로잉 피드, 게시물·사용자·태그 검색, 최신순·인기순 정렬 | [피드](backend/app/modules/feed) · [검색](backend/app/modules/search) |
| 소통 | 1:1·그룹 실시간 채팅, 사진·MP4 첨부, 스티커, 답장, 공감, 메시지 수정·삭제, 알림 | [채팅](backend/app/modules/chat) · [알림](backend/app/modules/notifications) |
| 안전·운영 | 사용자는 신고와 이의제기를 제출하고 운영자는 검토·조치 기록을 확인 | [안전 관제](docs/admin-safety.md) · [관리자 화면](frontend/src/views/admin) |
| 데이터·통계 | 회원·콘텐츠·검색·리텐션 통계 조회, 집계 시각과 지연 확인 | [분석 API](backend/app/modules/analytics) |

관리자 화면은 `/admin`에서 공용 로그인 세션을 사용합니다. `GET /api/admin/access`가 역할별 메뉴를 반환하며, 각 API도 권한을 확인합니다. [관리자 역할과 로컬 시연 방법](docs/admin-prototype.md)

## 서비스 구조

```mermaid
flowchart TD
    B["브라우저"] -->|HTTPS · WSS| H["HAProxy"]
    H -->|화면과 정적 파일| N["Nginx · Vue 3"]
    H -->|API와 채팅 연결| F["FastAPI · Uvicorn"]
    N -->|게시물·프로필 사진| S[("사진 저장소 · NFS")]
    F -->|사진 저장| S
    F -->|업무 데이터와 이벤트 기록| D[("MariaDB · tmi")]
    F -->|집계 조회| A[("MariaDB · tmi_analytics")]
    F -.->|선택 · 게시물 검색| E[("Elasticsearch")]
```

브라우저는 Vue 화면과 같은 출처의 `/api` 경로로 요청합니다. HAProxy는 `/api/`, `/docs`, `/redoc`, `/openapi.json`을 FastAPI로 보내고 나머지는 Nginx로 보냅니다. 프론트엔드와 백엔드는 각각 Blue와 Green 두 대를 두며, 서비스별로 활성 서버를 독립적으로 전환합니다.

사진은 FastAPI가 WebP로 바꿔 공용 저장소에 두고, Nginx가 `/media/` 경로로 제공합니다. 게시물 검색의 기본값은 MariaDB이고 `SEARCH_BACKEND=elasticsearch`로 바꿀 수 있습니다. 운영은 Elasticsearch를 씁니다. [Elasticsearch 색인과 전환 방법](infra/elasticsearch/README.md)

### 게시물 한 건이 저장되는 과정

1. `POST /api/posts` 요청이 오면 [라우터](backend/app/modules/posts/router.py)가 로그인한 작성자와 입력을 확인합니다.
2. [게시물 서비스](backend/app/modules/posts/service.py)가 게시물 ID를 발급받고 본문과 입력 태그를 정리해 연결합니다.
3. [공통 이벤트 기록 함수](backend/app/common/outbox.py)가 `post.created`를 `event_outbox`에 추가합니다. 게시물·태그·이벤트를 한 트랜잭션에서 커밋해 일부만 저장되는 상황을 방지합니다.
4. 관리자 통계는 [분석 저장소](backend/app/modules/analytics/repository.py)를 통해 집계 테이블을 조회합니다. `GET /api/admin/freshness`에서 집계 지연을 확인할 수 있습니다.

[신규 설치 SQL](backend/schema/install.sql)은 업무 DB `tmi`에 42개, 분석 DB `tmi_analytics`에 18개 테이블을 만듭니다. [설치·검증 안내](backend/schema/README.md)에서 테이블 수와 제약 조건을 확인할 수 있습니다.

**구현 범위** · 현재 저장소에는 이벤트 기록과 집계 조회, 기존 게시물을 Elasticsearch로 옮기는 [일괄 색인](data-pipelines/ingestion/elasticsearch) 코드가 있습니다. Elasticsearch에 변경분을 자동으로 반영하는 기능은 아직 없습니다. Spark 집계 작업은 [데이터 파이프라인](data-pipelines)에 구현할 예정입니다. [Grafana 대시보드](infra/monitoring/README.md)는 가져오기용 초안이며, A/B 실험은 [기획서](docs/planning/tmi-service-spec.md)의 확장 항목입니다.

**만들었지만 운영에서 꺼 둔 기능**

| 기능 | 지금 상태 | 켜는 조건 |
| --- | --- | --- |
| [행동 이벤트](docs/design/behavior-events.md): 게시물 체류 시간, 동영상 시청 | 측정과 수집 API 완료 | Kafka 연결 |
| [Kafka 전송](docs/design/kafka-event-spec.md) | 행동 이벤트를 보내는 코드 완료. 게시글·댓글·채팅 발행기는 [#243](https://github.com/encore-ai-campus/mlo-03-p3-team3/issues/243)에서 진행 | Kafka 주소 설정 |
| [가상 예산 광고](docs/design/api-spec-user.md) | 등록·심사·노출·성과 리포트 API와 측정 완료. 광고 카드 화면은 아직 없음 | 화면과 서명 키 |

## 로컬에서 실행하기

Docker Desktop 또는 Docker Engine과 Compose 2.23.1 이상이 필요합니다. 저장소 루트에서 시작합니다.

```bash
cd infra/local
cp -n .env.example .env
```

PowerShell에서는 `if (!(Test-Path .env)) { Copy-Item .env.example .env }`를 사용합니다. 처음 만든 `.env`에 `DB_PASSWORD`와 `DB_ROOT_PASSWORD`를 서로 다른 임의의 영문·숫자 조합으로 설정합니다. 기존 설정과 데이터 볼륨은 유지합니다.

```bash
docker compose up -d
docker compose ps
```

| 확인할 곳 | 기본 주소 | 기대 결과 |
| --- | --- | --- |
| 사용자 화면 | [localhost:15173](http://localhost:15173/) | Vue 화면 표시 |
| API 명세 | [localhost:18000/docs](http://localhost:18000/docs) | FastAPI 대화형 문서 |
| 앱 응답 | [GET /api/health](http://localhost:15173/api/health) | `200`과 서버 이름 |
| DB 연동 | [GET /api/feed](http://localhost:15173/api/feed) | 데이터가 없어도 `200` |

설치 SQL은 빈 DB 볼륨의 최초 기동 시 실행됩니다. 기존 DB에 신규 설치 SQL을 재실행하지 마세요. 종료할 때는 `infra/local`에서 `docker compose down`을 사용하면 데이터 볼륨이 유지됩니다. [환경 설정과 문제 해결](infra/local/README.md)

## 연결 상태 확인

`/api/health`는 앱이 응답하는지만 확인합니다. 배포 후에는 DB를 조회하는 피드와 인증이 필요한 API도 함께 확인합니다.

| 확인 결과 | 의미 |
| --- | --- |
| `/api/health` 200, `/api/feed` 503 | 앱은 실행 중입니다. DB 연결 설정, 접근 권한과 스키마를 확인합니다. |
| 비로그인 상태에서 `/api/auth/me` 또는 `/api/rooms` 401 | 로그인 세션이 필요합니다. |
| `/api/ws/rooms/{room_id}`에서 `{"type":"ready"}` 수신 | 인증과 채팅방 참여 확인을 마쳤습니다. |
| WebSocket 종료 코드 `4401` · `4403` · `4503` | 각각 로그인 필요, 허용되지 않은 출처 또는 참여 권한 문제, 연결 확인 중 DB 장애를 뜻합니다. |

## 검색 성능

운영 경로(HAProxy → FastAPI → MariaDB)에서 Locust로 검색을 측정했습니다. 요구사항과 첫 측정은 [위키 · 검색 성능 요구사항](https://github.com/encore-ai-campus/mlo-03-p3-team3/wiki/%EA%B2%80%EC%83%89-%EC%84%B1%EB%8A%A5-%EC%9A%94%EA%B5%AC%EC%82%AC%ED%95%AD)에 있습니다.

| 항목 (로그인 사용자) | 개선 전 | 개선 후 (v0.7.0, DB 2 vCPU·4GB) |
| --- | ---: | ---: |
| 최대 처리량 | 3.2건/초 | **9.7건/초** (목표 9건) |
| 초당 1건일 때 p95 | 935ms | 367ms |
| 초당 3건일 때 p95 | 1,748ms | 427ms |
| 실패 | 0건 | 0건 |
| 병목 | MariaDB CPU | MariaDB CPU |

개선 내용과 다음 부하 테스트는 [검색 성능 개선과 부하 테스트 계획](docs/design/search-performance-plan.md), 추천·인기순에 참고한 알고리즘은 [X 추천 알고리즘 참고 기록](docs/design/recommendation-reference.md)에 있습니다.

| 완료한 개선 | 이슈 |
| --- | --- |
| 개수 조회를 목록 조회와 합치고 100건까지만 세기 | [#142](https://github.com/encore-ai-campus/mlo-03-p3-team3/issues/142) |
| 스캔할 때 불필요한 소문자 변환 제거 | [#156](https://github.com/encore-ai-campus/mlo-03-p3-team3/issues/156) |
| 사용자 검색에서 회원 전체 조인 제거 | [#179](https://github.com/encore-ai-campus/mlo-03-p3-team3/issues/179) |
| 검색 기록을 응답 뒤에 남기기 | [#147](https://github.com/encore-ai-campus/mlo-03-p3-team3/issues/147) |
| 비로그인 검색 제한을 접속자별로 적용 | [#143](https://github.com/encore-ai-campus/mlo-03-p3-team3/issues/143) |
| MariaDB 2 vCPU·4GB, 버퍼 풀 2GB | [#145](https://github.com/encore-ai-campus/mlo-03-p3-team3/issues/145) |

위 측정은 v0.7.0 기준이라 #147, #179와 버퍼 풀 변경의 효과는 들어 있지 않습니다. Elasticsearch와 비교한 결과는 [검색 엔진 비교](docs/design/search-es-mariadb-comparison.md)에 있고, 도입은 [#144](https://github.com/encore-ai-campus/mlo-03-p3-team3/issues/144)에서 진행합니다.

## 테스트와 배포

[개발 도구와 의존성](docs/development-guide.md)을 설치한 뒤 저장소 루트에서 `python scripts/verify.py`로 전체를 검사합니다. 문서·저장소 규칙만 확인할 때는 `python scripts/verify.py repo`를 실행합니다.

- **PR 검사** · 작업 브랜치에서 `develop`으로 PR을 열면 [GitHub Actions](.github/workflows/ci.yml)가 Ruff, pytest, ESLint, Vitest, 프론트엔드 빌드와 저장소 검사를 실행합니다.
- **릴리스** · `develop → main` 배포 PR에서 [배포 대상·슬롯·버전 라벨](.github/workflows/deploy-labels.yml)을 검사합니다. 병합 후 [Release 워크플로](.github/workflows/release.yml)가 버전 태그와 릴리스를 만듭니다.
- **배포 확인** · Jenkins가 대상 서비스의 대기 서버에 배포하고 검증한 뒤 HAProxy를 전환합니다. 빌드가 성공해도 배포를 생략할 수 있으므로 병합 SHA, 실제 배포 여부, 전환된 서버와 API 응답을 대조합니다.

## 팀과 문서

**tmi** · 노진산 · 목원주 · 이하영 · 오정민 · 진세은

| 주제 | 문서 |
| --- | --- |
| 기획과 결정 | [TMI 기획서 v0.6](docs/planning/tmi-service-spec.md) · [추가 요구사항](docs/planning/job-market-requirements.md) · [기획 검토와 CI 선택](docs/planning/tmi-spec-review.md) · [회의록](meetings) |
| 개발 구조 | [폴더 구조](docs/project-structure.md) · [서비스 분담](docs/team/service-roles.md) · [백엔드 기능 분할](docs/design/sns-backend-features.md) |
| API 설계 | [공통 규칙](docs/design/api-spec.md) · [사용자](docs/design/api-spec-user.md) · [관리자](docs/design/api-spec-admin.md) · [게시물 라우터](backend/app/modules/posts/router.py) |
| 협업 | [개발 가이드](docs/development-guide.md) · [팀 규칙](docs/team/guideline.md) · [작업 지침](AGENTS.md) · [팀 공용 스킬](docs/team-skills.md) |
