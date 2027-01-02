# TMI · 클린 SNS와 운영 대시보드

TMI는 게시물과 실시간 채팅을 지원하는 SNS입니다. 운영자는 신고 접수부터 조치와 이의제기까지 추적하고, 분석 담당자는 회원 활동·콘텐츠·검색·재방문 통계를 확인합니다. 광고주는 캠페인을 만들고 성과를 조회합니다.

[빠른 시작](#로컬에서-실행하기) · [문서 홈](docs/README.md) · [기여 가이드](CONTRIBUTING.md) · [운영 가이드](docs/README.md#배포와-문제-해결) · [서비스](https://www.mytmi.kro.kr/) · [FastAPI 문서](https://www.mytmi.kro.kr/docs) · [릴리스](https://github.com/encore-ai-campus/mlo-03-p3-team3/releases)

> [v0.37.0](https://github.com/encore-ai-campus/mlo-03-p3-team3/releases/tag/v0.37.0) 기준 · 2027-01-03
> 오늘의 광고 성과를 3시간마다 보여 주고, 광고를 지나치게 많이 누른 회원을 관리자가 검토할 수 있습니다. 추천 피드는 관심 태그의 글을 먼저 보여 주고, 광고는 자주 좋아하는 주제를 먼저 내는 방식을 회원 절반에게 시험합니다. 홈에 내 관심 태그와 여러 사람이 지금 많이 쓰는 태그를 보여 줍니다. 댓글의 신고·수정·삭제는 옵션 창에서 합니다. 창과 프로필 미리보기가 부드럽게 나타나고, 내 관심 태그는 알약 모양으로 모아 보여 줍니다. 관리자는 광고 심사부터 송출 확인까지 광고 처리 화면 하나에서 끝냅니다. [버전별 변경 내역](https://github.com/encore-ai-campus/mlo-03-p3-team3/releases)

## 로컬에서 실행하기

Docker Desktop 또는 Docker Engine과 Docker Compose 2.23.1 이상이 필요합니다. 로컬 환경에서는 SNS·관리자·광고주 앱과 MariaDB를 함께 실행합니다.

1. 저장소 루트에서 `infra/local`로 이동하세요. `.env`가 이미 있으면 기존 파일을 유지하세요.

   ```bash
   cd infra/local
   cp -n .env.example .env
   ```

   PowerShell에서는 다음 명령을 사용하세요.

   ```powershell
   Set-Location infra/local
   if (!(Test-Path .env)) { Copy-Item .env.example .env }
   ```

2. 처음 만든 `.env`에서 `DB_PASSWORD`와 `DB_ROOT_PASSWORD`에 서로 다른 임의의 영문·숫자 조합을 설정하세요. 기존 데이터 볼륨을 사용하는 경우 기존 설정을 유지하세요.
3. 컨테이너를 시작하고 상태를 확인하세요. 빈 DB 볼륨에서 처음 시작할 때 설치 SQL이 자동으로 실행됩니다. 기존 DB에 신규 설치 SQL을 다시 실행하지 마세요.

   ```bash
   docker compose up -d --build
   docker compose ps
   ```

| 앱 | 기본 주소 | FastAPI 문서 | 처음 확인할 화면 |
| --- | --- | --- | --- |
| [SNS](services/sns/README.md) | [localhost:15173](http://localhost:15173/) | [localhost:18000/docs](http://localhost:18000/docs) | SNS 화면 |
| [관리자](services/admin/README.md) | [localhost:15174](http://localhost:15174/) | [localhost:18001/docs](http://localhost:18001/docs) | 관리자 로그인 |
| [광고주](services/advertiser/README.md) | [localhost:15175](http://localhost:15175/) | [localhost:18002/docs](http://localhost:18002/docs) | 광고주 로그인 |

[앱 상태](http://localhost:15173/api/health)에서 `status` 값이 `ok`이고 서버 이름이 표시되는지 확인하세요. 이어서 [피드](http://localhost:15173/api/feed)를 여세요. 게시물이 없어도 두 요청 모두 HTTP 200을 반환해야 합니다.

관리자 기능을 살펴보려면 [로컬 시연용 관리자 계정](docs/admin-prototype.md#로컬-시연-데이터)을 준비하세요. 이 도구는 가상 회원과 게시물도 생성하므로 공유·운영 환경에서는 실행하지 마세요. 광고주로 로그인하려면 광고주 정보에 연결된 SNS 계정이 필요합니다.

기본 Compose 구성에는 Kafka와 Spark가 포함되지 않으므로 집계가 필요한 통계는 비어 있을 수 있습니다.

종료하려면 `infra/local`에서 `docker compose down`을 실행하세요. DB 볼륨은 유지됩니다. 포트 설정과 로그 확인 방법은 [로컬 환경 가이드](infra/local/README.md)를 참고하세요.

## 주요 기능

| 영역 | 사용자가 할 수 있는 일 | 구현 위치 |
| --- | --- | --- |
| 계정·관계 | 회원가입, 세션 로그인, 프로필과 프로필 사진 편집, 팔로우·차단 | [계정](services/sns/backend/tmi_sns/modules/accounts) · [관계](services/sns/backend/tmi_sns/modules/social) |
| 콘텐츠 | 글 작성·수정·삭제, 사진 첨부(최대 4장), 사진·영상 보기, 댓글과 답글, `@아이디` 태그, 좋아요, 해시태그, 북마크 | [게시물](services/sns/backend/tmi_sns/modules/posts) · [미디어](services/sns/backend/tmi_sns/modules/media) |
| 탐색 | 추천·최신·팔로잉 피드, 관심 없음, 내 관심 태그, 게시물·사용자·태그 검색, 최신순·인기순 정렬 | [피드](services/sns/backend/tmi_sns/modules/feed) · [검색](services/sns/backend/tmi_sns/modules/search) |
| 소통 | 1:1·그룹 실시간 채팅, 사진·MP4 첨부, 스티커, 답장, 공감, 메시지 수정·삭제, 알림 | [채팅](services/sns/backend/tmi_sns/modules/chat) · [알림](services/sns/backend/tmi_sns/modules/notifications) |
| 안전·운영 | 사용자는 신고와 이의제기를 제출하고 운영자는 검토·조치 기록을 확인 | [안전 관제](docs/admin-safety.md) · [관리자 화면](services/admin/frontend/src/views/admin) |
| 데이터·통계 | 회원·콘텐츠·검색·리텐션·계정 성장 통계 조회, 집계 시각과 지연 확인 | [분석 API](services/admin/backend/tmi_admin/modules/analytics) |
| 광고 | 광고주는 캠페인 작성·수정, 심사 요청, 성과 보고서와 과금 내역 조회. 관리자는 심사, 송출 확인, 과금 취소. 회원은 광고 숨기기와 나온 이유 확인 | [광고주 API](services/advertiser/backend/tmi_advertiser/modules/ads) · [광고 관리](services/admin/backend/tmi_admin/modules/ads/admin) · [광고 노출](services/sns/backend/tmi_sns/modules/ads) |

운영자는 별도 관리자 호스트에서 운영 계정으로 로그인합니다. `GET /api/admin/access`는 역할에 따라 접근할 수 있는 메뉴를 반환하며, 각 API도 요청자의 권한을 확인합니다. [관리자 역할과 로컬 시연 방법](docs/admin-prototype.md)을 참고하세요.

<a id="2-1-전체-아키텍처"></a>

## 서비스 구조

SNS·관리자·광고주는 각각 Vue 화면과 FastAPI 백엔드를 갖습니다. 각 화면은 같은 출처의 `/api`를 호출합니다. [배포 스크립트](infra/jenkins/README.md)는 세 앱의 화면을 함께 전환하고, 백엔드도 세 앱을 묶어 전환합니다. [프로젝트 구조](docs/project-structure.md)에서 앱별 코드 위치를 확인할 수 있습니다.

![TMI 실제 배포 구조](docs/design/TMI-architecture-v11.png)

*2027년 1월 2일 기준 실제 배포 구조입니다([Excalidraw 원본](docs/design/TMI-architecture-v11.excalidraw) · [목표 구조](docs/design/TMI-architecture-to-be.png)). 요청이 처리되는 순서는 [서비스 요청과 데이터 흐름](docs/TMI-service-architecture.md), 데이터와 화면의 흐름은 [요구사항별 구성도](docs/README.md#요구사항별-구성도), 이전 그림은 [구성도 기록](docs/README.md#구성도와-기획-예제)에 있습니다.*

- **사진**을 업로드하면 FastAPI가 WebP로 변환합니다. 서버의 로컬 저장 모드에서는 Nginx가, [비공개 MinIO 모드](docs/minio-media.md)에서는 SNS API가 `/media/` 요청을 처리합니다. 개발용 Compose에서는 FastAPI가 로컬 파일을 제공합니다.
- **게시물 검색**은 기본적으로 MariaDB를 사용합니다. [운영 검색 구성](infra/elasticsearch/README.md)에서는 `SEARCH_BACKEND=elasticsearch`와 `ELASTICSEARCH_POST_INDEX=tmi-posts`를 함께 설정해 읽기 별칭으로 v2 색인을 조회합니다.
- **검색 통계**는 FastAPI가 Kafka로 보낸 행동 이벤트를 [Spark](data-pipelines/transforms/README.md)가 집계합니다. [Gateway 설치와 실행 이력 확인](infra/spark/README.md)에서 검색 배치 6종과 타이머 7개의 관계를 확인할 수 있습니다.

### 게시물 한 건이 저장되는 과정

1. `POST /api/posts` 요청이 오면 [라우터](services/sns/backend/tmi_sns/modules/posts/router.py)가 로그인한 작성자와 입력을 확인합니다.
2. [게시물 서비스](services/sns/backend/tmi_sns/modules/posts/service.py)가 게시물 ID를 발급받고 본문과 입력 태그를 정리해 연결합니다.
3. [공통 이벤트 기록 함수](services/sns/backend/tmi_sns/common/outbox.py)가 `post.created`를 `event_outbox`에 추가합니다. 게시물·태그·이벤트를 한 트랜잭션에서 커밋해 일부만 저장되는 상황을 방지합니다.

저장 후에는 두 경로에서 결과를 확인할 수 있습니다.

- **검색 결과** · 운영 구성에서는 [Debezium](infra/debezium/README.md)이 게시물 변경을 Kafka로 발행합니다. [Logstash](infra/logstash/README.md)는 이 변경을 Elasticsearch 색인에 반영합니다.
- **관리자 통계** · 관리자 앱은 [분석 저장소](services/admin/backend/tmi_admin/modules/analytics/repository.py)를 통해 집계 테이블을 조회합니다. `GET /api/admin/freshness`에서 집계 지연을 확인할 수 있습니다.

[신규 설치 SQL](database/schema/install.sql)은 SNS·공용 DB `tmi`에 25개, 광고 DB `tmi_ads`에 14개, 관제·집계 DB `tmi_admin`에 36개 테이블을 만듭니다. 설계는 [ERD](docs/design/erd.md)를, 제약 조건과 기존 DB의 업그레이드 절차는 [설치·검증 안내](database/schema/README.md)를 참고하세요.

<details>
<summary>2026년 12월 28일 전환 전 기록</summary>

Hadoop 마스터 3대와 워커 3대가 실행 중이었습니다. Spark 작업은 개발을 마치고 가동을 앞둔 상태였으며 관리자 통계 일부는 비어 있었습니다. MinIO와 Debezium은 서비스에 연결하기 전이었습니다. [당시 전환 현황](https://github.com/encore-ai-campus/mlo-03-p3-team3/wiki#%EC%A0%84%ED%99%98-%ED%98%84%ED%99%A9-2026-12-28-spark%EC%99%80-hdfs%EB%8A%94-2026-12-30)과 [이후의 발행 경로 전환 기록](docs/handoff/debezium-outbox-cutover.md)을 참고하세요.

</details>

## 연결 상태 확인

`/api/health`는 앱이 응답하는지만 확인합니다. 배포 후에는 DB를 조회하는 피드와 인증이 필요한 API도 함께 확인합니다.

| 확인 결과 | 의미 |
| --- | --- |
| `/api/health` 200, `/api/feed` 503 | 앱은 실행 중입니다. DB 연결 설정, 접근 권한과 스키마를 확인합니다. |
| 비로그인 상태에서 `/api/auth/me` 또는 `/api/rooms` 401 | 로그인 세션이 필요합니다. |
| `/api/ws/rooms/{room_id}`에서 `{"type":"ready"}` 수신 | 인증과 채팅방 참여 확인을 마쳤습니다. |
| WebSocket 종료 코드 `4401` · `4403` · `4503` | 각각 로그인 필요, 허용되지 않은 출처 또는 참여 권한 문제, 연결 확인 중 DB 장애를 뜻합니다. |

## 문제와 해결

위키에서는 각 문제의 원인과 해결 과정, 시험 결과를 확인할 수 있습니다.

- [검색이 느린 문제](https://github.com/encore-ai-campus/mlo-03-p3-team3/wiki/%EA%B2%80%EC%83%89-%EC%84%B1%EB%8A%A5-%EC%9A%94%EA%B5%AC%EC%82%AC%ED%95%AD)
- [상세 페이지가 느린 문제](https://github.com/encore-ai-campus/mlo-03-p3-team3/wiki/%EC%84%B1%EB%8A%A5-%EA%B0%9C%EC%84%A0)
- [요청이 몰리면 멈추는 문제](https://github.com/encore-ai-campus/mlo-03-p3-team3/wiki/%EC%9A%94%EC%B2%AD-%EB%AA%B0%EB%A6%BC-%ED%95%B4%EA%B2%B0)
- [이벤트가 사라지는 문제](https://github.com/encore-ai-campus/mlo-03-p3-team3/wiki/%EC%9D%B4%EB%B2%A4%ED%8A%B8-%EC%9C%A0%EC%8B%A4-%ED%95%B4%EA%B2%B0)
- [관리자 통계가 비어 있는 문제](https://github.com/encore-ai-campus/mlo-03-p3-team3/wiki/%EB%8D%B0%EC%9D%B4%ED%84%B0-%ED%8C%8C%EC%9D%B4%ED%94%84%EB%9D%BC%EC%9D%B8)
- [도배를 사람이 찾아야 하는 문제](https://github.com/encore-ai-campus/mlo-03-p3-team3/wiki/%EB%8F%84%EB%B0%B0-%EC%9E%90%EB%8F%99-%ED%83%90%EC%A7%80)
- [서버 한 대가 멈추는 문제](https://github.com/encore-ai-campus/mlo-03-p3-team3/wiki/%EC%84%9C%EB%B2%84-%EC%A4%91%EB%8B%A8-%EB%8C%80%EB%B9%84)

### 검색 성능

[2026년 12월 22일 측정 기록](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/a16f6cc4c0a9de14528f163b3f61709335594f10/README.md#검색-성능)에서 MariaDB 검색의 개선 전후 응답 시간을 비교할 수 있습니다. 측정 조건과 후속 결과는 [검색 성능 요구사항](docs/design/search-performance-requirements.md)과 [검색 엔진 비교](docs/design/search-es-mariadb-comparison.md)를 참고하세요.

이벤트 수집과 집계 성능은 [데이터 파이프라인 시험 기록](docs/design/pipeline-test-results.md)에 정리했습니다.

## 테스트와 배포

[개발 도구와 의존성](docs/development-guide.md)을 설치한 뒤 저장소 루트에서 `python scripts/verify.py`를 실행하세요. `python scripts/verify.py repo`는 팀 공용 스킬과 저장소 스크립트의 단위 테스트를 실행합니다. 문서의 링크와 표시 형식은 [문서 작성 가이드](docs/style-guide.md)에 따라 별도로 확인하세요.

- **PR 검사** · 작업 브랜치에서 `develop`으로 PR을 열면 [GitHub Actions](.github/workflows/ci.yml)가 Ruff, pytest, ESLint, Vitest, 프론트엔드 빌드와 저장소 검사를 실행합니다.
- **릴리스** · `develop → main` 배포 PR에서 [배포 대상·슬롯·버전 라벨](.github/workflows/deploy-labels.yml)을 검사합니다. 병합 후 [Release 워크플로](.github/workflows/release.yml)가 버전 태그와 릴리스를 만듭니다.
- **배포 확인** · Jenkins가 대상 서비스의 대기 서버에 배포하고 검증한 뒤 HAProxy를 전환합니다. 빌드가 성공해도 배포를 생략할 수 있으므로 병합 SHA, 실제 배포 여부, 전환된 서버와 API 응답을 대조합니다.

## 팀과 문서

**tmi** · 노진산 · 목원주 · 이하영 · 오정민 · 진세은

[전체 문서](docs/README.md)에서 [기준 기획서](docs/planning/tmi-service-spec.md), [팀의 기능 분담](docs/team/service-roles.md), [아키텍처 결정 기록](docs/adr/README.md), [회의록](meetings)을 찾을 수 있습니다. 변경을 제안하려면 [기여 가이드](CONTRIBUTING.md)를 참고하세요.
