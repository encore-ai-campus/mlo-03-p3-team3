# 계정 성장 분석 Phase 6 · 관리자 API 계약

[관리자 OpenAPI](http://localhost:18001/docs)에서 `/api/admin/creators` 경로를 확인하세요. [기능 설정](../../services/admin/backend/tmi_admin/core/config.py)의 `CREATOR_GROWTH_ENABLED` 기본값은 `false`입니다. 비활성 상태에서는 권한과 입력이 유효해도 `404`를 반환합니다.

| [라우터](../../services/admin/backend/tmi_admin/modules/admin/creators/router.py) | 허용 역할 | 요청과 응답 |
| --- | --- | --- |
| `GET /api/admin/creators`, `GET /api/admin/creators/{author_id}` | 관리자·운영자·분석가 | 목록과 작성자별 상세를 조회합니다. 상세 기간은 1~12주이며 기본 12주입니다. |
| `GET /api/admin/creators/reviews` | 관리자·운영자·분석가 | `week`와 `author_id` 중 하나 이상을 지정하세요. 분석가에게는 심사 메모와 심사자 정보가 `null`입니다. |
| `POST /api/admin/creators/{author_id}/reviews` | 관리자·운영자 | `Content-Type: application/json`과 `Idempotency-Key` 헤더 하나가 필요합니다. 새 기록은 `201`, 동일 요청의 재시도는 `200`과 `ReviewResponse`를 반환합니다. |

심사 요청에는 `week_start`, `decision`, `expected_publication_id`, `expected_review_id`를 포함하세요. 첫 심사라면 `expected_review_id`에 `null`을 보내세요. 보류(`held`) 사유는 `note`에 적으세요. [요청·응답 스키마](../../services/admin/backend/tmi_admin/modules/admin/creators/schemas.py)에 필드별 제약이 있습니다.

## 설계 근거

- ID TMI-CRG-P6-001 · 2026-12-30 · 상태 **설계 승인** · CRG-F2/F3 · 운영 후보 기본값 미결
- [Phase 5 제공 표](creator-growth-admin-serving.md) · [소유자 결정](creator-growth-pipeline.md#phase-56-소유자-결정-2026-12-30)
- [화면 PR #508](https://github.com/encore-ai-campus/mlo-03-p3-team3/pull/508)의 [c4f0be3 초안 typedef와 재시도 코드](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/c4f0be3bb8889edb4f4bcd0f9c896b7fb8310c61/services/admin/frontend/src/api/admin/creators.js), `creatorsMock.js`, 화면 구성을 기준으로 계약 차이를 정리했다. 해당 화면 PR은 이후 `develop`에 병합됐다.

## 1. 공통 계약

KST 월요일 00:00 포함부터 다음 월요일 00:00 직전까지를 `week_start`로 표현한다. `week`·`until`·`week_start`는 월요일인 `YYYY-MM-DD`만 수용하며 현재 진행 중인 주와 미래 주는 422다. 예외로 현재 진행 중인 주에 [손 실행 미리 보기](../../data-pipelines/transforms/CREATOR_WEEKLY.md#마감-전-잠정-주-미리-보기---preview-week-end-손-실행-전용)로 게시된 잠정 주가 있으면 그 주만 받는다(#630). 잠정 주라 심사는 409 `CREATOR_WEEK_PROVISIONAL`이다. 기준 주 생략 시 KST에서 직전에 끝난 주를 선택한다. 조회 보존 범위에서 미게시 주는 성공 응답의 상태로 구분한다.

표의 모든 응답 키는 항상 포함한다. `?`형은 JSON `null`을 허용한다. ID와 게시 번호는 양의 `BIGINT UNSIGNED`를 선행 0 없는 **십진 문자열**로 표현한다. JavaScript에서 ID의 정밀도를 유지한다. 횟수와 주 수는 JSON 정수, 비율은 소수점 이하 4자리 **문자열**이다(예 `"0.0533"`, `"1.2500"`). 계산·비교는 Decimal로 하고 API에서 단위 변환을 하지 않는다. 시각은 ISO 8601 UTC 밀리초 `…Z`로 반환한다. 데이터는 [Phase 5 NULL 규칙](creator-growth-admin-serving.md#creator_weekly)을 따르며 `0`·`false`·`null`을 구분한다.

| 형식 | 전체 필드 |
| --- | --- |
| `WeekPublication` | `week_start:date`, `publication_state:"unpublished"\|"provisional"\|"final"`, `is_final:boolean?`, `publication_id:id?`, `metric_version:string?`, `computed_at:timestamp?`, `quality_warning:{checks:{check_id:string,severity:"warning",status:"fail"\|"error"}[]}?`. 미게시 시 날짜·상태 외 모두 NULL, 게시 후 `is_final`은 상태와 일치, 경고가 없으면 `quality_warning:null`. |
| `AuthorDisplay` | `author_id:id`, `author_handle:string?` 최대 20자, `author_nickname:string?` 최대 30자. 현재 `tmi.users.handle`과 `tmi.profiles.nickname`을 LEFT JOIN한다. 탈퇴·미존재 회원은 두 값 NULL, 프로필만 없으면 닉네임 NULL. 화면은 남은 이름 또는 `계정 {id}`를 표시한다. |
| `CreatorWeek` | `WeekPublication`의 `week_start`, `publication_id`, `is_final`, `metric_version`, `computed_at`(지표 행에서는 모두 필수) 및 `AuthorDisplay`. 필수 정수 `post_count`, `hidden_post_count`, `received_exposure_count`, `received_view_count`, `viewer_count`, `received_like_count`, `received_bookmark_count`, `received_comment_count`, `received_follow_count`, `engagement_up_streak_weeks`, `active_week_count_8w`, `history_week_count`. NULL 허용 정수 `follower_count`, `lost_follower_count`, `follower_net`, `sanction_count`, NULL 허용 비율 `engagement_rate`, `engagement_change_ratio`, NULL 허용 불리언 `is_suspended`, `is_virtual`. `latest_review_id:id?`, `review_state:"unreviewed"\|"approved"\|"held"\|"stale"`. 최신 심사 당시와 지표·상태·지표 버전이 달라졌으면 최신 ID를 유지하고 `stale`(심사 근거 변경)을 표시. |
| `CreatorReview` | `id:id`, `author_id:id`, `week_start:date`, `decision:"approved"\|"held"`, `note:string?`, `reviewer_id:id?`, `reviewer_label:string?` 최대 20자, `publication_id:id`, `metric_version:string`, `metric_computed_at:timestamp`, `created_at:timestamp`, `is_current:boolean`. 분석가 응답에서 메모·심사자 ID·표시는 NULL. 운영자·관리자에게 현재 심사자 핸들을 표시하고, 탈퇴·미존재 시 표시값만 NULL. `is_current`는 조회 시 최신 심사이고 현재 지표 행이 존재하며 판단 근거가 같으면 true. 이전 승인·보류의 `decision`은 보존한다. POST 응답에서는 기록 당시 값인 true를 반환. |

### 권한과 오류

관리자 [main.py](../../services/admin/backend/tmi_admin/main.py) → [admin/router.py](../../services/admin/backend/tmi_admin/modules/admin/router.py) → 신설 `admin/creators/router.py`에서 [access.py](../../services/admin/backend/tmi_admin/modules/admin/access.py)의 의존성을 재사용한다. GET 3개는 `Staff`(admin/operator/analyst), POST는 `Operator`(admin/operator). 정지된 직원은 거절한다. 현재 `/api/admin/access`는 세 역할 모두 `overview`를 받으며 `statistics`는 admin/analyst에만 있다. 기존 세션 인증과 [Origin 검사](../../services/admin/backend/tmi_admin/common/middleware.py)를 쓰고 JSON과 명시적 멱등 헤더를 요구한다. 클라이언트가 심사자를 지정할 수 없다. 모든 응답 `Cache-Control: no-store`, 정확한 타입·길이 검증과 바인딩 쿼리를 적용한다.

| HTTP | 코드 | 조건 |
| --- | --- | --- |
| 401 / 403 | `AUTH_REQUIRED` / `FORBIDDEN` | 미인증·세션 만료 / 역할·정지 등 인가 거부. |
| 404 | `NOT_FOUND` | 상세의 비가시·누락 계정, 새 심사 요청의 서비스 대상 아님 또는 게시된 주의 지표 행 없음. |
| 409 | `CREATOR_WEEK_UNPUBLISHED`, `CREATOR_WEEK_PROVISIONAL` | 새 심사 요청의 주가 미게시이거나 잠정. |
| 409 | `CREATOR_PUBLICATION_CHANGED`, `CREATOR_REVIEW_CHANGED` | 새 심사 요청의 게시 번호나 최신 심사 ID가 화면에서 확인한 값과 불일치. |
| 409 | `CREATOR_CURSOR_STALE`, `IDEMPOTENCY_CONFLICT` | 목록 조회 중 게시 교체·커서 만료 / 같은 키를 요청 내용 또는 심사자가 다르게 재사용. |
| 422 | `INVALID_CREATOR_REQUEST`, `INVALID_CURSOR` | 경로·주·범위·불리언·enum·본문·헤더 검증 오류 / 커서 형식·길이·조건·위치 오류. |
| 503 | `SERVICE_UNAVAILABLE` | DB·필수 저장소 연결 장애 또는 제한된 내부 재시도 후 잠금 실패. DB 장애와 자료 미게시는 다른 화면 상태다. |

프로젝트의 [`AppError` 형식](../../services/admin/backend/tmi_admin/core/errors.py)을 사용한다. 이 라우터의 입력 검증 오류도 `detail`·`code`로 변환하여 메모·입력 원문을 직렬화하지 않는 방안을 제안한다. 미들웨어가 반환하는 기존 오류도 유지한다. 예시 `{"detail":"확정된 주의 자료만 심사할 수 있습니다.","code":"CREATOR_WEEK_PROVISIONAL"}`.

## 2. 조회 엔드포인트

### GET /api/admin/creators

| 쿼리 | 입력 |
| --- | --- |
| `week` | 선택. 생략 시 직전에 끝난 주. |
| `sort` | `consistency`(기본), `engagement_change`, `follower_net`. |
| `min_active_weeks` | 선택 정수 0..8. 명시한 값이 서버에 설정된 기본값보다 우선한다. 생략 시 서버 설정을 사용하고, 설정이 없으면 0(활동 주 필터 해제)을 적용한다. 운영 기본값은 운영 데이터 확인 뒤 결정한다. |
| `hide_sanctioned` | `true\|false`, 기본 false. true이면 그 주에 확인된 `sanction_count>0` 또는 `is_suspended=true`를 숨긴다. 원천이 NULL인 항목은 계속 표시하고 미상으로 표시한다. 숨긴 글 수는 이 필터에 사용하지 않는다. |
| `limit`, `cursor` | 1..50 기본 20, 불투명 ASCII 문자열 최대 1024자. 첫 페이지는 생략. |

응답 200은 `WeekPublication`에 `preview_week:date?`(현재 진행 중인 주에 게시된 잠정 주의 월요일, 없으면 `null`), `applied_filters:{min_active_weeks:int,hide_sanctioned:boolean}`, `summary:{author_count:int,candidate_count:int,approved_count:int,held_count:int}?`, `items:CreatorWeek[]`, `next_cursor:string?`를 더한다. 화면은 적용된 필터를 표시한다. `author_count`는 그 주 게시된 전체 행 수, `candidate_count`는 이번 요청에 적용된 필터를 통과한 전체 수다. 승인·보류는 그 집합의 최신 결정 중 현재 지표에 대응하는 건수다. 근거가 바뀐 기존 결정은 이력에 남기고 현재 지표의 승인·보류 카드에는 합산하지 않는다. 카드 수치는 페이지 제한 전 집합에서 센다. 경고는 주 단위이며 필터 무관하다. 다른 페이지에서 심사 수와 표의 현재 결정은 그 요청 시점 값으로 갱신될 수 있다.

정렬은 `consistency`가 활동 주 내림차순 → 상승 연속 주 내림차순 → ID 오름차순이다. 나머지 정렬은 각각 변화 배수 또는 signed 순증 내림차순 → ID 오름차순이다. 두 정렬의 NULL은 숫자 뒤에 두고 NULL 구간은 ID 오름차순이다. 검색은 keyset이고 `limit+1`로 다음 위치를 정한다. 기존 [페이지네이션](../../services/admin/backend/tmi_admin/core/pagination.py)의 제한·오류를 재사용하고 커서에는 종류·정규화 주/정렬/적용한 필터/limit·게시 번호·발급 시각·NULL 여부와 마지막 키를 담는다. 커서는 인가 권한이 없으며 서버가 쿼리 조건·범위·타입과 실제 앵커 행을 검증한다. 15분 뒤에는 409, 같은 주가 재게시되면 409로 첫 페이지부터 다시 조회한다. 서버 기본값 변경 등으로 적용 조건이나 정렬이 달라진 커서는 422다. 세션 인가는 모든 페이지에서 재확인한다.

예시 `GET /api/admin/creators?week=2027-01-04&min_active_weeks=6&sort=follower_net&limit=20`은 잠정 검토값인 최근 8주 중 6주를 요청으로 명시한 경우다. 필터를 해제하려면 `min_active_weeks=0`을 보낸다.

#515 구현의 잠정 설정 `CREATOR_MIN_ACTIVE_WEEKS` 기본값은 6이다. 필터를 끄는 환경에서는 명시적으로 0을 설정한다. `CREATOR_GROWTH_ENABLED`의 기본값은 0이다. 0이면 access 응답에서 섹션이 빠지고 기능 API는 404를 반환한다. 031 적용, Gold 게시 검증과 화면의 실제 API 전환을 마친 슬롯에서만 1로 연다.

```json
{
  "week_start": "2027-01-04",
  "publication_state": "final",
  "is_final": true,
  "publication_id": "2",
  "metric_version": "crg-1",
  "computed_at": "2027-01-17T21:30:00.000Z",
  "quality_warning": {"checks": [{"check_id": "DQ-CR03", "severity": "warning", "status": "fail"}]},
  "preview_week": null,
  "applied_filters": {"min_active_weeks": 6, "hide_sanctioned": false},
  "summary": {"author_count": 1, "candidate_count": 1, "approved_count": 0, "held_count": 0},
  "items": [
    {
      "week_start": "2027-01-04", "publication_id": "2", "is_final": true,
      "metric_version": "crg-1", "computed_at": "2027-01-17T21:30:00.000Z",
      "author_id": "9007199254741091", "author_handle": "week_writer", "author_nickname": "주간 작성자",
      "post_count": 3, "hidden_post_count": 0,
      "received_exposure_count": 150, "received_view_count": 40, "viewer_count": 38,
      "received_like_count": 5, "received_bookmark_count": 1, "received_comment_count": 2,
      "received_follow_count": 3, "lost_follower_count": 1, "follower_count": 20, "follower_net": 2,
      "engagement_rate": "0.0533", "engagement_change_ratio": "1.2500",
      "engagement_up_streak_weeks": 2, "active_week_count_8w": 6, "history_week_count": 8,
      "sanction_count": 0, "is_suspended": false, "is_virtual": true,
      "latest_review_id": null, "review_state": "unreviewed"
    }
  ],
  "next_cursor": null
}
```

예시 `GET /api/admin/creators?week=2027-01-11`은 활동 주 기본값이 설정되지 않은 환경의 미게시 응답이다.

```json
{"week_start":"2027-01-11","publication_state":"unpublished","is_final":null,"publication_id":null,"metric_version":null,"computed_at":null,"quality_warning":null,"preview_week":null,"applied_filters":{"min_active_weeks":0,"hide_sanctioned":false},"summary":null,"items":[],"next_cursor":null}
```

검증된 빈 주는 게시 번호와 시각을 갖고 요약 4개가 모두 0이다. 필터로 빈 결과가 되면 `candidate_count`는 0이고 `author_count`는 원래 값을 유지한다. 보존 범위를 지난 주는 `404 NOT_FOUND`다.

### GET /api/admin/creators/{author_id}

양의 문자열 ID, `until`(포함, 기본 직전에 끝난 주), `weeks`(1..12, 기본 12)를 받는다. `until-(weeks-1)*7일`부터 `until`까지 달력 주다. 주별 게시 상태의 범위와 희소 계정 지표를 각각 오름차순 반환한다. 보존 범위 전에 걸친 날짜는 응답에서 제외하고 첫 주·마지막 주를 반환한다. `until` 자체가 범위 밖이면 404다. 현재 회원 계정이 있거나 보존 중인 작성자 지표가 있을 때 상세를 제공한다. 알려진 비회원·탈퇴 계정은 404, 회원은 해당 기간 지표가 없어도 200이다. 회원 정보가 삭제된 보존 지표의 이름은 NULL이며 [제공 표 보존·삭제 절차](creator-growth-admin-serving.md#4-보존과-삭제)를 따른다.

200은 `AuthorDisplay`, `from_week:date`, `until_week:date`, `publications:WeekPublication[]`, `weeks:CreatorWeek[]` 전체다. 각 행에서 정의 버전을 읽으므로 서로 다른 주의 지표 버전을 상단 단일 값으로 표현하지 않는다. 심사 이력은 세 번째 GET에서 조회한다.

예시 `GET /api/admin/creators/9007199254741091?until=2027-01-11&weeks=1`의 게시됐으나 활동 행이 없는 경우다.

```json
{
  "author_id":"9007199254741091","author_handle":"week_writer","author_nickname":"주간 작성자",
  "from_week":"2027-01-11","until_week":"2027-01-11",
  "publications":[{"week_start":"2027-01-11","publication_state":"provisional","is_final":false,"publication_id":"1","metric_version":"crg-1","computed_at":"2027-01-17T21:30:00.000Z","quality_warning":null}],
  "weeks":[]
}
```

### GET /api/admin/creators/reviews

`week:date`·`author_id:id` 중 하나 이상 필수. 둘 다 있으면 교집합이다. `limit=20`(1..50)과 `cursor`(최대 1024자)를 지원한다. 200 응답은 `{items:CreatorReview[], next_cursor:string?}`이다. 보존 중인 이력은 주 지표가 사라져도 조회할 수 있다. 일치 행이 없으면 빈 목록이다. 고정 정렬 `id DESC`에서 마지막 ID 미만을 조회하며 형식·필터·크기·앵커를 확인한다. 커서는 15분 유효하다. 그동안 새로 완료된 건은 새로고침으로 확인한다. 커서 이전 요청에서 지표가 재게시되어도 이력 순서는 유지되고 `is_current`는 호출 시점에 판단한다. 라우터에서 정적 `/reviews` 경로를 `/{author_id}` 앞에 등록한다.

예시 `GET /api/admin/creators/reviews?author_id=9007199254741091&limit=20`의 관리자 응답이다.

```json
{
  "items":[{"id":"57","author_id":"9007199254741091","week_start":"2027-01-04","decision":"held","note":"다음 심사에서 조치 이력을 확인합니다.","reviewer_id":"14","reviewer_label":"tmi_operator","publication_id":"2","metric_version":"crg-1","metric_computed_at":"2027-01-17T21:30:00.000Z","created_at":"2027-01-18T02:00:00.000Z","is_current":false}],
  "next_cursor":null
}
```

## 3. POST /api/admin/creators/{author_id}/reviews

인증·권한을 확인한 세션이 `Content-Type: application/json`과 `Idempotency-Key`(소문자 정규 UUID v4, 36자)를 보낸다. 본문은 `week_start:date`, `decision:"approved"\|"held"`, `note:string?`(선택, trim 후 500자, 보류 1자 이상, 승인에서 생략·NULL·공백은 같은 값), `expected_publication_id:id`, `expected_review_id:id?`(필수 키, 초기에는 NULL)다. 알 수 없는 키는 거부한다. 첫 기록 201, 같은 정규 요청의 재시도 200으로 같은 행을 반환한다. 후보 필터는 탐색을 위한 조건이다. 작성자 주 지표가 존재하고 확정인 경우에만 심사하며 제재·정지·활동 기준은 판단에 참고하도록 표시한다.

예시 `POST /api/admin/creators/9007199254741091/reviews`, `Idempotency-Key: 0d3a89ad-c5b7-4d87-89ec-a8bcb134ddfe`

```json
{"week_start":"2027-01-04","decision":"held","note":"다음 심사에서 조치 이력을 확인합니다.","expected_publication_id":"2","expected_review_id":null}
```

201 응답 예시다.

```json
{"id":"57","author_id":"9007199254741091","week_start":"2027-01-04","decision":"held","note":"다음 심사에서 조치 이력을 확인합니다.","reviewer_id":"14","reviewer_label":"tmi_operator","publication_id":"2","metric_version":"crg-1","metric_computed_at":"2027-01-17T21:30:00.000Z","created_at":"2027-01-18T02:00:00.000Z","is_current":true}
```

1. 먼저 저장된 멱등 키를 조회한다. 심사자, 경로 ID, 주, 결정, 정규화 메모, 예상 게시 번호·심사 ID가 모두 같으면 최초 결정의 저장값을 반환한다. 심사자 표시값은 현재 계정에서 읽으므로 이름 정정·삭제 후 달라질 수 있다. `is_current:true`는 POST가 기록한 순간을 뜻한다. 현재 상태는 GET으로 확인한다. 타 심사자가 쓴 키 또는 다른 본문이면 409와 일반 오류만 반환한다.
2. 새 키는 게시 주 행을 `FOR UPDATE`로 잠그고 커밋된 자료와 키를 재검사한다. 서비스 대상 회원 존재 여부(정지 포함, 탈퇴 제외), 미게시·잠정, 해당 주 지표 행, 게시 번호, 최신 심사 ID를 순서대로 검사한다. 새 결정은 이전 행을 남기고 이력을 추가한다. 같은 주·대상의 동시 요청은 같은 `expected_review_id`로 하나만 성공하고 나머지는 409. 게시 작업과 심사는 같은 주 잠금 순서를 쓴다. 전역 키가 다른 주에서 충돌하면 유일 제약 실패를 롤백하고 새 읽기에서 완료 행을 확인한다.
3. 심사와 함께 [기존 audit 헬퍼](../../services/admin/backend/tmi_admin/modules/admin/actions/service.py)를 사용한다. `action="creator.review"`, `target_type="user"`, `target_id=author_id`, 세션 `actor_id`, 미들웨어 `request_id`, `before_state/after_state`의 심사 ID·결정·주·게시 번호·지표 버전·계산 시각을 기록한다. 최초의 before는 `{}`다. `reason`에는 고정 승인/보류 설명을 담고 원문 메모는 심사 표에만 둔다. 감사 로그 쓰기가 실패하면 심사도 롤백한다. 반복·충돌은 새 감사 행을 만들지 않는다. 기존 감사 API는 관리자 전체·운영자 본인·분석가 접근 불가를 유지한다.
4. 타임아웃·네트워크 유실·503은 같은 정규 입력·키로 결과를 확인한다. 409의 게시·심사 충돌은 GET으로 새 근거를 보고 다시 확인을 받은 경우만 새 키로 제출한다. 멱등 재현은 심사 보존 기간 내에 보장한다. 이미 만료된 기준 주의 신규 요청은 거절한다. 승인·보류는 결정을 기록하는 것으로 끝난다.

## 4. Draft #508 항목별 응답과 적응

아래 표는 기존 화면 PR의 13개 질문에 대한 계약과 후속 화면 작업을 정리한다.

| #508 번호 | 계약과 근거 | 후속 화면 적응 |
| --- | --- | --- |
| 1. access | Staff 세 역할에 `creators` 섹션을 추가한다. 기존 `statistics`에는 운영자가 없고 `overview`는 기능 준비를 나타내지 못한다. 권한은 서버 `Staff/Operator`로 검사한다. | 메뉴 기준을 새 섹션으로 바꾸고 API가 준비된 슬롯에서 노출한다. |
| 2. summary/quality_warning | 전체·적용 필터에 따른 후보·현재 승인·보류를 서버 집계하고 게시 경고를 `checks`로 제공한다. 게시 여부는 빈 목록과 분리한다. | 모의 목록의 2개 카드를 4개 서버 집계로 바꾸고 적용한 필터를 함께 표시한다. 미게시·경고·오류 처리를 추가한다. |
| 3. handle/nickname | 현재 `users.handle`·`profiles.nickname`의 제한된 조인. 설치 SQL상 두 값은 각기 다른 테이블에 있다. | 옵셔널 typedef를 nullable로 바꾸고 탈퇴·미존재/프로필 미등록 표시 처리. |
| 4. 후보 기본 | **운영 기본값 미결.** 요청 또는 서버 설정에서 활동 주 임계값을 정한다. 6/8주는 잠정 검토값이다. 이전 로컬 측정에서 110명 중 90명이 해당했다. 연속 상승은 정렬에만 쓴다. | 서버 기본값을 쓰려면 생략하고, 필터 해제는 0을 명시한다. 적용값과 후보 수는 같은 응답에서 읽는다. |
| 5. hide_sanctioned | 해당 주 제재 >0 또는 정지 true만 숨김. 숨긴 글은 독립 지표이고 원천 미상은 그대로 표시한다. | 표의 NULL 표시와 필터 도움말을 맞춘다. |
| 6. NULL/동점/커서 | 꾸준함 2차 상승 주, 모든 최종 동점 ID 오름차순. 값 NULL은 뒤로. 게시 번호에 묶어 순서 변경을 감지한다. | 정렬을 서버에 맡기고 409 시 첫 페이지로 복귀. ID를 Number로 변환하지 않는다. |
| 7. until/weeks | `until` 포함, 기본 최근 마감 주, `weeks=1..12`. 행과 게시 상태를 분리한다. | 선택한 목록 주를 상세 요청에 넘기고 `publications`로 미게시·활동 없는 주를 구분한다. |
| 8. 계정 이력/페이지/심사자 | `week`와 `author_id`, 둘 중 하나 이상으로 이력 조회. 커서, 심사자 핸들, 분석가 개인정보 제한. | 선택 주/계정 전체 이력 및 더 보기, `is_current`와 공개 범위 표시를 추가한다. |
| 9. 잠정 주 | 확정 주만 심사한다. 재집계로 판단 근거가 바뀌면 이전 결정은 이력에 유지하고 근거 변경을 표시한다. | 잠정 버튼 비활성 및 서버 409 대응. 재집계 시 기존 결정과 근거 변경 표시를 함께 보여 준다. |
| 10. POST/메모/멱등 | 보류 메모 필수, 승인 선택. 기대 게시 번호와 최신 심사 ID 필요. 다른 심사자·본문의 같은 키는 409. | 새 필드를 보내고 재시도 시그니처에 포함한다. 키 캐시는 화면 이탈 이후 알려진 기존 한계를 검증하고 불명확 결과는 동일 요청으로 재전송한다. |
| 11. DECIMAL | 4자리 문자열을 고정한다. 비율 문자열과 표시용 숫자의 책임을 분명히 한다. | typedef는 문자열, 차트 변환만 Number 사용. ID는 문자열로 유지한다. |
| 12. NULL | 선택 원천 미상, 낮은 노출, 비교 불가, 활동 없는 행/미게시 주의 차이를 정의한다. | 선택 원천 NULL·기간 결측·측정 0을 서로 다른 텍스트/표 상태로 처리한다. |
| 13. 감사·라벨 | `creator.review`에 주·이전/다음 결정·판본을 남긴다. 감사 쓰기 실패는 심사 실패다. | [format.js](../../services/admin/frontend/src/views/admin/format.js), [audit.js](../../services/admin/frontend/src/views/admin/audit.js), [audit.vue](../../services/admin/frontend/src/views/admin/pages/audit.vue)의 실제 라벨·필터·역할 표에 반영. |

## 5. 남은 결정과 검증 사례

| 구현 전 확인 | 내용 |
| --- | --- |
| 보상 후보 운영 기본값 | 운영 데이터의 활동 주 분포와 후보 규모를 확인한 뒤 소유자가 결정한다. 6/8주는 잠정 검토값으로 남긴다. |
| Gold 연동 | Phase 4의 확정 완료 조건, 롤링 정의, `db_daily` 사본 시각 오차와 `clean.users` 전환 및 조치 사본 보존 범위를 확인한다. 필수 원천이 미준비이면 기존 게시를 유지한다. |
| 스키마 적용 | 승인된 설계를 후속 PR에서 구현한다. 031은 미예약 후보이며 운영 적용은 소유자에게 별도 승인받는다. |

다음은 구현 PR의 합성 데이터 검증 계획이다.

| 입력/상황 | 통과 기준 |
| --- | --- |
| KST 월요일 00:00 경계와 지연 | 직전 1ms와 정확한 경계가 다른 주에 들어간다. M+7 배치 시각 도래만으로 확정하지 않는다. 마지막 허용 이벤트·중요 DQ 반영 후 게시 ID가 한 번 증가하고 동일 재시도에도 유지된다. |
| 미게시·완료 0행·필터 0·DB 장애 | 미게시 200/null, 0행 게시 200/0, 필터 결과 0과 양의 전체 수, 장애 503을 각각 구분한다. 상세에서 게시된 주의 작성자 행 결측과 미게시 주의 상태가 분리된다. |
| 후보 설정과 요청값 우선순위 | 미설정 환경에서 생략은 해제, 설정한 환경에서 생략은 해당 설정을 따른다. 명시한 0과 양의 임계값이 각각 서버 설정을 덮어쓴다. 응답의 적용값·후보 수·카드가 같은 조건을 사용한다. |
| 가상 회원, 쌍 중복, 광고·운영자 및 경계값 | 가상/일반 동일 집계. 동일 회원·글 좋아요 반복 1, 광고/운영자·자기 반응 제외, 광고주 일반 글 포함. 노출 99는 NULL, 100/반응 0은 `"0.0000"`. 비회원 노출 및 상세면 노출 제외. |
| 쿼리 동점·NULL·정정 | 세 정렬의 끝·처음 연결에 중복과 누락이 없다. 음수 순증→NULL, ID 2^53 초과 직렬화, 제재 미상 필터를 확인한다. 중간에 게시 ID가 바뀌면 옛 커서 409, 필터를 바꾸고 재사용하면 422. |
| 역할·유효성 | member/ad_manager는 거절, analyst는 세 GET 허용·POST 거절·민감 필드 NULL, 정지 직원 거절, 잘못된 주·ID·키·메모는 422. |
| 두 심사·전역 키 경합·응답 유실 | 같은 기대 ID의 다른 키 두 요청은 201 한 건·409 한 건. 같은 정규 요청 키의 동시 제출·504 후 재시도는 한 결정·한 감사 행, 타 심사자와 다른 본문의 같은 키는 양쪽 모두 409. 감사 삽입 실패 시 양쪽 0행이다. |
| 과거 심사와 정정/삭제 | 2번 판 심사 뒤 3번 판에서 작성자의 지표 변경/제거 시 기존 `decision`과 `metric_snapshot`을 보존하고 `is_current=false`로 표시한다. 같은 근거 지표를 새 번호로 재게시하면 변경 표시를 붙이지 않는다. 2번 판 기준 새 POST는 409(또는 대상 제거 시 404)이며 다른 주의 심사에는 영향이 없다. |
| 게시 중단과 복구 | DELETE 직후 실패·INSERT 중간 실패·커밋 응답 유실에 대해 API는 완전한 이전판 또는 새판만 읽는다. 무결성 검사를 못 한 판은 이전판을 유지하고 실패 실행 기록을 남긴다. |
| 보존·삭제·설치 호환 | 지표 365일 후 삭제 및 백필 차단, 승인된 심사·감사 만료 일정, 탈퇴 후 이름 비노출, 감사 쓰기 권한으로 UPDATE/DELETE 거부. 격리 MariaDB의 빈 설치/030 업그레이드와 구·신 API 슬롯 공존을 각각 검증한다. |

후속 파일은 새 `services/admin/backend/tmi_admin/modules/admin/creators/{router,schemas,service,models}.py`, 기존 `admin/router.py`, `services/admin/frontend/src/api/admin/creators.js` 및 [#508 화면 구성](https://github.com/encore-ai-campus/mlo-03-p3-team3/pull/508/files), 새 `tests/backend/tests/admin/test_creators.py`, 기존 `services/admin/frontend/tests/unit/admin-creators.test.js`를 기준으로 삼는다. OpenAPI와 실응답, 권한별 필드 제외, 프론트 목록·상세·심사를 구현 PR에서 대조한다.
