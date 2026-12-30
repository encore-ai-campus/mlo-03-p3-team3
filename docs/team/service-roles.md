# TMI 5개 서비스 분담

2026-12-18 · 팀 합의용 초안 · 작성 당시 v0.4 · 현재 기준 [TMI 기획서 v0.6](../planning/tmi-service-spec.md) §7

여기서 말하는 서비스 5개는 팀의 **기능 분담 영역**입니다. 구현은 [SNS](../../services/sns/README.md), [관리자](../../services/admin/README.md), [광고주](../../services/advertiser/README.md) 앱 3개로 나뉩니다. 변경할 파일은 [프로젝트 구조](../project-structure.md)에서, 함께 전환되는 앱은 [배포 가이드](../../infra/jenkins/README.md)에서 확인하세요.

> 담당자 이름은 이 문서에 적지 않습니다. 팀 회의에서 서비스별 정·부 담당을 정한 뒤 GitHub 이슈의 Assignees로 관리합니다.

## 1. 분담 원칙

- **서비스 세로 분할**: 한 서비스 담당이 화면(Vue)·API(FastAPI)·마이그레이션·테스트를 끝까지 맡습니다.
- **소유 디렉터리**: 아래 경로는 해당 서비스가 기본 작성자입니다. 다른 서비스가 고쳐야 하면 PR 리뷰어로 그 서비스 담당을 지정하세요.
- **공용 파일 조정자**: 여러 서비스가 함께 고치는 파일은 조정 서비스 한 곳이 정리합니다(§4).
- **정·부 담당**: 서비스마다 부담당을 둬 결석·지연 시 이어받습니다. 부담당은 해당 PR의 기본 리뷰어입니다.

## 2. 서비스와 소유 디렉터리

### 구현 경로 찾기

| 영역 | 관련 코드 |
| --- | --- |
| 계정·관계 | SNS [계정](../../services/sns/backend/tmi_sns/modules/accounts), [관계](../../services/sns/backend/tmi_sns/modules/social), [로그인 화면](../../services/sns/frontend/src/views/auth) |
| 콘텐츠 | SNS [게시물](../../services/sns/backend/tmi_sns/modules/posts), [미디어](../../services/sns/backend/tmi_sns/modules/media), [게시물 화면](../../services/sns/frontend/src/views/posts) |
| 탐색·소통 | SNS [피드](../../services/sns/backend/tmi_sns/modules/feed), [검색](../../services/sns/backend/tmi_sns/modules/search), [알림](../../services/sns/backend/tmi_sns/modules/notifications), [채팅](../../services/sns/backend/tmi_sns/modules/chat), [광고](../../services/sns/backend/tmi_sns/modules/ads) |
| 데이터·통계 | [이벤트 계약](../../contracts/events), [파이프라인](../../data-pipelines), [관리자 통계](../../services/admin/backend/tmi_admin/modules/analytics) |
| 안전·운영 | [SNS 안전 기능](../../services/sns/backend/tmi_sns/modules/moderation), [관리자 조치](../../services/admin/backend/tmi_admin/modules/moderation), [관리자 광고](../../services/admin/backend/tmi_admin/modules/ads), [광고주 광고](../../services/advertiser/backend/tmi_advertiser/modules/ads), [관제](../../infra/monitoring/README.md) |

### 기획 당시의 소유 경로 제안

아래 표는 기능 ID와 담당 영역을 정리한 초안입니다. 앱을 분리하기 전의 상대 경로도 포함합니다. 위 구현 경로는 코드 위치를 안내하며 담당자 변경을 뜻하지 않습니다.

> 2026-12-18: 관리자 페이지는 후순위로 정했습니다. 사용자 서비스 단계의 서비스별 백엔드 기능 ID와, 이미지(`modules/media`)를 콘텐츠에서 안전·운영으로 옮긴 제안은 [SNS 백엔드 기능 분할](../design/sns-backend-features.md)의 "서비스별 분리 한눈에 보기"에 있습니다.

| 서비스 | 코드 | 기획서 기능 | 백엔드 | 프론트엔드 | 기타 |
|---|---|---|---|---|---|
| 계정·관계 | `account` | U01–05, U16, U25, U28(맞춤형 광고 설정), 인증·역할(`ad_manager` 포함)·계정 상태 | `modules/accounts`, `modules/social` | `views/auth`, `views/profile`, `router/`, `stores/`, `layouts/` | 인증 의존성 함수 |
| 콘텐츠 | `content` | U07–12, U18 화면, P1 U21·U22 | `modules/posts`, `modules/media` | `views/posts` | 공유 미디어 저장소 사용 |
| 탐색·소통 | `discovery` | U06, U13–15, U29(트렌드 토픽 화면), P1 U20·U23·U24·U27(광고 서빙 AD03·AD04·AD08) | `modules/feed`, `modules/search`, `modules/notifications`, `modules/chat` | `views/feed`, `views/search` | WebSocket |
| 데이터·통계 | `insight` | 이벤트 계약, S01–16, N01–09, 파이프라인 메트릭 노출, 레이크·배치·품질(DE01–08), 분석·실험(BA01–06), 트렌드 추출(TR01–05·TR07), 광고 측정·리포트(AD05–07) | `modules/events`, `modules/analytics` | 통계 화면 일부(`views/admin`) | `contracts/events`, `data-pipelines/*` |
| 안전·운영 | `ops` | 관리자 페이지(관제 개요, M·R·A 메뉴), U17·U19, 트렌드 토픽 심사(TR06), 광고 관리·소재 심사(AD01·AD02), 모니터링 스택(Prometheus·Loki·Alloy·Grafana) | `modules/moderation`, `modules/admin` | `views/admin`, `views/safety`, `views/system`, `components/admin` | `infra/*`, 통합 시나리오 |

