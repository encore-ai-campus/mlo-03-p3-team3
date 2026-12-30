# 관리자 프로토타입

개인용 [로컬 Compose](../infra/local/README.md)에서 관리자 화면의 권한과 조회 결과를 확인합니다. [관리자 앱](../services/admin/README.md)을 시작하기 전에 필요한 데이터의 종류를 선택하세요.

| 확인할 내용 | 데이터 출처 | 결과 해석 |
| --- | --- | --- |
| 회원·게시물·신고와 처리 이력 | 연결된 MariaDB의 업무 테이블 | 시연 계정을 만들면 합성 레코드가 조회 결과에 포함됩니다. |
| [개인용 통계 시연](#개인용-통계-시연) | `console-preview.sql`로 추가한 고정 샘플 | 화면 확인용입니다. 검색·퍼널 수치로 실제 이용량을 판단할 수 없습니다. |
| 실제 활동·검색·리텐션 | 시연 데이터가 없는 DB와 해당 집계 작업 | `GET /api/admin/freshness`와 지표별 집계 시점을 함께 확인하세요. 미집계와 0건을 구분하세요. |

## 접근 권한

공용 로그인과 세션 쿠키를 사용합니다. `GET /api/admin/access`는 현재 세션의
`role`과 허용된 메뉴 `sections`를 반환합니다. 미인증은 401, 일반 회원·광고관리자·정지 계정은
403으로 거절합니다. 각 API에서도 별도로 역할을 검증합니다.

| 역할 | 개요 | 회원·게시물·신고 | 감사 기록 | 통계 |
| --- | --- | --- | --- | --- |
| admin | 전체 | 조회·조치 | 전체 | 허용 |
| operator | 신고 | 조회·조치 | 본인 | 제한 |
| analyst | 집계 | 제한 | 제한 | 허용 |

운영 조치는 개인정보를 제외한 변경 전후 상태와 처리자, 사유, 요청 ID를 기록합니다.
프로토타입의 로컬 테스트 계정과 데이터는 공유 환경에 배포하지 않습니다.

## MariaDB

[공용 설치 SQL](../database/schema/install.sql)이 관리자 테이블과 중복 신고 방지 제약을 생성합니다. 로컬 계정은 감사 로그를 조회하고 추가할 수 있습니다.

## 로컬 시연 데이터

**시드 명령은 개인용 DB에만 실행하세요.** 관리자 계정과 합성 데이터를 저장합니다. 공유 환경과 운영 환경에서는 실행하지 마세요.

1. `infra/local`에서 `docker compose up -d --build`로 앱을 시작하세요.
2. `docker compose exec admin-backend python -m tmi_admin.tools.seed_admin`을 실행하세요. 비밀번호는 프롬프트로만 입력하세요.
3. `docker compose exec admin-backend python -m tmi_admin.tools.check_console`로 테이블과 활성 관리자 유무를 확인하세요.

테스트 관리자는 `admin@demo.test`입니다. [시드 도구](../services/admin/backend/tmi_admin/tools/seed_admin.py)는 사용자 1,000명, 운영자 2명, 분석가 1명과 게시글 5,000건, 신고 200건, 기각 100건을 생성합니다. 합성 계정에는 로그인용 비밀번호를 제공하지 않습니다. 동일 관리자가 있으면 건너뛰고 기존 회원과 충돌하면 중단합니다.

## 접속

[관리자 호스트](http://localhost:15174/)에서 운영 계정으로 로그인하세요. Vite 개발 서버에서만 아이디 `admin`이 `admin@demo.test`로 변환됩니다. `POST /api/auth/login`으로 발급받은 관리자 호스트의 세션 쿠키를 사용하며, 세션이 만료되면 로그인 화면을 다시 표시합니다.

## 대시보드

`GET /api/admin/overview`는 한국 시각 오늘의 신규 가입과 작성 수(삭제 포함), 현재 미탈퇴 회원 수, 미처리 신고 건수와 최근 신고 5건을 역할에 맞게 반환합니다. 신고자 정보와 원문은 포함하지 않습니다.

## 일별 통계

`GET /api/admin/stats/{metric}?days=7`은 관리자와 분석가에게 가입(joins) 또는 작성(posts) 수를 반환합니다. 한국 시각 오늘을 포함한 1~30일 동안의 값이며 빈 날짜는 0입니다. 기간과 시간 단위 선택은 아래 공통 기간 API를 사용합니다.

## 회원 조회

`GET /api/admin/users`는 q(핸들·닉네임), status, limit, cursor로 필터링합니다. `GET /api/admin/users/{handle}`은 이메일과 비밀번호를 제외한 운영 정보만 반환합니다. 운영자와 관리자에게만 허용합니다.

## 운영 조치

`POST /api/admin/actions`는 운영자·관리자에게만 허용합니다. UUID 형식의 `Idempotency-Key` 헤더와 target_type, target_id, action_type, reason을 보냅니다. 일반 회원(user) 정지(suspend)는 시간대가 있는 미래 expires_at이 필요하고 기존 세션을 폐기합니다. 해제는 `unsuspend`입니다. 상태 변경, 조치, 감사 이력과 Outbox 기록이 함께 커밋됩니다. 동일 키 재시도는 같은 201 응답을 돌려주고 다른 요청에 재사용하면 409를 반환합니다.

## 게시글 조회

`GET /api/admin/posts`는 q(제목·작성자), status, limit, cursor를 지원합니다. `GET /api/admin/posts/{id}`로 상세를 봅니다. 삭제된 글은 원문·제목을 제외하고 검색어로 찾을 수 없도록 처리합니다.

### 게시글 숨김·복원

`POST /api/admin/actions`에서 `target_type=post`와 게시글 번호, 사유, `Idempotency-Key`를 사용합니다. `hide`는 정상 글을 숨기고 `restore`는 숨김 글을 복원합니다. 삭제 글이나 상태가 이미 바뀐 글은 409로 거절합니다. 작성자는 숨김 상태의 글을 확인할 수 있습니다.

## 게시글 신고 검토

- `GET /api/admin/reports?status=received`에서 신고를 최신순으로 조회합니다. status, limit, cursor를 지원합니다. 신고자 계정은 반환하지 않습니다.
- 기존 사건은 `PATCH /api/admin/incidents/{id}`에 `{"assignee":"me","status":"in_review"}`를 보냅니다. 사건이 없는 사용자 신고는 `POST /api/admin/reports/{id}/review`로 사건을 생성하면서 맡습니다.
- `GET /api/admin/incidents/{id}`는 관련 신고와 처리 이력을 제공합니다. 원문은 `?reveal=true`로 명시적으로 요청하면 감사 로그를 남기고 보여줍니다. 삭제한 원문은 제공하지 않습니다.
- 검토 담당자만 `POST /api/admin/actions`에 incident_id를 포함해 같은 글을 숨기거나(hide, post) 사건을 기각(dismiss, incident)합니다. 연관 신고와 사건은 각각 actioned 또는 dismissed로 함께 종결됩니다.

## 운영 기록

`GET /api/admin/audit`에서 관리자는 전체, 운영자는 본인 기록만 최신순으로 조회합니다. 분석가는 조회할 수 없습니다. actor(담당자 ID 부분 일치), action, target_type, target_id, from(이상), to(미만), limit, cursor 필터를 지원합니다. 시각에는 시간대를 포함합니다. 화면은 담당자와 조치를 필터링하며 상세에서 사유, 전후 상태, 요청 ID를 보여 줍니다. 수정·삭제 API는 제공하지 않습니다.

## 실행과 검증 순서

1. [로컬 실행 안내](../infra/local/README.md)에 따라 `infra/local/.env`를 준비하고 같은 폴더에서 `docker compose up -d --build`를 실행하세요. 새 DB 볼륨에 확정 ERD가 자동 적용됩니다.
2. `docker compose exec admin-backend python -m tmi_admin.tools.seed_admin`을 한 번 실행하고 로컬 전용 비밀번호를 정하세요. 이미 생성한 계정의 비밀번호는 바뀌지 않습니다. 이 계정은 개발 DB에만 두고 공유 서버에 복사하지 않습니다.
3. [관리자 로그인](http://localhost:15174/)에 아이디 `admin`과 입력했던 비밀번호로 로그인하세요. 회원·게시글 검색, 상태 필터와 상세, 신고 검토, 서비스 통계, 운영 기록을 확인합니다. 신고 검토는 게시글·댓글·계정별로 대상을 구분합니다.
4. [관리자 통합 테스트](../tests/backend/tests/admin/test_integration.py)의 개인용 MariaDB 시나리오에는 테스트 모듈과 SNS·관리자 백엔드 패키지가 모두 필요합니다. 이전 예제인 `docker compose exec admin-backend python -m tests.admin.test_integration`은 현재 [기본 Compose](../infra/local/compose.yaml)의 관리자 컨테이너에 테스트와 SNS 패키지가 마운트되지 않아 그대로 실행할 수 없습니다. 사건에 연결된 미처리 시연 신고가 필요합니다. 로그인, 검토 배정, 원문 열람, 숨김과 동일 키 재시도, 감사 기록, 로그아웃을 확인하고 검증 트랜잭션은 롤백합니다.
5. [공통 검사 환경](development-guide.md#로컬-개발)을 준비한 뒤 저장소 루트에서 `python3 scripts/verify.py`로 로컬 검사를 실행하세요. 실행 후 `infra/local`에서 `docker compose stop`으로 종료하면 로컬 DB 볼륨과 계정이 유지됩니다.

## 통합 관제 공통 조건

`GET /api/admin/freshness`는 집계 기준 시각과 최대 지연을 반환합니다. 기록이 없으면 `missing`, 5분 이상 지연되면 `delayed`입니다. 통계 조회는 from(포함)·to(미포함)에 시간대가 있는 시각, granularity(hour/day), compare(previous/day_ago/week_ago)를 사용합니다. 기간은 최대 31일입니다.

### 운영 개요

`GET /api/admin/dashboard`에 관제 공통 기간 조건을 전달합니다. 역할별 카드에서 기간과 비교 조건을 유지한 채 통계 및 신고 화면으로 이동합니다. 회원·미처리 건수는 현재값이며 작성 건수는 기간별입니다.

### 회원·활동 분석

`GET /api/admin/members`에 관제 공통 기간 조건을 전달합니다. 가입·탈퇴와 현재 상태는 업무 DB에서 조회합니다. 활동 지표는 기간 내 마지막 집계, 요일별 히트맵은 같은 시간대의 최대 활동자 수입니다. 로그인 세션을 활동 세션으로 집계하지 않습니다.

### 콘텐츠·상호작용

`GET /api/admin/content`에 관제 공통 기간 조건을 전달합니다. 글·댓글의 생성 추이, 유지된 좋아요와 팔로우 수, 유형별 분석 테이블의 열람·반응 통계를 제공합니다.

`GET /api/admin/content/interest`는 같은 기간 조건으로 게시물 체류 시간 집계(`post_dwell_daily`)를 읽습니다. 하루 단위 집계라 조회 기간에 걸친 한국 시간 날짜를 모두 포함하고, 비교 기간은 쓰지 않습니다. 화면에서는 콘텐츠·상호작용 아래쪽에 표시합니다.

`GET /api/admin/content/surge`는 [Spark 작업](../data-pipelines/transforms/POST_SURGE.md)이 1분마다 쓰는 `post_surge_5m`에서 **최근 1시간에 급증한 글**을 10개까지 읽습니다. 조회 기간과 관계없이 지금을 기준으로 하고, 새로고침할 때 다시 읽습니다. `state`는 `ready`, `quiet`(30분 동안 새 결과 없음), `missing`(결과가 한 번도 없음)입니다. 이용이 적은 것과 집계가 멈춘 것은 구분하지 못합니다.

관심도 표의 기준은 아래와 같습니다.

- **유형별** 노출, 체류 시간, 관심 비율(5초 이상 본 노출), 건너뜀 비율(0.5초 미만), 동영상 완주율
- **게시글 목록(각 10개)** 관심이 높은 글, 관심 비율은 중간보다 높고 노출당 좋아요는 중간 이하인 글, 건너뜀이 많은 글
- 노출이나 재생이 50번보다 적으면 비율은 null이고, 글은 목록에서 뺍니다. 숨기거나 삭제한 글도 뺍니다.
- 여러 날의 체류 시간은 하루 중앙값들을 노출 수만큼 세어 다시 고른 중앙값입니다. 원본 전체의 중앙값과는 조금 다를 수 있습니다.

### 검색·트렌드

`GET /api/admin/keywords`와 검색 순위 CSV(`GET /api/admin/stats/search/export`)는 같은 시간별 자료를 사용합니다. 조회 기간은 1시간의 정수 배수여야 하며 그 외에는 422를 반환합니다. 상대 기간은 마지막 정각까지 경과한 시간을 셉니다. 한국 시간 17시 40분에 직전 완료 1시간을 조회하면 16시 이상 17시 미만을 15시 이상 16시 미만과 비교합니다. 구버전 화면의 16시 40분~17시 40분 요청에도 같은 구간을 적용합니다. 직접 지정은 한국 시간 시작일 0시부터 종료일 다음 날 0시 미만까지입니다.

공개 승인과 시간당 고유 5명 기준을 만족한 검색어 상위 100개를 제공합니다. 비교 기간에 검색 집계 행이 없는 시간이 하나라도 있거나 공개 집계가 없으면 비교값은 `null`입니다. 검색이 없던 시간과 집계 누락을 구분할 수 없으므로 신규·급상승 분류를 보류합니다. 급상승은 비교 기간 10건 이상, 순증 5건 이상입니다.

분석가와 관리자는 검색어별 품질을 함께 조회합니다. 순위와 비교는 기존 `search_hourly`의 `volume`과 `empty`를 유지합니다. 품질은 같은 시간·검색어의 `search_quality_hourly`를 연결하고, 기간 합계로 비율을 계산한 뒤 백분율 소수점 한 자리로 반올림합니다.

| 항목 | 계산 기준 |
| --- | --- |
| 무결과율 `zero_rate` | 결과 없는 검색 수 `quality_zero_results` ÷ 정상 검색 수 `quality_searches` |
| 클릭률 `click_rate` | 10분 안에 클릭한 검색 수 `clicked_searches` ÷ 결과가 있는 검색 수 |
| 검색 후 반응률 `reaction_rate` | 클릭 후 30분 안에 같은 글에 반응한 검색 수 `reacted_searches` ÷ 클릭한 검색 수 |

검색 10건 중 무결과가 2건이고 4건의 검색에서 5번 클릭하고 1건에서 반응했다면 무결과율은 20%, 클릭률은 50%, 검색 후 반응률은 25%입니다. `clicks`는 5입니다. 분모가 0인 비율은 `null`이고 분모가 양수이며 분자가 0인 비율은 0%입니다.

현재 기간에 해당 검색어의 순위 집계가 있는 시간마다 품질 값이 있어야 합니다. `quality_state`는 모두 확정이면 `final`, 하나라도 잠정이면 `provisional`입니다. 한 시간이라도 품질 자료가 빠지면 `missing`, 품질 표가 미설치이거나 조회에 실패하면 `error`입니다. 두 경우 모두 품질 전용 필드는 `null`이며 기존 화면과 CSV 호환을 위해 `zero_rate`와 `clicks`는 순위 집계에서 가져옵니다. 이때 `clicks`를 실제 클릭 수로 표시하지 않습니다.

### 전환·리텐션

`GET /api/admin/retention`에 관제 공통 기간 조건을 전달합니다. 가입 후 기간 내 첫 글 작성 전환은 업무 DB에서 집계합니다. KST 가입일별 D1·D7·D30은 retention_cohort의 확정값만 표시합니다. activity_hourly의 dimension=all인 마지막 동일 구간의 funnel_signup, funnel_view, funnel_create, funnel_react 고유 인원만 함께 표시합니다. 이 값과 재방문율은 [Spark 배치](../data-pipelines/transforms/README.md)가 채웁니다. GET /api/admin/stats/{metric}/export는 관리자·분석가에게만 joins, posts, comments, retention, traffic, search 집계 CSV를 제공합니다. 검색어 원문과 사용자 정보는 제외합니다.

## 관제 화면 통합 확인

[안전 관제와 권한 관리](admin-safety.md)에서 신고·이의제기·탐지 정책의 상세 조건을 확인합니다. 기본 관제 메뉴는 개요 1개, 서비스 통계 5개, 안전 관제 4개와 운영 관리 3개로 구성합니다. [인프라 화면 2개](../infra/monitoring/README.md)는 Grafana에서 별도 관리합니다. 기능 설정에 따라 [계정 성장 분석](design/creator-growth-admin-api.md) 메뉴도 표시됩니다.

- 관리자와 운영자만 `GET /api/admin/queue-counts`에서 미처리 신고와 이의제기, 미종결 콘텐츠·이상 행동 사건 수를 읽습니다. 메뉴와 알림에서 같은 건수를 사용합니다.
- 버전이 있는 탐지 사건은 현재 글 또는 댓글이 수정됐으면 상세에 changed를 반환합니다. 원문 열람과 기존 근거에 따른 숨김·경고를 막고 기각만 허용합니다.
- 기간·비교·단위는 통계 화면 사이에서 유지합니다. 상단 기준 시각은 KST이며 업무 DB 지표와 이벤트 집계 주기가 다릅니다. 집계가 없으면 미집계, 최근 집계 시각 또는 보고된 지연이 5분을 넘으면 지연으로 표시합니다.

### 개인용 통계 시연

개인용 Compose에 최초 시연 계정을 준비한 직후에만 선택적으로 실행합니다. `infra/local`에서 아래 명령을 실행하면 로컬 전용 표시와 함께 집계 샘플이 한 번 추가됩니다. 앱 계정에는 분석 DB 쓰기 권한이 없습니다.

```sh
{ printf '%s\n' 'SET @local_console=1;'; cat console-preview.sql; } | docker compose exec -T db sh -c 'MYSQL_PWD="$MARIADB_ROOT_PASSWORD" mariadb --default-character-set=utf8mb4 -u root tmi'
```

이 SQL은 시연 계정 수와 초기 데이터, 빈 집계 테이블을 확인합니다. 기존 통계가 있으면 중단합니다. 활동자와 D1·D7·D30의 방문은 시연 회원이 해당 날짜에 글을 작성한 경우만 셉니다. 활동은 시간별 집계이고 DAU·WAU·MAU는 실행일을 포함한 1·7·30일입니다. 검색과 퍼널은 UI 확인용 합성값입니다. 마지막 집계는 고정된 시연 자료이며 실시간으로 갱신되지 않습니다. 이 자료는 실제 이벤트 분석에 사용할 수 없습니다. 배치·스트리밍과 연결하려면 시연 자료가 없는 별도 DB를 사용합니다.
