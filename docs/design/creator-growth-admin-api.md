# 계정 성장 분석 Phase 6 · 관리자 API 계약

- ID TMI-CRG-P6-001 · 2026-12-30 · 상태 **제안** · CRG-F2/F3
- [Phase 5 제공 표](creator-growth-admin-serving.md) · [파이프라인 §5](creator-growth-pipeline.md#5-관리자-제공-표와-api-phase-56-승인-대기)
- 대조한 화면은 [Draft #508](https://github.com/encore-ai-campus/mlo-03-p3-team3/pull/508)의 [c4f0be3 typedef와 재시도 코드](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/c4f0be3bb8889edb4f4bcd0f9c896b7fb8310c61/services/admin/frontend/src/api/admin/creators.js), `creatorsMock.js`, 화면 구성이다.

## 1. 공통 계약

KST 월요일 00:00 포함부터 다음 월요일 00:00 직전까지를 `week_start`로 표현한다. `week`·`until`·`week_start`는 월요일인 `YYYY-MM-DD`만 수용하며 현재 진행 중인 주와 미래 주는 422다. 기준 주 생략 시 KST에서 직전에 끝난 주를 선택한다. 조회 보존 범위에서 미게시 주는 성공 응답의 상태로 구분한다.

표의 모든 응답 키는 항상 포함한다. `?`형은 JSON `null`을 허용한다. ID와 게시 번호는 양의 `BIGINT UNSIGNED`를 선행 0 없는 **십진 문자열**로 표현한다. JavaScript에서 ID의 정밀도를 유지한다. 횟수와 주 수는 JSON 정수, 비율은 소수점 이하 4자리 **문자열**이다(예 `"0.0533"`, `"1.2500"`). 계산·비교는 Decimal로 하고 API에서 단위 변환을 하지 않는다. 시각은 ISO 8601 UTC 밀리초 `…Z`로 반환한다. 데이터는 [Phase 5 NULL 규칙](creator-growth-admin-serving.md#creator_weekly)을 따르며 `0`·`false`·`null`을 구분한다.

| 형식 | 전체 필드 |
| --- | --- |
| `WeekPublication` | `week_start:date`, `publication_state:"unpublished"\|"provisional"\|"final"`, `is_final:boolean?`, `publication_id:id?`, `metric_version:string?`, `computed_at:timestamp?`, `quality_warning:{checks:{check_id:string,severity:"warning",status:"fail"\|"error"}[]}?`. 미게시 시 날짜·상태 외 모두 NULL, 게시 후 `is_final`은 상태와 일치, 경고가 없으면 `quality_warning:null`. |
| `AuthorDisplay` | `author_id:id`, `author_handle:string?` 최대 20자, `author_nickname:string?` 최대 30자. 현재 `tmi.users.handle`과 `tmi.profiles.nickname`을 LEFT JOIN한다. 탈퇴·미존재 회원은 두 값 NULL, 프로필만 없으면 닉네임 NULL. 화면은 남은 이름 또는 `계정 {id}`를 표시한다. |
| `CreatorWeek` | `WeekPublication`의 `week_start`, `publication_id`, `is_final`, `metric_version`, `computed_at`(지표 행에서는 모두 필수) 및 `AuthorDisplay`. 필수 정수 `post_count`, `hidden_post_count`, `received_exposure_count`, `received_view_count`, `viewer_count`, `received_like_count`, `received_bookmark_count`, `received_comment_count`, `received_follow_count`, `engagement_up_streak_weeks`, `active_week_count_8w`, `history_week_count`. NULL 허용 정수 `follower_count`, `lost_follower_count`, `follower_net`, `sanction_count`, NULL 허용 비율 `engagement_rate`, `engagement_change_ratio`, NULL 허용 불리언 `is_suspended`, `is_virtual`. `latest_review_id:id?`, `review_state:"unreviewed"\|"approved"\|"held"\|"stale"`. 이전 판 심사가 있으면 최신 ID는 유지하고 상태를 `stale`로 표시. |
| `CreatorReview` | `id:id`, `author_id:id`, `week_start:date`, `decision:"approved"\|"held"`, `note:string?`, `reviewer_id:id?`, `reviewer_label:string?` 최대 20자, `publication_id:id`, `metric_version:string`, `metric_computed_at:timestamp`, `created_at:timestamp`, `is_current:boolean`. 분석가 응답에서 메모·심사자 ID·표시는 NULL. 운영자·관리자에게 현재 심사자 핸들을 표시하고, 탈퇴·미존재 시 표시값만 NULL. `is_current`는 조회 시 최신 행이며 현재 게시와 지표 행이 일치하는 경우에만 true. POST 응답에서는 보존된 새 결정 스냅샷의 일부로 true를 반환. |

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
| `min_active_weeks` | 정수 0..8, 기본 6(Owner 확인). 0은 활동 주 필터 해제. |
| `hide_sanctioned` | `true\|false`, 기본 false. true이면 그 주에 확인된 `sanction_count>0` 또는 `is_suspended=true`를 숨긴다. 원천이 NULL인 항목은 계속 표시하고 미상으로 표시한다. 숨긴 글 수는 이 필터에 사용하지 않는다. |
| `limit`, `cursor` | 1..50 기본 20, 불투명 ASCII 문자열 최대 1024자. 첫 페이지는 생략. |

응답 200은 `WeekPublication`에 `summary:{author_count:int,candidate_count:int,approved_count:int,held_count:int}?`, `items:CreatorWeek[]`, `next_cursor:string?`를 더한다. `author_count`는 그 주 게시된 전체 행 수, `candidate_count`는 두 필터를 통과한 전체 수, 승인·보류는 그 후보 집합에 현재 유효한 결정이 있는 수다. 승인·보류 카드도 페이지 제한 전 집합에서 센다. 경고는 주 단위이며 필터 무관하다. 다른 페이지에서 심사 수와 표의 현재 결정은 그 요청 시점 값으로 갱신될 수 있다.

정렬은 `consistency`가 활동 주 내림차순 → 상승 연속 주 내림차순 → ID 오름차순이다. 나머지 정렬은 각각 변화 배수 또는 signed 순증 내림차순 → ID 오름차순이다. 두 정렬의 NULL은 숫자 뒤에 두고 NULL 구간은 ID 오름차순이다. 검색은 keyset이고 `limit+1`로 다음 위치를 정한다. 기존 [페이지네이션](../../services/admin/backend/tmi_admin/core/pagination.py)의 제한·오류를 재사용하고 커서에는 종류·정규화 주/정렬/필터/limit·게시 번호·발급 시각·NULL 여부와 마지막 키를 담는다. 커서는 인가 권한이 없으며 서버가 쿼리 조건·범위·타입과 실제 앵커 행을 검증한다. 15분 뒤에는 409, 같은 주가 재게시되면 409로 첫 페이지부터 다시 조회한다. 조건이나 정렬이 다른 커서는 422다. 세션 인가는 모든 페이지에서 재확인한다.

예시 `GET /api/admin/creators?week=2027-01-04&min_active_weeks=0&sort=follower_net&limit=20`

```json
{
  "week_start": "2027-01-04",
  "publication_state": "final",
  "is_final": true,
  "publication_id": "2",
  "metric_version": "crg-1",
  "computed_at": "2027-01-17T21:30:00.000Z",
  "quality_warning": {"checks": [{"check_id": "DQ-CR03", "severity": "warning", "status": "fail"}]},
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

예시 `GET /api/admin/creators?week=2027-01-11`의 미게시 응답이다.

```json
{"week_start":"2027-01-11","publication_state":"unpublished","is_final":null,"publication_id":null,"metric_version":null,"computed_at":null,"quality_warning":null,"summary":null,"items":[],"next_cursor":null}
```

검증된 빈 주는 게시 번호와 시각을 갖고 요약 4개가 모두 0이다. 필터로 빈 결과가 되면 `candidate_count`는 0이고 `author_count`는 원래 값을 유지한다. 보존 범위를 지난 주는 `404 NOT_FOUND`다.

### GET /api/admin/creators/{author_id}

양의 문자열 ID, `until`(포함, 기본 직전에 끝난 주), `weeks`(1..12, 기본 12)를 받는다. `until-(weeks-1)*7일`부터 `until`까지 달력 주다. 주별 게시 상태의 범위와 희소 계정 지표를 각각 오름차순 반환한다. 보존 범위 전에 걸친 날짜는 응답에서 제외하고 첫 주·마지막 주를 반환한다. `until` 자체가 범위 밖이면 404다. 현재 회원 계정이 있거나 보존 중인 작성자 지표가 있을 때 상세를 제공한다. 알려진 비회원·탈퇴 계정은 404, 회원은 해당 기간 지표가 없어도 200이다. 현재 회원 정보가 삭제된 기존 지표의 접근 및 정리 정책은 Owner 확인 대상이다.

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

아래 제안은 Draft 계약이며 §§1~3의 기본안을 설명한다. 기존 화면 PR은 참조 대상이다.

| #508 번호 | 제안/미확정과 근거 | 후속 화면 적응 |
| --- | --- | --- |
| 1. access | **제안:** Staff 세 역할에 `creators` 섹션을 추가한다. 기존 `statistics`에는 운영자가 없고 `overview`는 기능 준비를 나타내지 못한다. 권한 enforcement는 서버 `Staff/Operator`. | 메뉴 기준을 새 섹션으로 바꾸고 API가 준비된 슬롯에서 노출한다. |
| 2. summary/quality_warning | **제안:** 전체·후보·현재 승인·보류를 서버 집계하고 게시 경고를 `checks`로 제공한다. 게시 여부는 빈 목록과 분리한다. | 모의 목록의 2개 카드를 4개 서버 집계로 바꾸고 페이지 밖 결정을 합산하지 않는다. 미게시·경고·오류 처리 추가. |
| 3. handle/nickname | **제안:** 현재 `users.handle`·`profiles.nickname`의 제한된 조인. 설치 SQL상 두 값은 각기 다른 테이블에 있다. | 옵셔널 typedef를 nullable로 바꾸고 탈퇴·미존재/프로필 미등록 표시 처리. |
| 4. 후보 기본 | **TBD:** 6/8주를 일단 기본 후보 필터로 제안. 이전 측정 110명 중 90명으로 선별력이 낮았다. 연속 상승은 정렬에만 쓴다. | 0을 명시 전송한다. 기본값, 활동 미관측 주 표시와 후보 수 카피를 서버 기준으로 맞춘다. |
| 5. hide_sanctioned | **제안:** 해당 주 제재 >0 또는 정지 true만 숨김. 숨긴 글은 독립 지표이고 원천 미상은 그대로 표시한다. | 표의 NULL 표시와 필터 도움말을 맞춘다. |
| 6. NULL/동점/커서 | **제안:** 꾸준함 2차 상승 주, 모든 최종 동점 ID 오름차순. 값 NULL은 뒤로. 게시 번호에 묶어 순서 변경을 감지한다. | 정렬을 서버에 맡기고 409 시 첫 페이지로 복귀. ID를 Number로 변환하지 않는다. |
| 7. until/weeks | **제안:** `until` 포함, 기본 최근 마감 주, `weeks=1..12`. 행과 게시 상태를 분리한다. | 선택한 목록 주를 상세 요청에 넘기고 `publications`로 미게시·활동 없는 주를 구분한다. |
| 8. 계정 이력/페이지/심사자 | **제안:** `week`와 `author_id`, 둘 중 하나 이상으로 이력 조회. 커서, 심사자 핸들, 분석가 개인정보 제한. | 선택 주/계정 전체 이력 및 더 보기, `is_current`와 공개 범위 표시를 추가한다. |
| 9. 잠정 주 | **TBD:** 확정 주 심사만 허용하는 안. 늦은 이벤트로 판단 근거가 바뀌며 모의 화면은 잠정 심사를 허용한다. | 잠정 버튼 비활성 및 서버 409 대응. |
| 10. POST/메모/멱등 | **제안:** 보류 메모 필수, 승인 선택. 기대 게시 번호와 최신 심사 ID 필요. 다른 심사자·본문의 같은 키는 409. | 새 필드를 보내고 재시도 시그니처에 포함한다. 키 캐시는 화면 이탈 이후 알려진 기존 한계를 검증하고 불명확 결과는 동일 요청으로 재전송한다. |
| 11. DECIMAL | **제안:** 4자리 문자열을 고정한다. 비율 문자열과 표시용 숫자의 책임을 분명히 한다. | typedef는 문자열, 차트 변환만 Number 사용. ID는 문자열로 유지한다. |
| 12. NULL | **제안:** 선택 원천 미상, 낮은 노출, 비교 불가, 활동 없는 행/미게시 주의 차이를 정의한다. | 선택 원천 NULL·기간 결측·측정 0을 서로 다른 텍스트/표 상태로 처리한다. |
| 13. 감사·라벨 | **제안:** `creator.review`에 주·이전/다음 결정·판본을 남긴다. 감사 쓰기 실패는 심사 실패다. | [format.js](../../services/admin/frontend/src/views/admin/format.js), [audit.js](../../services/admin/frontend/src/views/admin/audit.js), [audit.vue](../../services/admin/frontend/src/views/admin/pages/audit.vue)의 실제 라벨·필터·역할 표에 반영. |

## 5. Owner 결정과 검증 사례

| Owner 질문 | 추천 설정과 구현 영향 |
| --- | --- |
| 기존 역할과 이름 공개 범위를 채택할까? | Staff의 작성자 조회·Operator의 심사, 분석가에게 결과만 공개. access 섹션, SELECT 필드 및 응답 검증에 영향. 심사자·메모 공개 범위를 넓히면 업무 권한·개인정보 검토가 필요하다. |
| 후보 기본과 제재 처리 기준은? | 최근 8주 중 6주를 기본 탐색 기준, 제재 숨기기 기본 끔, 상승은 정렬만. 제재·정지 미상은 표기한다. 샘플 선별률과 이력 8주 미만의 의미를 보고 임계값과 심사 가능 범위를 정한다. |
| 잠정 주와 추후 정정 주의 심사는? | 확정만 허용, 변경 판본의 예전 결정을 `stale` 처리하고 다시 확인한다. 잠정 심사를 허용하려면 화면 경고, 확정 전환 시 재승인 규칙, 감사 상태를 추가한다. Phase 4의 확정 완료 조건과 롤링 정의도 담당과 합의한다. |
| 주 상태 표와 DDL을 승인할까? | 상태를 별도 표로 두고 없으면 미게시, 행 수 0이면 빈 주. 절대 번호는 콘텐츠 담당 예약 후 결정. 메타데이터·GRANT·마이그레이션 적용 승인과 함께 확인한다. |
| 심사·감사 기간과 개인정보 삭제 정책은? | 주 지표 365일, 심사와 대응 감사 730일 제안. 이름 조인, 심사자 논리 FK, 메모 제한, 보존 예외·백업 만료·삭제 승인 주체를 확인한다. |
| 재시도와 동시성 계약을 채택할까? | UUID 전역 고유, 주별 잠금, 기대 게시/심사 ID 비교, 같은 요청만 재현. 화면에 충돌 갱신 흐름을 추가하며 잠금 부하·503 재시도를 격리 MariaDB로 검증한다. |
| 원천 미준비 주를 어떻게 다룰까? | 필수 회원 사본·중요 DQ 미완료이면 기존 게시 유지. 승인된 선택 원천 결측만 NULL. `db_daily` 사본 시각 오차, `clean.users` 전환과 조치 사본 과거 보존 범위를 담당과 정한다. |

다음은 구현 PR의 합성 데이터 검증 계획이다.

| 입력/상황 | 통과 기준 |
| --- | --- |
| KST 월요일 00:00 경계와 지연 | 직전 1ms와 정확한 경계가 다른 주에 들어간다. M+7 배치 시각 도래만으로 확정하지 않는다. 마지막 허용 이벤트·중요 DQ 반영 후 게시 ID가 한 번 증가하고 동일 재시도에도 유지된다. |
| 미게시·완료 0행·필터 0·DB 장애 | 미게시 200/null, 0행 게시 200/0, 필터 결과 0과 양의 전체 수, 장애 503을 각각 구분한다. 상세에서 게시된 주의 작성자 행 결측과 미게시 주의 상태가 분리된다. |
| 가상 회원, 쌍 중복, 광고·운영자 및 경계값 | 가상/일반 동일 집계. 동일 회원·글 좋아요 반복 1, 광고/운영자·자기 반응 제외, 광고주 일반 글 포함. 노출 99는 NULL, 100/반응 0은 `"0.0000"`. 비회원 노출 및 상세면 노출 제외. |
| 쿼리 동점·NULL·정정 | 세 정렬의 끝·처음 연결에 중복과 누락이 없다. 음수 순증→NULL, ID 2^53 초과 직렬화, 제재 미상 필터를 확인한다. 중간에 게시 ID가 바뀌면 옛 커서 409, 필터를 바꾸고 재사용하면 422. |
| 역할·유효성 | member/ad_manager는 거절, analyst는 세 GET 허용·POST 거절·민감 필드 NULL, 정지 직원 거절, 잘못된 주·ID·키·메모는 422. |
| 두 심사·전역 키 경합·응답 유실 | 같은 기대 ID의 다른 키 두 요청은 201 한 건·409 한 건. 같은 정규 요청 키의 동시 제출·504 후 재시도는 한 결정·한 감사 행, 타 심사자와 다른 본문의 같은 키는 양쪽 모두 409. 감사 삽입 실패 시 양쪽 0행이다. |
| 과거 심사와 정정/삭제 | 2번 판 심사 뒤 3번 판에서 작성자 변경/제거. 이력과 당시 `metric_snapshot` 보존, 최신 행은 조회되지만 `is_current=false`. 2번 판 기준 새 POST 409(또는 대상 제거 시 404), 일부 집계 재게시와 만료 시 다른 주의 심사에는 영향이 없다. |
| 게시 중단과 복구 | DELETE 직후 실패·INSERT 중간 실패·커밋 응답 유실에 대해 API는 완전한 이전판 또는 새판만 읽는다. 무결성 검사를 못 한 판은 이전판을 유지하고 실패 실행 기록을 남긴다. |
| 보존·삭제·설치 호환 | 지표 365일 후 삭제 및 백필 차단, 승인된 심사·감사 만료 일정, 탈퇴 후 이름 비노출, 감사 쓰기 권한으로 UPDATE/DELETE 거부. 격리 MariaDB의 빈 설치/030 업그레이드와 구·신 API 슬롯 공존을 각각 검증한다. |

후속 파일은 새 `services/admin/backend/tmi_admin/modules/admin/creators/{router,schemas,service,models}.py`, 기존 `admin/router.py`, `services/admin/frontend/src/api/admin/creators.js` 및 [#508 화면 구성](https://github.com/encore-ai-campus/mlo-03-p3-team3/pull/508/files), 새 `tests/backend/tests/admin/test_creators.py`, 기존 `services/admin/frontend/tests/unit/admin-creators.test.js`를 기준으로 삼는다. OpenAPI와 실응답, 권한별 필드 제외, 프론트 목록·상세·심사를 구현 PR에서 대조한다.
