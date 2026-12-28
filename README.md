# TMI · 클린 SNS와 운영 대시보드

TMI는 사용자가 글과 메시지를 주고받고, 운영자가 신고 접수부터 조치와 이의제기까지 추적할 수 있는 SNS입니다. 분석 담당자는 회원 활동, 콘텐츠, 검색어, 재방문 통계를 확인합니다.

[서비스](https://www.mytmi.kro.kr/) · [FastAPI 문서](https://www.mytmi.kro.kr/docs) · [릴리스](https://github.com/encore-ai-campus/mlo-03-p3-team3/releases) · [로컬 실행](infra/local/README.md) · [ERD](docs/design/erd.md)

> [v0.20.0](https://github.com/encore-ai-campus/mlo-03-p3-team3/releases/tag/v0.20.0) 기준 · 2026-12-28
> SNS 피드 광고에 좋아요·댓글·저장을 남길 수 있고, 광고주가 광고를 보여 줄 대상을 태그로 직접 적을 수 있습니다. 버전별 변경은 [릴리스](https://github.com/encore-ai-campus/mlo-03-p3-team3/releases)에서 확인합니다.

## 주요 기능

| 영역 | 사용자가 할 수 있는 일 | 구현 위치 |
| --- | --- | --- |
| 계정·관계 | 회원가입, 세션 로그인, 프로필과 프로필 사진 편집, 팔로우·차단 | [계정](services/sns/backend/tmi_sns/modules/accounts) · [관계](services/sns/backend/tmi_sns/modules/social) |
| 콘텐츠 | 글 작성·수정·삭제, 사진 첨부(최대 4장), 사진·영상 보기, 댓글과 답글, `@아이디` 태그, 좋아요, 해시태그, 북마크 | [게시물](services/sns/backend/tmi_sns/modules/posts) · [미디어](services/sns/backend/tmi_sns/modules/media) |
| 탐색 | 추천·최신·팔로잉 피드, 게시물·사용자·태그 검색, 최신순·인기순 정렬 | [피드](services/sns/backend/tmi_sns/modules/feed) · [검색](services/sns/backend/tmi_sns/modules/search) |
| 소통 | 1:1·그룹 실시간 채팅, 사진·MP4 첨부, 스티커, 답장, 공감, 메시지 수정·삭제, 알림 | [채팅](services/sns/backend/tmi_sns/modules/chat) · [알림](services/sns/backend/tmi_sns/modules/notifications) |
| 안전·운영 | 사용자는 신고와 이의제기를 제출하고 운영자는 검토·조치 기록을 확인 | [안전 관제](docs/admin-safety.md) · [관리자 화면](services/admin/frontend/src/views/admin) |
| 데이터·통계 | 회원·콘텐츠·검색·리텐션 통계 조회, 집계 시각과 지연 확인 | [분석 API](services/admin/backend/tmi_admin/modules/analytics) |

관리자 화면은 별도 관리자 호스트에서 운영 계정으로 로그인합니다. `GET /api/admin/access`가 역할별 메뉴를 반환하며, 각 API도 권한을 확인합니다. [관리자 역할과 로컬 시연 방법](docs/admin-prototype.md)

## 서비스 구조

![TMI 시스템 아키텍처와 서비스별 데이터 흐름](docs/system-architecture.png)

SNS·관리자·광고주는 `services/` 아래의 독립 Vue·FastAPI 프로젝트입니다. 각 호스트에서 Vue 화면과 같은 출처의 `/api`를 사용합니다. 서비스별 실행 방법과 호스트 전환은 [프로젝트 구조](docs/project-structure.md)와 [배포 경로](infra/jenkins/README.md)를 참고하세요.

사진은 FastAPI가 WebP로 바꿔 공용 저장소에 두고, Nginx가 `/media/` 경로로 제공합니다. 게시물 검색의 기본값은 MariaDB이고 `SEARCH_BACKEND=elasticsearch`로 바꿀 수 있습니다. 운영은 Elasticsearch를 씁니다. [Elasticsearch 색인과 전환 방법](infra/elasticsearch/README.md)

### 게시물 한 건이 저장되는 과정

1. `POST /api/posts` 요청이 오면 [라우터](services/sns/backend/tmi_sns/modules/posts/router.py)가 로그인한 작성자와 입력을 확인합니다.
2. [게시물 서비스](services/sns/backend/tmi_sns/modules/posts/service.py)가 게시물 ID를 발급받고 본문과 입력 태그를 정리해 연결합니다.
3. [공통 이벤트 기록 함수](services/sns/backend/tmi_sns/common/outbox.py)가 `post.created`를 `event_outbox`에 추가합니다. 게시물·태그·이벤트를 한 트랜잭션에서 커밋해 일부만 저장되는 상황을 방지합니다.
4. 관리자 통계는 [분석 저장소](services/admin/backend/tmi_admin/modules/analytics/repository.py)를 통해 집계 테이블을 조회합니다. `GET /api/admin/freshness`에서 집계 지연을 확인할 수 있습니다.

[신규 설치 SQL](database/schema/install.sql)은 SNS·공용 DB `tmi`에 24개, 광고 DB `tmi_ads`에 14개, 관제·집계 DB `tmi_admin`에 28개 테이블을 만듭니다. [설치·검증 안내](database/schema/README.md)에서 제약 조건과 기존 DB의 업그레이드 절차를 확인할 수 있습니다.

**구현 범위** · 글이 바뀌면 Kafka와 [Logstash](infra/logstash/README.md)를 거쳐 Elasticsearch 검색에 반영합니다([#245](https://github.com/encore-ai-campus/mlo-03-p3-team3/issues/245)). [Grafana 대시보드](infra/monitoring/README.md)는 가져오기용 초안이며, A/B 실험은 [기획서](docs/planning/tmi-service-spec.md)의 확장 항목입니다.

### 데이터가 흐르는 길

```mermaid
flowchart LR
    A["SNS · 관리자"] --> O["MariaDB Outbox"] --> K[["Kafka"]]
    W["화면의 행동 기록"] --> K
    K --> E["Logstash → Elasticsearch<br/>검색"]
    K --> M["MongoDB<br/>댓글 · 채팅 · 행동"]
    K -. "켜기 전" .-> S["Spark 스트리밍 · 배치"]
    S -.-> H["HDFS<br/>원본 · 정리본 · 분석 표"]
    S -.-> D["집계 DB tmi_admin<br/>관리자 통계 · 검토 대기열"]
```

**운영 중** · 글·댓글·채팅의 변경과 화면의 [행동 기록](docs/design/behavior-events.md)을 [Kafka로 보내고](data-pipelines/ingestion/kafka/README.md), 댓글·채팅·행동을 [MongoDB에 쌓습니다](data-pipelines/ingestion/mongodb/README.md). 게시글의 변경 이력 적재는 [#246](https://github.com/encore-ai-campus/mlo-03-p3-team3/issues/246)에서 진행합니다.

**개발은 끝났고 운영에서 켜기 전** · 아래 작업은 `develop`에 있습니다. 켜려면 배포와 함께 Kafka 읽기 계정, DB 권한이 필요합니다. 켜기 전에는 관리자 화면의 해당 칸이 비어 있습니다. 설치와 실행 시각은 [Spark 안내](infra/spark/README.md)에 있습니다.

| 작업 | 하는 일 | 주기 |
| --- | --- | --- |
| [시간별 이용 집계](data-pipelines/transforms/USAGE_HOURLY.md) | 활동 회원, 방문, 피드 조회, DAU, 검색 수 | 항상(1분) |
| [관심 급증 글](data-pipelines/transforms/POST_SURGE.md) | 최근 5분에 관심이 몰린 글 | 항상(1분) |
| [도배와 반복 활동](data-pipelines/transforms/ABUSE_WATCH.md) | 댓글·글 도배 등을 찾아 검토 대기열에 올림. 자동 제재는 없음 | 항상(1분) |
| [유형별 게시글과 반응](data-pipelines/transforms/CONTENT_HOURLY.md) | 글, 댓글, 좋아요, 열람 | 매시 |
| [주간·월간 이용자와 재방문율](data-pipelines/transforms/MEMBERS_DAILY.md) | DAU·WAU·MAU, D1·D7·D30 | 매일 새벽 |
| [태그와 검색어 트렌드](data-pipelines/transforms/TREND_DAILY.md) | 많이 늘어난 단어, 함께 쓰인 태그. 보여 주는 화면은 아직 없음 | 매일 새벽 |
| [데이터 레이크와 분석 표](data-pipelines/transforms/LAKE_DAILY.md) | 이벤트 원본 보관, 품질 검사, 회원·글·이용별 표, 가입 후 전환 | 매일 새벽 |
| [체류 시간·광고 성과](data-pipelines/transforms/README.md) | 게시물별 관심도, 광고 노출·클릭·피로도 | 매일 새벽 |

값이 비었거나 DB와 다르면 [재처리와 원인 찾기](data-pipelines/workflows/README.md)를 봅니다.

## 로컬에서 실행하기

Docker Desktop 또는 Docker Engine과 Compose 2.23.1 이상이 필요합니다. 저장소 루트에서 시작합니다.

```bash
cd infra/local
cp -n .env.example .env
```

PowerShell에서는 `if (!(Test-Path .env)) { Copy-Item .env.example .env }`를 사용합니다. 처음 만든 `.env`에 `DB_PASSWORD`와 `DB_ROOT_PASSWORD`를 서로 다른 임의의 영문·숫자 조합으로 설정합니다. 기존 설정과 데이터 볼륨은 유지합니다.

```bash
docker compose up -d --build
docker compose ps
```

| 확인할 곳 | 기본 주소 | 기대 결과 |
| --- | --- | --- |
| SNS | [localhost:15173](http://localhost:15173/) | Vue 화면 표시 |
| 관리자 | [localhost:15174](http://localhost:15174/) | 관리자 로그인 |
| 광고주 | [localhost:15175](http://localhost:15175/) | 광고주 로그인 |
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

## 성능과 안정성 개선

문제와 원인, 해결 과정, 시험 결과는 위키에 정리합니다.

- [성능 개선: 검색(Elasticsearch)과 상세 페이지(MongoDB)](https://github.com/encore-ai-campus/mlo-03-p3-team3/wiki/%EC%84%B1%EB%8A%A5-%EA%B0%9C%EC%84%A0)
- [이벤트 유실 해결: 아웃박스](https://github.com/encore-ai-campus/mlo-03-p3-team3/wiki/%EC%9D%B4%EB%B2%A4%ED%8A%B8-%EC%9C%A0%EC%8B%A4-%ED%95%B4%EA%B2%B0)
- [검색 성능 요구사항](https://github.com/encore-ai-campus/mlo-03-p3-team3/wiki/%EA%B2%80%EC%83%89-%EC%84%B1%EB%8A%A5-%EC%9A%94%EA%B5%AC%EC%82%AC%ED%95%AD)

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
| API 설계 | [공통 규칙](docs/design/api-spec.md) · [사용자](docs/design/api-spec-user.md) · [관리자](docs/design/api-spec-admin.md) · [게시물 라우터](services/sns/backend/tmi_sns/modules/posts/router.py) |
| 데이터 | [Kafka 이벤트 명세](docs/design/kafka-event-spec.md) · [행동 이벤트](docs/design/behavior-events.md) · [Spark 작업](data-pipelines/transforms/README.md) · [Spark 실행 환경](infra/spark/README.md) · [재처리 안내](data-pipelines/workflows/README.md) |
| 협업 | [개발 가이드](docs/development-guide.md) · [팀 규칙](docs/team/guideline.md) · [작업 지침](AGENTS.md) · [팀 공용 스킬](docs/team-skills.md) |