부담당 짝 제안: 계정·관계 ↔ 안전·운영(권한), 콘텐츠 ↔ 안전·운영(탐지·조치), 탐색·소통 ↔ 데이터·통계(검색 이벤트).

## 3. 단계별 작업

### 0단계 · 공통 기반

| 작업 | 서비스 | 완료 기준 |
|---|---|---|
| 인증 의존성 `get_current_user`·`require_role` 선제공(초기엔 테스트용 가짜 사용자 허용), `users` 마이그레이션 | 계정·관계 | 다른 모듈이 import해 401·403 반환 가능 |
| Vue 라우터·로그인 상태·사용자/관제 레이아웃 | 계정·관계 | 각 탭과 `/admin`으로 이동 가능 |
| `posts`에 author_id·created_at·updated_at·status 추가 | 콘텐츠 | 기존 테스트 유지 + 새 컬럼 테스트 |
| PR #5 대체: `GET /api/posts` 커서 목록 | 탐색·소통 또는 콘텐츠(회의에서 결정) | `items`·`next_cursor` 응답 테스트 |
| 이벤트 공통 필드 v1, 합성 데이터 생성기 | 데이터·통계 | `contracts/events/` 스키마, 로컬 시드 스크립트 |
| Kafka·Spark 환경 확인, Prometheus·Loki·Alloy·Grafana 설치 계획 | 데이터·통계 + 안전·운영 | 접근 가능 여부와 주소를 팀 문서에 기록(비밀값 제외) |
| 공유 미디어 저장소, Blue/Green 배포 점검, CI 필수 검사 지정 요청 | 안전·운영 | 두 FastAPI에서 같은 파일 읽기, 배포 절차 문서화 |

### 1단계 · P0

| 서비스 | 작업 |
|---|---|
| 계정·관계 | 가입·로그인·로그아웃·탈퇴, 세션 공유, 프로필, 팔로우, 차단, 정지 계정 처리, 역할 |
| 콘텐츠 | 게시물 CRUD(작성자 검사), 이미지(일정 부족 시 텍스트 우선), 댓글, 좋아요, 해시태그, 상세, 작성 경고 화면 |
| 탐색·소통 | 최신·팔로잉 피드, 통합 검색·search_id, 무결과 화면, 검색어 사전, 인기 태그, 트렌드 토픽 화면(U29) |
| 데이터·통계 | Outbox·수집 API, Kafka→Spark 기본 집계, SQL 기준값 대조, 도배·반응 이상·로그인 이상 규칙, 통계 조회 API, 이벤트 스키마·레이크 raw/mart·cron 배치·기본 품질 검사(DE01·02·04·05·07), 트래킹 플랜·분석 마트·D1/D7 리텐션(BA01–03), 텍스트 전처리·키워드 트렌드(TR01·02) |
| 안전·운영 | 신고 접수·검토·조치·이의제기·감사, 관제 개요·안전 관제 화면(관리자 페이지), Grafana 기본 대시보드(서버·HAProxy·FastAPI·MariaDB)와 경보, 트렌드 토픽 심사 화면(TR06) |

### 2단계 · P1

| 서비스 | 작업 |
|---|---|
| 계정·관계 | 비밀번호 재설정(메일 환경 확보 시), 알림 수신 설정, 맞춤형 광고 설정(U28), `ad_manager` 역할 |
| 콘텐츠 | 동영상, 북마크, 스팸 유사도 탐지 지원 |
| 탐색·소통 | 채팅(1:1·그룹), 게시물 공유, 알림, 급상승 주제, 광고 서빙·브랜드 안전·광고 숨기기(AD03·04·08), 실험 배정 적용(BA04) |
| 데이터·통계 | 리텐션·전환, 검색 비교·반응율, 검색 남용·신고 남용 규칙, CSV 다운로드, CDC·Airflow·품질 전체·지표 SSOT(DE03–06), A/B 실험 분석·세그먼트·리포트(BA04–06), 연관어·콘텐츠 갭·주간 리포트(TR03·04·07), 광고 측정·귀속·무효 클릭·리포트(AD05–07, N09), 외부 공개 API 수집·외부 트렌드 비교(DE09·TR08), 데이터 카탈로그·거버넌스 등록부(DE08·DE10, 안전·운영과 접근 역할 협의) |
| 안전·운영 | 탐지 품질 검토, 탐지 정책 설정 UI, Grafana 배포·파이프라인 대시보드 확장, 최근 운영 활동, 광고 관리·소재 심사 화면(AD01·02) |

