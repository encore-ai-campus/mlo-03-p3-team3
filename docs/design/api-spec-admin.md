# TMI 관리자 API 명세서 초안 (v0.3)

[관리자 OpenAPI](http://localhost:18001/docs)에서 운영·통계·광고 관리 경로를 확인하세요. `GET /api/admin/access`는 현재 관제 계정의 역할과 메뉴를 반환합니다. 광고 관리 API는 각 요청에서 별도로 역할을 검사합니다.

## 앱과 권한 선택

| 작업 | 구현 경로 예시 | 허용 범위 |
| --- | --- | --- |
| [회원·신고 관제](../../services/admin/backend/tmi_admin/modules/admin/router.py) | `GET /api/admin/users`, `GET /api/admin/reports` | 관리자·운영자 |
| [서비스 통계](../../services/admin/backend/tmi_admin/modules/analytics/router.py) | `GET /api/admin/members`, `GET /api/admin/content` | 관리자·분석가 |
| [광고주 관리](../../services/admin/backend/tmi_admin/modules/ads/admin/router.py) | `POST /api/admin/advertisers` | 관리자·광고관리자 |
| 캠페인 심사 | `PATCH /api/admin/ad-campaigns/{campaign_id}/review` | 관리자·운영자 |
| [광고주 본인의 심사 요청](../../services/advertiser/README.md) | `POST /api/advertiser/campaigns/{campaign_id}/submit` | 연결된 활성 광고주 |

광고주가 직접 조회하는 캠페인, 보고서와 청구 내역은 [광고주 OpenAPI](http://localhost:18002/docs)에 있습니다. 관리자 계정의 신고 상태와 감사 기록은 [안전 관제 API](../admin-safety.md)를 참고하세요.

## 설계 당시의 범위와 우선순위

아래의 `P0`·`P1`, 착수 일정과 권한 검사 방식은 설계 당시의 제안입니다. 현재 역할 검사는 [접근 제어 코드](../../services/admin/backend/tmi_admin/modules/admin/access.py)와 각 라우터를 따릅니다.

> [개인 개발 환경의 프로토타입](../admin-prototype.md)에서 현재 구현된 조회·조치 범위와 요청 형식을 확인할 수 있습니다. 이 문서에는 향후 구현할 항목도 포함합니다.

> 상태: **초안, 후순위**. 관리자 페이지(통합 관제)가 쓰는 `/api/admin/*` 엔드포인트입니다. 관리자 사이트 프론트·백엔드가 맡고, 사용자 서비스가 끝난 뒤(W5 이후) 시작합니다(2026-12-18 결정).
> 표기(§0)·공통 규칙(§1)·공통 스키마(§2)는 [공통 규칙](api-spec.md)을 따릅니다. 회원용 엔드포인트는 [사용자 서비스 API](api-spec-user.md)에 있습니다.
> 모든 엔드포인트는 `Depends(require_role(...))`로 역할을 검사하고, 상태를 바꾸는 요청은 `admin_audit_logs`에 남깁니다.

## 1. 통계·대시보드 (insight)

**현재 검색 통계 조회**에는 [분석 라우터](../../services/admin/backend/tmi_admin/modules/analytics/router.py)의 `GET /api/admin/keywords`를 사용하세요. `GET /api/admin/freshness/search`에서 [작업별 최신성](search-freshness.md)을 확인한 뒤 [비교 구간의 보호 기준](search-comparison-privacy.md)과 [부분 집계·파일 내보내기](search-export-status.md)를 함께 확인하세요. 아래 표의 `/api/admin/stats/search/keywords`는 초기 설계 경로입니다.

| 메서드 | 경로 | 인증 | 상태 | 설명 |
|---|---|---|---|---|
| GET | /api/admin/overview | 운영자·분석가·관리자 | P0 | 종합 대시보드 KPI(O01–O05) |
| GET | /api/admin/stats/{metric} | 분석가·관리자(운영자는 안전 지표만) | P0 | 지표 시계열 |
| GET | /api/admin/stats/search/keywords | 분석가·관리자 | P0 | 인기·급상승·무결과 키워드(S10·S11) |
| GET | /api/admin/keywords/conversion | 분석가·관리자 | P1 | 최초 검색 탭별 게시글 전환과 응답 시간 분포 |
| GET | /api/admin/stats/{metric}/export | 분석가·관리자 | P1 | CSV(C07) |
| GET | /api/admin/freshness | 운영자·분석가·관리자 | P0 | 집계 최신성(C06·O05) |

### GET /api/admin/keywords/conversion

[검색 전환 집계](../../data-pipelines/transforms/SEARCH_DAILY.md#검색-전환과-응답-시간)의 기간별 합계를 반환합니다. `from`, `to`, `compare`는 검색 통계의 기간 규칙을 따릅니다. 기간은 최대 31일, 정수 시간 단위입니다. 마지막으로 완료된 정각까지 조회합니다. `scope`는 첫 검색의 탭으로, 기본값 `all`은 통합 탭이며 그 외 `posts`, `users`, `tags`를 지원합니다. 검색어·회원·게시글 번호나 개인별 이동 경로는 반환하지 않습니다.

- `current`와 `previous`에 UTC 시작·종료(`start`, `end`), 조회된 시간 수(`hours`), 상태(`state`)를 제공합니다. 검색이 발생한 시간 중 고유 검색 회원이 5명 미만인 시간이 하나라도 있으면 해당 기간을 `protected`로 표시하고 수치는 생략합니다. 검색이 0건인 시간은 보호 여부를 판단할 때 제외합니다.
- 단계·클릭·회원·응답 시간 지표 12개가 모두 있는 시간만 합산합니다. `missing`은 집계가 없거나 최신 실행의 성공을 확인하지 못한 경우입니다. `partial`은 조회된 시간만의 합계입니다. 모든 시간이 집계되면 `provisional` 또는 `final`입니다. `pending`이 참이면 관찰 중이므로 비율과 이탈을 보류합니다.
- `click_rate`는 첫 결과가 있는 검색 중 게시글·회원·태그를 하나라도 누른 검색(`clicked`)의 백분율입니다. `stages`는 정상 검색 → 결과 있음 → 게시글 클릭 → 상세 열람 → 좋아요·댓글 순으로 건수(`count`), 직전 단계 대비 백분율(`rate`), 이탈 건수(`lost`)를 제공합니다.
- `unmeasured`는 상세 열람을 연결할 수 없는 게시글 클릭 검색 수입니다. 이때 클릭→열람의 전환율과 이탈은 null입니다. 확인한 열람이 하나도 없다면 열람·반응 건수도 null입니다. 분모가 0인 비율은 null로 둡니다. `latency`는 첫 응답 시간의 구간별 건수입니다.

### GET /api/admin/stats/search/export

분석가와 관리자는 검색 화면의 기간·비교 조건과 함께 `format=csv|xlsx`, `ranking=popular|rising|new`를 선택합니다. 둘 다 생략하면 기존 5열 CSV입니다. 내보낼 때 승인 여부, 시간별 고유 검색자 5명, 상위 100개를 다시 확인하고 선택한 탭 순서대로 순위를 매깁니다. 검색어와 회원 정보는 포함하지 않습니다.

숫자는 기간 합계이며 비율은 백분율입니다. 조회 구간은 한국 시간 시작 이상, 종료 미만입니다. 미집계·조회 오류 시 클릭 값은 비어 있고 무결과율은 순위 기준입니다. 집계가 있어도 분모 없는 비율은 빈칸입니다. 파일의 품질 집계 열과 함께 확인합니다.

### GET /api/admin/stats/{metric}

| 쿼리 | 예 | 규칙 |
|---|---|---|
| from, to | `2026-12-11T15:00:00Z` | 필수. KST 경계는 프론트에서 UTC로 바꿔서 보냄(C01) |
| granularity | `hour`·`day` | 기간에 따라 허용 범위가 있음(C03) |
| compare | `previous`·`day_ago`·`week_ago` | 선택(C02) |
| group_by | `content_type`·`user_segment` 등 | 지표별 허용 목록(C04) |

```json
{ "metric": "dau", "granularity": "day", "unit": "users",
  "series": [{ "bucket": "2026-12-17T15:00:00Z", "value": 120, "is_provisional": false }],
  "compare": { "series": [ ... ], "change_pct": 12.5 },
  "freshness": { "computed_at": "…", "lag_seconds": 42 },
  "metric_version": 2, "quality_warning": null }
```
- 분모가 0이면 `value: null`을 줍니다(N/A). 비교 데이터가 없으면 `change_pct: null`이며 0%로 표시하지 않습니다(기획서 §4.5).
- `metric` 허용 값은 기획서 §4.4 S01–S15에 맞춰 지표 사전 상수로 관리합니다.
- (v0.2) `metric` 허용 값과 정의는 `metric_definitions`(§6)에서 읽습니다. `metric_version`은 계산에 쓴 정의 버전입니다. 관련 품질 검사가 실패하면 `quality_warning: {"check_id": "events_dup_rate", "since": "…"}`를 줍니다(DE05).
- (v0.2) `group_by=user_segment`의 값은 `new`·`regular`·`heavy`·`dormant`입니다(BA05).

## 2. 운영: 신고·탐지·조치 (ops)

| 메서드 | 경로 | 인증 | 상태 | 설명 |
|---|---|---|---|---|
| GET | /api/admin/incidents | 운영자·관리자 | P0 | 검토 대기열(M05) |
| GET | /api/admin/incidents/{id} | 운영자·관리자 | P0 | 상세 근거(M06) |
| PATCH | /api/admin/incidents/{id} | 운영자·관리자 | P0 | 배정·상태 변경(R02) |
| GET | /api/admin/reports | 운영자·관리자 | P0 | 신고 목록(R01) |
| POST | /api/admin/actions | 운영자·관리자 | P0 | 조치(R03) |
| GET | /api/admin/quality | 운영자·관리자 | P0 | 정책별 안전 사건 검토 결과 |
| GET | /api/admin/appeals · PATCH /api/admin/appeals/{id} | 운영자·관리자 | P0 | 이의제기 처리 |
| GET | /api/admin/users · /api/admin/users/{handle} | 운영자·관리자 | P0 | 회원 검색·제재 내역(A01) |
| PATCH | /api/admin/users/{handle}/role | 관리자 | P0 | 역할 변경(A02) |
| GET · POST | /api/admin/policies | 관리자 | P0(조회), P1(UI) | 탐지 정책(A03) |
| GET | /api/admin/audit | 관리자(운영자는 본인 기록) | P0 | 감사 로그(A05) |
| GET | /api/admin/search-keywords · PATCH …/{id} | 운영자·관리자 | P0 | 검색어 노출 심사(기획서 §4.6) |

### 검색어 노출 심사

`GET /api/admin/search-keywords`는 운영자와 관리자에게 검색어 사전을 최신 등록순으로 제공합니다. `q`(최대 80자)와 `status`로 필터링하며 `limit`·`cursor`를 지원합니다. 응답은 `items`와 `next_cursor`입니다. 각 항목은 `id`, `word`, `masked`, `review_status`, `first_seen_at`, `reviewed_at`을 담습니다. 연락처·URL이 의심되는 항목은 가리고 문자열 검색 대상에서 제외합니다. 회원별 이력은 제공하지 않습니다.

`PATCH /api/admin/search-keywords/{id}`는 변경한 항목을 반환합니다. 목록에 나온 심사 상태와 시각을 그대로 보냅니다.

```json
{"expected_status":"pending","expected_reviewed_at":null,"review_status":"approved","reason":"공개 가능한 일반 주제"}
```

상태는 대기(`pending`), 승인(`approved`), 반려(`rejected`), 제외(`excluded`)입니다. 최초 심사 전 시각은 `null`이고 이후에는 UTC 밀리초 시각입니다. 사유는 앞뒤 공백을 제외하고 1~500자입니다. 가린 검색어의 승인과 연락처가 포함된 사유는 422, 중복 처리나 오래된 상태로 제출하면 409를 반환합니다. 검색어는 승인 후에도 순위 공개 인원 기준을 충족해야 합니다. 변경은 감사 기록에서 `action=keyword.review`로 조회합니다. 운영자는 본인의 처리 이력만 봅니다.

### 반복 검색 정책과 검토 대기열

관리자는 `POST /api/admin/policies`에 `rule_code=N04`, `target=user`와 버전·구간·횟수·심각도·활성 여부·변경 사유를 지정합니다. `window_seconds`는 10의 배수로 10~86,400초, `threshold`는 2~100,000회입니다. 탐지 표현은 받지 않습니다. 새 버전의 `active`가 참일 때만 [Spark 반복 활동 탐지](../../data-pipelines/transforms/ABUSE_WATCH.md#n04-반복-검색)에서 처리합니다. `POST /api/admin/detection/scans`의 수동 검사 수에는 N04를 포함하지 않습니다.

운영자와 관리자는 `GET /api/admin/incidents?source=anomaly_rule`의 `rule=N04` 항목에서 `version`, `window_seconds`, `observed`, `threshold`를 확인합니다. 정책이 없는 건은 `window_seconds`가 null입니다. 검색어와 검색 번호는 제공하지 않습니다.

### 광고 클릭률 정책(N09)

`rule_code=N09`, `target=user`, `window_seconds=86400`으로 저장합니다. `threshold`는 하루에 본 광고 대비 누른 비율이며 1~100(%)입니다. [ad_mart](../../data-pipelines/transforms/AD_MART.md#이상-클릭-검토n09)가 매일 06:00에 검사하고 수동 검사에는 포함하지 않습니다. 사건의 `count`는 유효 클릭 수, `observed`는 비율(%)입니다. `ads`에는 `date`, `seen`(본 광고 수), `spend`(광고비)가 있고 다른 규칙에서는 `null`입니다.

### GET /api/admin/incidents

쿼리: `status`, `severity`, `source`, `rule_code`, `target_type`, `assignee=me|none`, `from`, `to`, `cursor`.
```json
{ "items": [{ "id": 3, "source": "anomaly_rule", "rule_code": "N01", "severity": "high", "status": "open",
  "target": { "type": "user", "handle": "spam_bot" }, "hit_count": 42, "report_count": 3,
  "detected_at": "…", "assignee": null }], "next_cursor": null }
```

### GET /api/admin/incidents/{id}

목록 필드에 다음을 더해서 줍니다.
- 탐지 근거: `policy { rule_code, version, window_seconds, threshold }`, `observed_value`, `evidence`
- 관련 신고 `reports[]`
- 이전 조치 `actions[]`
- `content_preview`: 민감 콘텐츠는 기본으로 `masked: true`를 줍니다. 원문은 `?reveal=true`로 요청할 때만 주고, 이 요청을 감사 로그에 남깁니다(M06).

### PATCH /api/admin/incidents/{id}

`{ "assignee": "me" | null, "status": "in_review" }`. 허용하는 상태 전이는 `open → in_review → (actioned|dismissed)`입니다. 그 밖의 전이는 409 `INVALID_STATE`입니다.

### POST /api/admin/actions

헤더 `Idempotency-Key`가 필요합니다.
```json
{ "incident_id": 3, "action_type": "suspend", "target_type": "user", "target_id": 501,
  "reason": "댓글 도배(N01) 확인", "expires_at": "2026-12-25T00:00:00Z" }
```

| action_type | 대상 | 효과 |
|---|---|---|
| warn | post·comment·user | 이용자 통지만 |
| hide · restore | post·comment | `status` hidden ↔ active |
| suspend · unsuspend | user | `users.status`·`suspended_until`, 세션 폐기 |
| dismiss | incident | 사건 기각 |

- `suspend`는 `expires_at`이 필수입니다. 영구 정지는 관리자만 할 수 있습니다(Q-9).
- 응답 `201 { "id": 55, "action_type": "suspend", "created_at": "…" }`.
- 같은 트랜잭션에서 다음을 처리합니다: 대상 상태 변경, 사건과 연결 신고 종결, `admin_audit_logs` 기록, outbox `moderation.action_applied`, 이용자 알림.

### GET /api/admin/quality

전날 `safety_daily`가 성공하면 한국 시간 전날까지 7일 동안 탐지된 사건을 `tmi_admin.incident_summary`에서 규칙별로 합산합니다. `through`는 마지막 탐지일입니다. `hits`는 누적 적중 수, `incidents`는 사건 수, `actioned`는 조치 및 원조치 유지, `dismissed`는 기각 및 원조치 번복 건수입니다. 이의 심사 중인 사건은 두 판정 수에서 제외합니다.

```json
{"through":"2026-12-29","policies":{"N01":{"hits":5,"incidents":3,"actioned":1,"dismissed":1}}}
```

전날 성공 기록이 없으면 기존 응답을 유지합니다. 이때는 `through`가 없고 최근 168시간에 처리한 사건의 `actioned`, `dismissed`만 반환합니다.

### PATCH /api/admin/appeals/{id}

회원의 이의제기(`POST /api/appeals`, [사용자 API §5](api-spec-user.md#5-신고조치-확인이의제기-ops))를 처리합니다.
운영자는 `PATCH /api/admin/appeals/{id}`에 `{ "status": "upheld" | "reversed", "decision_note": "…" }`를 보냅니다. `reversed`이면 `restore`·`unsuspend` 조치를 자동으로 기록합니다.

### GET /api/admin/audit

쿼리: `actor`, `action`, `target_type`, `target_id`, `from`, `to`, `cursor`. 응답 항목은 `{ id, actor, action, target, before_state, after_state, reason, request_id, created_at }`입니다. 수정·삭제 API는 두지 않습니다.

## 3. 광고 관리 (ads, P1)

광고 슬롯 응답(`AdSlot`)과 광고 이벤트는 [사용자 API §6](api-spec-user.md#6-광고-노출-ads-p1)에 있습니다.

### 3.1 엔드포인트

| 메서드 | 경로 | 인증 | 설명 |
|---|---|---|---|
| GET · POST | /api/admin/advertisers | 광고관리자·관리자 | 광고주 목록·등록(AD01) |
| GET · PATCH | /api/admin/advertisers/{id} | 광고관리자·관리자 | 광고주 조회·수정 |
| GET · POST | /api/admin/ad-campaigns | 광고관리자·관리자 | 캠페인 목록·등록 |
| GET · PATCH | /api/admin/ad-campaigns/{id} | 광고관리자·관리자 | 캠페인 수정(예산·기간·단가) |
| POST | /api/admin/ad-campaigns/{id}/submit · /pause · /resume · /end | 광고관리자·관리자 | 상태 전이 |
| POST | /api/admin/ad-campaigns/{id}/groups | 광고관리자·관리자 | 광고그룹 등록(지면·타겟·빈도 제한) |
| PATCH | /api/admin/ad-groups/{id} | 광고관리자·관리자 | 광고그룹 수정 |
| POST | /api/admin/ad-groups/{id}/creatives | 광고관리자·관리자 | 소재 등록 → 자동 탐지 + 심사 대기 |
| PATCH | /api/admin/ad-creatives/{id} | 광고관리자·관리자 | 소재 수정(다시 심사) |
| GET | /api/admin/ad-creatives?review_status=pending | 운영자·관리자 | 소재 심사 대기열(AD02) |
| PATCH | /api/admin/ad-creatives/{id}/review | 운영자·관리자 | 승인·반려 `{ "decision": "approved", "note": "…" }` |
| GET | /api/admin/ads/reports | 광고관리자·분석가·관리자 | 성과 리포트(AD06) |
| GET | /api/admin/ads/reports/export | 광고관리자·관리자 | CSV |

### 3.2 POST /api/admin/ad-campaigns

```json
{ "advertiser_id": 3, "name": "겨울 공모전", "objective": "engagement",
  "bid_type": "cpm", "bid_amount": 2000, "daily_budget": 50000, "total_budget": 500000,
  "starts_at": "2026-12-20T00:00:00Z", "ends_at": "2027-01-10T00:00:00Z" }
```
- 응답 `201`, `status: "draft"`.
- `submit`은 승인된 소재가 하나도 없으면 409 `NO_APPROVED_CREATIVE`를 보냅니다. 승인 소재가 있으면 시작 시각에 `active`가 됩니다.
- 예산·단가를 바꾸면 감사 로그에 남깁니다.

### 3.3 POST /api/admin/ad-campaigns/{id}/groups

```json
{ "placement": "feed", "frequency_cap_daily": 3, "use_interest": true,
  "targets": [{ "type": "tag", "name": "사진" }, { "type": "keyword", "keyword_id": 88 }, { "type": "segment", "value": "heavy" }] }
```
나이·성별·위치 타겟 필드는 없습니다. 보내면 422를 보냅니다(`extra="forbid"`).

### 3.4 GET /api/admin/ads/reports

| 쿼리 | 규칙 |
|---|---|
| level | `campaign`(기본값)·`group`·`creative` |
| id | 선택. 없으면 기록이 있는 광고 전체 |
| from, to | 필수. **한국 시간 0시부터 하루 단위**, 31일까지. 아니면 422 `INVALID_PERIOD` |
| compare | `previous`(기본값)·`day_ago`·`week_ago` |

```json
{ "level": "campaign", "rows": [{ "id": 12, "name": "겨울 공모전",
  "served": 12000, "exposed": 9800, "viewable": 8100, "viewable_pct": 82.65, "dwell_p50_ms": 2125,
  "clicks": 162, "invalid_clicks": 9, "ctr_pct": 2.0, "conversions": null, "cvr_pct": null,
  "spend": 16200, "budget_spend": 24000, "cpm": 2000.0, "cpc": 100.0, "reach": 3100, "frequency": 2.61,
  "repeat": [{ "nth": 1, "exposed": 5200, "viewable_pct": 88.1, "dwell_p50_ms": 2625 }],
  "previous": { "viewable": 7600, "clicks": 140, "ctr_pct": 1.84, "spend": 15200 } }],
  "freshness": { "computed_at": "2026-12-23T00:10:00Z", "missing_days": [] } }
```
- 지표의 뜻은 기획서 §4.15를 따릅니다. **나눌 값이 없으면 0이 아니라 `null`입니다.** 비교 기간에 기록이 없으면 `previous`가 `null`입니다.
- `exposed`는 화면에 나타난 노출, `viewable`은 유효 노출입니다. 판정은 [명세 §9.2](behavior-events.md#92-광고)에 있습니다.
- `dwell_p50_ms`는 보인 시간의 중앙값입니다. 분포에서 구해 10초까지는 0.125초 안에서 차이가 날 수 있고, 노출이 50번보다 적으면 `null`입니다.
- `spend`는 유효 노출(CPM)이나 유효 클릭(CPC)으로 계산한 금액입니다. `budget_spend`는 광고를 멈출지 정할 때 쓴 금액이고 캠페인에만 있습니다. CPM은 내보낸 횟수로 계산해 `spend`보다 큽니다. CPC는 누를 때 뺀 금액이라 `spend`와 거의 같습니다. 클릭이 늦게 도착하면 조금 다를 수 있습니다.
- `repeat`은 같은 회원이 그날 같은 소재를 몇 번째로 봤는지에 따른 값입니다(광고 피로도). `nth` 5는 5번째 이상입니다.
- `conversions`와 `cvr_pct`는 이 API에서 항상 `null`입니다. 전환은 [`/ads/reports/mart`](#37-광고-집계와-심사-보조-조회)에서 봅니다.
- `missing_days`는 집계하지 않은 날입니다. 있으면 숫자가 실제보다 작습니다.
- 읽기는 광고관리자·분석가·관리자, CSV(`/export`)는 광고관리자·관리자입니다. CSV의 이름이 `=`처럼 수식으로 시작하면 앞에 `'`를 붙입니다.

### 3.5 구현 상태

시간 단위 추이를 뺀 나머지를 구현했습니다(#234, #259). 관리자 화면은 **광고 현황**과 **광고 성과**입니다. 리포트를 쓰려면 운영 DB에 `018_ad_performance.sql`을 적용하고 집계 배치를 돌려야 합니다.

**권한:** 등록·수정·집행은 광고관리자·관리자, 심사 대기열과 심사는 운영자·관리자입니다. 광고관리자는 심사할 수 없습니다. 광고관리자 역할을 주는 API는 아직 없어, 지금은 관리자가 두 가지를 모두 합니다.

**광고주:** `{ "name": "브랜드", "handle": "tmi_photo" }`로 등록합니다. 이미 등록한 회원이면 409 `ALREADY_ADVERTISER`입니다. `PATCH`로 이름과 상태(`active`·`suspended`)를 바꿉니다. `suspended`면 모든 광고가 멈춥니다.

**캠페인 상태**

| 요청 | 바뀌는 상태 | 조건 |
|---|---|---|
| 등록 | `draft` | |
| `submit` | `draft` → `active` | 승인된 소재가 있어야 함(없으면 409 `NO_APPROVED_CREATIVE`). 시작 시각부터 노출 |
| `pause` | `active` → `paused` | |
| `resume` | `paused` → `active` | 승인된 소재가 있어야 함 |
| `end` | `draft`·`active`·`paused` → `ended` | 되돌릴 수 없음 |

- 종료 시각이 지난 캠페인은 `ended`로 보여 주고, 수정하거나 상태를 바꿀 수 없습니다(409 `INVALID_STATE`).
- 상태를 바꾸는 요청의 본문은 `{ "reason": "선택, 500자" }`이고 생략할 수 있습니다.
- `PATCH`는 이름, 목적, 단가, 예산, 기간만 받습니다. 총 예산은 이미 쓴 금액보다 적게 줄일 수 없습니다.
- `GET /api/admin/ad-campaigns/{id}`는 광고그룹과 소재, 지금까지의 노출 수(`served`)와 지출(`spend`)을 함께 줍니다.

**광고그룹:** 태그는 게시글에 쓰인 적이 있어야 합니다. 피드 광고는 관심 태그(`use_interest: true`)로만 대상을 고를 수 있고, 대상이 없으면 모두에게 나갑니다. `segment`는 회원 세그먼트를 계산하기 전까지 422입니다. `search` 지면은 승인된 검색어나 태그가 검색어와 같을 때 노출합니다. `tag` 지면은 등록할 수 있지만 노출하지 않습니다.

**소재**
- `{ "headline": "40자", "body": "200자", "media_id": null, "landing_type": "profile"|"post", "landing_post_id": null }`. 사진은 `POST /api/media`로 먼저 올리고, 올린 관리자나 광고주의 쓰지 않은 사진만 받습니다. 게시물 연결은 광고주가 쓴 공개 글만 됩니다.
- 수정하면 `version`이 오르고 `pending`으로 돌아가 다시 승인될 때까지 노출되지 않습니다.
- `detected`는 게시글용 금칙어(M02)·링크(M03) 규칙에 걸린 항목입니다. 심사자가 참고할 뿐 자동으로 반려하지 않습니다. 검토 대기열(`moderation_incidents`)에는 넣지 않습니다.
- 심사: `{ "decision": "approved"|"rejected"|"suspended", "version": 1, "note": "…" }`. `version`이 지금과 다르면 409입니다. 반려와 중단에는 `note`가 필요합니다. 반려한 소재는 내용을 고쳐야 다시 심사할 수 있습니다.

바꾼 내용은 노출 서버에 최대 30초 뒤 반영됩니다. 모든 변경은 감사 로그에 `ad.create`·`ad.update`·`ad.review`·`ad.submit`·`ad.pause`·`ad.resume`·`ad.end`로 남습니다.

### 3.6 가상 광고비 거래 CSV

`GET /api/admin/ads/billing/transactions/export`는 관리자와 광고관리자가 거래 목록과 같은 조건으로 전체 페이지를 내려받습니다. `from`은 한국 시간 시작일, `to`는 제외할 종료일입니다. `type`, `advertiser_id`, `campaign_id`로 좁힐 수 있습니다. 조건이 없으면 전체 거래를 최신 번호부터 반환합니다.

파일은 UTF-8 BOM 형식입니다. 클릭 과금은 음수, 크레딧 지급과 과금 취소는 양수입니다. 취소 행은 원거래 번호를 담고, 과금 행은 조회 기간 밖에서 취소됐어도 취소 여부를 표시합니다. 자유 입력 사유, 노출 번호, 처리자와 중복 방지 키는 제외합니다.

### 3.7 광고 집계와 심사 보조 조회

- `GET /api/admin/ads/health`는 기존 리포트와 같은 권한과 한국 시간 자정 기준 [from, to)로 조회한다. 날짜별 pipeline_runs의 가장 최근 시도와 마지막 대상일의 원장·과금·노출 품질 검사 결과를 표시한다. 재처리를 실행하지 않는다.
- `GET /api/admin/ads/reports/mart`는 같은 기간에 level(advertiser, campaign, group, creative)과 audience(real 기본, virtual, unknown)를 받는다. `GET /api/advertiser/reports/insights`는 로그인한 광고주 본인의 소재만 준다. from, to는 날짜이고 종료일은 빼며 최대 92일이다. group_by는 creative(기본), campaign, day다. 소재 항목에는 `ad_group_id`와 `campaign_id`가 있다.
- 광고주의 audience는 virtual(기본, 시뮬레이션)과 real이다. 기본값은 `insights.py`의 `DEFAULT_AUDIENCE` 한 곳에 있다. 둘을 합친 값은 없고, `other_has_data`는 다른 쪽에 자료가 있는지다. 두 API 모두 지금 어느 쪽인지 `audience`로 돌려준다.
- 관리자는 `parent_id`로 바로 위 대상의 것만 볼 수 있다(level=campaign이면 광고주 번호). 거르면 `parent`에 번호와 이름이 오고 합계와 추이도 그 범위다. `daily`는 집계한 날마다의 합이며 빠진 날은 없다.
- **`GET /api/advertiser/reports`와 숫자가 다른 이유:** 그 API의 송출과 광고비는 모든 회원을, 유효 노출·클릭·본 사람은 시뮬레이션을 뺀 회원을 센다. 광고비의 날짜도 다르다. 그쪽은 과금한 날, 여기는 광고를 내보낸 날이다.
- **두 API는 같은 행을 읽어 같은 소재와 기간이면 값이 같다.** 하루 한 번 [광고 노출 표 작업](../../data-pipelines/transforms/AD_MART.md#화면이-읽는-숫자)이 `tmi_admin.activity_hourly`에 넣은 소재별 숫자를 더한다. 관리자의 `invalid`, `repeated`, `duplicated`, `reversed`는 광고주의 `invalid_clicks`, `repeat_clicks`, `duplicate_clicks`, `reversed_clicks`다.

| 필드 | 뜻 |
|---|---|
| `follows`, `likes` | 전환한 클릭을 먼저 한 행동으로 나눈 수. 더하면 `conversions` |
| `invalid_clicks` | 30초 안에 같은 소재의 다른 노출을 누름(`repeat_clicks`) + 같은 노출을 거듭 누름(`duplicate_clicks`) + 과금 취소(`reversed_clicks`). `clicks`와 `spend`에는 없음 |
| `ctr`, `cvr`, `cpa` | 유효 클릭 ÷ 유효 노출, 전환 ÷ 유효 클릭(둘 다 %), 금액 ÷ 전환. 분모가 0이면 `null` |
| `spend` | 가상 금액. CPM은 거래가 없어 `null`이고, CPM이 섞인 합계도 `null` |
| `fatigue` | 첫 노출과 4번째부터의 유효 노출률 비교. 30% 넘게 떨어지면 `review`가 참. 어느 쪽이든 노출이 50번보다 적으면 `null`(판단하지 않음). `days`는 계산에 쓴 날 수 |
| `final` | 거짓이면 집계 중. 클릭 뒤 7일이 지나지 않았거나 빠진 날이 있음 |
| `since`, `final_until` | 자료가 처음 있는 날, 조회 기간에서 전환이 확정된 마지막 날 |
| `through` | 숫자에 넣은 마지막 날. 오늘의 [잠정값](../../data-pipelines/transforms/AD_MART.md#낮의-잠정값)이 있으면 오늘, 없으면 어제 |
| `missing_days` | `since`부터 조회 기간 끝까지 집계하지 않은 날. 오늘은 넣지 않음 |
| `state` | `ready`, `partial`(빠진 날 있음), `missing`(자료 없음), `unavailable`(조회 실패) |

- 관리자 응답에만 있는 값: `reach`와 `frequency`는 `ad_reach_daily`의 실제 회원으로 세고, 가상 회원과 구분 불가에서는 `null`이다. `net_charges`는 금액이 남은 노출 수다.
- `GET /api/admin/ad-creatives/{id}/related-reports`는 admin, operator에게 광고주 계정과 연결 게시글의 미처리 신고 건수만 제공한다. 소재 자체 신고로 집계하지 않는다. 최근 변경 사유는 기존 audit 조회 권한을 따른다.

## 4. 실험 관리 (experiments, P1)

| 메서드 | 경로 | 인증 | 설명 |
|---|---|---|---|
| GET · POST | /api/admin/experiments | 분석가·관리자 | 실험 목록·등록(BA04) |
| GET · PATCH | /api/admin/experiments/{key} | 분석가·관리자 | 조회·수정(`draft`일 때만 수정 가능) |
| POST | /api/admin/experiments/{key}/start · /stop · /conclude | 분석가·관리자 | 상태 전이. `running` 중 설정 변경은 409 |
| GET | /api/admin/experiments/{key}/results | 분석가·관리자·광고관리자(소재 실험만) | 변형별 결과 |

### POST /api/admin/experiments

```json
{ "exp_key": "feed_ranking_v2", "title": "팔로잉 탭 정렬 개선", "hypothesis": "…",
  "surface": "feed", "traffic_pct": 50,
  "variants": [{ "key": "control", "weight_pct": 50 }, { "key": "treatment_a", "weight_pct": 50, "config": { "ranking": "engagement" } }],
  "metrics": [{ "metric_key": "feed_engagement_rate", "role": "primary", "mde": 0.02 },
              { "metric_key": "post_hide_rate", "role": "guardrail" }] }
```
- 변형 비율의 합이 100이 아니거나, 주요 지표가 1개가 아니면 422를 보냅니다.
- 배정: `hash(user_id + exp_key) mod 100 < traffic_pct`이면 참여하고, 다시 해시해서 변형을 고릅니다. 비회원은 배정하지 않습니다.

### GET /api/admin/experiments/{key}/results

```json
{ "exp_key": "feed_ranking_v2", "as_of": "2026-12-27", "srm": { "flag": false, "p_value": 0.41 },
  "variants": [
    { "key": "control", "exposed_users": 1520, "metrics": { "feed_engagement_rate": { "value": 0.181 } } },
    { "key": "treatment_a", "exposed_users": 1498, "metrics": { "feed_engagement_rate": { "value": 0.203, "lift_pct": 12.2, "ci": [3.1, 21.3], "p_value": 0.012 } } } ] }
```
`srm.flag`가 켜지면 결과 화면에 "배정 비율 이상, 결과 해석 보류"를 표시합니다.

## 5. 트렌드 분석 (trends)

| 메서드 | 경로 | 인증 | 상태 | 설명 |
|---|---|---|---|---|
| GET | /api/admin/trends/keywords | 운영자·분석가·관리자 | P0 | 키워드 트렌드(TR02) |
| GET | /api/admin/trends/topics | 운영자·분석가·관리자 | P0 | 토픽 목록과 심사 상태 |
| PATCH | /api/admin/trends/topics/{id} | 운영자·관리자 | P0 | 심사 상태 변경과 감사 기록(TR06) |
| GET | /api/admin/trends/keywords/{term}/related | 운영자·분석가·관리자 | P1 | 연관어(TR03) |
| GET | /api/admin/trends/gaps | 분석가·관리자 | P1 | 콘텐츠 갭(TR04) |
| GET | /api/admin/trends/reports?week=2026-W51 | 분석가·관리자 | P1 | 주간 리포트(TR07). `Accept: text/csv` 지원 |
| GET | /api/admin/trends/external?term=&from=&to= | 분석가·관리자 | P1 | 외부 트렌드 비교(TR08) |

### GET /api/admin/trends/keywords

쿼리: `source=content|search|both`, `from`, `to`, `granularity`, `sort=growth|volume|tfidf`, `limit`(최대 100).
```json
{ "items": [{ "term": "눈사람", "source": "content", "doc_count": 140, "unique_authors": 96,
  "growth_rate": 3.4, "tfidf_score": 0.82, "status": "rising", "topic_id": 17 }],
  "freshness": { "computed_at": "…", "is_provisional": true } }
```
- 고유 작성자가 5명 미만인 키워드는 결과에 나오지 않습니다(TR06).
- `status` 값: `rising`(기획서 §4.6 기준 충족), `new`(직전 0건), `insufficient`(표본 부족), `steady`.

`items`는 마지막 완료 구간의 상위 항목이며 `series`는 시작 포함·종료 제외 범위에 완전히 들어오는 구간별 목록입니다. 시간과 한국 날짜는 서로 다른 표를 사용합니다. `source=both`이면 출처별 구간을 각각 제공합니다. 출처 기본값은 `both`, 정렬은 `volume`, 한도는 10입니다. `topic_id`는 검토된 주제 연결이 없으면 null입니다.

각 구간의 `visible_terms`는 공개 키워드 수입니다. 처리한 구간에서 공개 항목이 없으면 0, 작업 미확인 또는 조회 실패면 null입니다. `freshness.state`는 확정(final), 잠정(provisional), 일부 미집계(partial), 미집계(missing), 실패(error)이며 `as_of`는 출처별 최신 완료 구간의 종료 시각 중 이른 값입니다. `lag_seconds`는 요청한 완료 구간 끝까지의 지연이며 확인할 수 없으면 null입니다. [저장·산식·검증](search-keyword-trends.md)을 참고합니다.

### GET /api/admin/trends/gaps 및 GET /api/admin/trends/topics

`day=YYYY-MM-DD`는 한국 시간 어제까지(기본 어제), `limit`은 1~100(기본 50)입니다. [글감 순위 산식](../data/gold-dictionary.md#martkeyword_gap_daily)에 따라 정렬합니다. 조회 시점에도 사전에서 승인한 검색어만 줍니다.

```json
{"day":"2026-12-28","items":[{"id":17,"term":"연말정산","review_status":"pending",
 "reviewed_at":null,"computed_at":"2026-12-28T16:30:00.000Z","content_state":"available",
 "searches":820,"posts":12,"search_to_post_ratio":68.3333333333,"growth_rate":0.25,"zero_rate":0.1}]}
```

- `gaps`는 분석가·관리자용입니다. 증가율과 무결과율은 0.1이 10%입니다. 글이 없으면 `empty`와 0건이며 글당 검색 수는 null입니다. 소수 작성자 보호(`protected`)와 원천 누락(`missing`)은 글 수와 글당 검색 수가 모두 null입니다.
- `growth_rate`는 전일 같은 검색어의 확정치가 10건 이상이고 고유 회원이 5명 이상일 때만 제공합니다. 전일 표본을 검증하지 않은 기존 글감은 `keyword_gap_daily`로 재계산하기 전까지 null을 반환합니다.
- `topics`는 운영자도 조회 가능한 글감 심사 목록입니다. 위 예시에서 `searches`, `posts`, `search_to_post_ratio`, `growth_rate`, `zero_rate`는 제외합니다.

### PATCH /api/admin/trends/topics/{id}

운영자·관리자는 `approved`(승인)와 `held`(보류)를 선택할 수 있습니다. 사유는 1~500자이며 감사 기록에 남습니다. 사전의 검색어 심사는 별개로 유지됩니다.

```json
{"review_status":"approved","expected_status":"pending","expected_reviewed_at":null,
 "expected_computed_at":"2026-12-28T16:30:00.000Z","reason":"글감으로 적절함"}
```

성공하면 변경된 심사 목록의 한 항목을 돌려줍니다. 사전에서 제외됐거나 비활성인 주제는 404, 조회 후 심사나 집계가 바뀌면 409, 보호·미집계 주제의 승인은 422입니다.

### GET /api/admin/trends/external (P1)

`{ "term": "연말정산", "provider": "naver_datalab", "series": [{ "day": "2026-12-10", "external_ratio": 64.2, "tmi_searches": 41, "tmi_posts": 3 }], "correlation": 0.71, "lead_days": 2 }`
- `external_ratio`는 상대 지수(기간 최댓값 100)입니다. 화면에서는 TMI 건수와 다른 축으로 그립니다.
- `lead_days`가 양수면 외부 관심이 TMI보다 그만큼 먼저 움직였다는 뜻입니다. 인과로 해석하지 않습니다.

## 6. 데이터 품질·지표 정의

| 메서드 | 경로 | 인증 | 상태 | 설명 |
|---|---|---|---|---|
| GET | /api/admin/metrics | 운영자·분석가·광고관리자·관리자 | P1 | 지표 사전(DE06): 키·제목·단위·현재 버전·정의 설명 |
| GET | /api/admin/metrics/{key}/versions | 분석가·관리자 | P1 | 정의 변경 이력 |
| GET | /api/admin/freshness | 운영자·분석가·관리자 | P0 | (확장) 파이프라인별 최신성에 `quality` 필드 추가 |
| GET | /api/admin/data/assets | 분석가·관리자 | P1 | 데이터 카탈로그·거버넌스 등록부(DE08·DE10): 자산 키, 계층, 소유 서비스, 개인정보 등급, 보존 기간, 접근 역할 |
| POST | /api/admin/ask | 운영자·분석가·관리자 | P2 | AI 지표 질문하기(BA07) |

```json
{ "pipelines": [{ "name": "activity_stream", "last_event_at": "…", "computed_at": "…", "lag_seconds": 42,
  "quality": { "status": "warning", "failed_checks": ["events_dup_rate"], "since": "…" } }] }
```
- 품질 검사 상세·실행 이력·배치 실행 기록(`dq_check_runs`·`pipeline_runs`)은 Grafana 대시보드에서 봅니다(기획서 §4.11·§5.7). 관리자 API로 따로 노출하지 않습니다.
- 재처리·백필은 API가 아니라 배치 작업의 `--date`·`--from/--to` 인자로 실행합니다(DE04·DE07).

### POST /api/admin/ask (P2)

요청 `{ "question": "지난주 신규 가입자의 D1 리텐션은?" }`
응답 `{ "answer": "…", "used": [{ "metric_key": "retention_d1", "metric_version": 1, "from": "…", "to": "…" }] }`
- LLM에 주는 도구는 지표 사전 조회와 통계 API 호출뿐입니다. 원시 이벤트·개인정보·회원 조치 API는 주지 않습니다.
- 질문과 사용한 지표는 감사 로그에 남깁니다. 모델·키 선택은 Q-14에서 정합니다.