### 3단계 · P2

문맥 기반 탐지(M08)와 이미지 분석(M04)은 안전·운영이 주도하고 데이터·통계가 평가 데이터를, 콘텐츠가 작성 화면 연동을 맡는다. 통계 기반 이상 탐지(N08)·토픽 군집·감성(TR03·TR05)·카탈로그(DE08)는 데이터·통계, AI 지표 질문하기(BA07)는 데이터·통계, 소재 A/B(AD09)는 데이터·통계와 탐색·소통, 광고주 셀프서비스(AD10)는 안전·운영.

## 4. 공용 파일 조정

| 대상 | 조정 서비스 | 규칙 |
|---|---|---|
| 각 서비스의 `backend/tmi_<서비스>/main.py` 라우터 등록 | 계정·관계 | 새 모듈은 한 줄 추가만 |
| `services/sns/frontend/src/router/`, `App.vue`, `layouts/` | 계정·관계 | 새 화면은 라우트 한 줄 추가 PR |
| `database/migrations/` 번호 | 콘텐츠 | 번호를 팀 채널에 먼저 예약 |
| `contracts/events/` | 데이터·통계 | 필드 변경은 데이터·통계 리뷰 필수 |
| `services/sns/frontend/src/components/common/` | 안전·운영 | 두 화면 이상에서 쓰는 것만 등록 |
| `requirements*.txt`, `package.json`, `.github/workflows/` | 안전·운영 | 새 도구·라이브러리는 PR에 필요성과 영향 기재 |

## 5. 서비스별 주요 스킬

[팀 공용 스킬팩](../team-skills.md) 8종 중 서비스별로 자주 사용하는 항목입니다. 모든 서비스가 PR에는 `$team-git-workflow`를 사용합니다.

| 서비스 | 스킬 |
|---|---|
| 계정·관계 | `$api-developer`, `$security-review`(인증·세션·CORS), `$frontend-design`(공통 틀) |
| 콘텐츠 | `$api-developer`, `$team-db-migration`, `$frontend-design` |
| 탐색·소통 | `$api-developer`, `$frontend-design`, `$security-review`(WebSocket Origin) |
| 데이터·통계 | `$team-db-migration`(집계 테이블), `$repo-architecture`(데이터 흐름 문서화) |
| 안전·운영 | `$team-jenkins`, `$team-incident`, `$security-review`(관리자 권한), `$repo-architecture` |

## 6. 의존 관계

```mermaid
flowchart LR
    AC["계정·관계: 인증 의존성"] --> CT["콘텐츠: 작성자 권한"]
    AC --> DS["탐색·소통: 팔로잉 피드·차단"]
    AC --> OP["안전·운영: 관리자 역할"]
    CT --> DS2["탐색·소통: 검색"]
    IN["데이터·통계: 이벤트 계약"] --> EV["각 서비스 이벤트 발행"]
    EV --> IN2["데이터·통계: 집계·탐지"]
    IN2 --> OP2["안전·운영: 관제 화면"]
```

- 인증 의존성이 가장 먼저다. 실제 로그인 전에도 가짜 사용자 주입으로 다른 서비스가 개발을 시작한다.
- 관제 화면은 집계 API가 늦어도 합성 데이터 응답으로 먼저 만든다.

## 7. 업무량 점검

| 서비스 | P0 부담 | 보정 |
|---|---|---|
| 계정·관계 | 높음(인증 + 공통 틀) | 공통 틀 이후 프로필 화면은 부담당 지원 |
| 콘텐츠 | 높음 | 이미지가 밀리면 텍스트 우선 |
| 탐색·소통 | 중간 | 여유 시 P1 채팅 설계를 앞당김 |
| 데이터·통계 | **매우 높음**(Kafka·Spark 환경 위험 + v0.6 레이크·품질·트렌드 추가) | 환경이 늦으면 SQL 기준값 + 합성 이벤트로 먼저 시연. 트렌드 화면·광고 서빙은 탐색·소통, 트렌드 심사·광고 관리는 안전·운영, 콘텐츠는 텍스트 전처리 규칙(불용어·정규화)을 나눠 맡는 것을 제안 |
| 안전·운영 | 높음(관제 화면 + 인프라) | 통계 화면은 데이터·통계, 탐지 규칙 일부는 콘텐츠와 분담 |

주간 회의에서 서비스별 남은 작업을 공유하고, 이틀 이상 밀리면 부담당과 나눈다.
