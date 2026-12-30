# 계정 성장 분석 Phase 5 · 관리자 제공 테이블

- ID TMI-CRG-P5-001 · 2026-12-30 · 상태 **설계 승인** · CRG-F2/F3
- [소유자 결정](creator-growth-pipeline.md#phase-56-소유자-결정-2026-12-30) · [요청서 6](../planning/data-requests/06-creator-growth.md#5-함께-개발할-기능) · [Phase 6 API](creator-growth-admin-api.md) · [ERD](erd.md#103-계정-성장-분석-제공-표)

## 구현과 게시 조건

[031번 마이그레이션](../../database/migrations/031_create_creator_admin_tables.sql)은 `tmi_admin`에 작성자 주간 지표 `creator_weekly`, 주별 게시 상태 `creator_weekly_publications`, 심사 이력 `creator_reviews`를 추가합니다. [관리자 ORM](../../services/admin/backend/tmi_admin/modules/admin/creators/models.py)에서 세 표를 매핑합니다. [설치 검증](../../database/schema/README.md#2-설치-결과-검증)으로 지표 정의 4개, 품질 규칙 4개, 게시 행 수 불일치 0건을 확인하세요.

[주간 게시 작업](../../data-pipelines/transforms/CREATOR_WEEKLY.md#관리자-제공-표에-게시-phase-5)은 `clean.users`와 `mart.fact_creator_week`가 구현된 뒤 다음 조건을 검사합니다.

1. 월요일에 시작하는 7일의 이벤트와 일요일 회원 사본, 마지막 수신일의 원본과 일별 품질 검사 기록이 있어야 합니다. 확정 주는 일요일부터 7일 뒤까지 수신한 자료를 사용합니다.
2. 계정 성장 품질 검사 4개의 결과가 모두 있고 DQ-CR01·02는 통과해야 합니다. DQ-CR03·04 경고는 게시 상태에 보관합니다.
3. [게시 코드](../../data-pipelines/transforms/creator_weekly_serving.py)가 행 수·합계·NULL 수·지문을 대조합니다. 한 주의 지표와 게시 상태를 한 트랜잭션으로 교체합니다. 검증에 실패하면 이전 게시와 심사 이력을 유지합니다. 같은 게시 번호와 같은 지문은 다시 쓰지 않습니다.

아래 1장의 **관측**은 설계 당시 커밋 기준입니다. 당시의 `planned` 상태와 배치 범위는 현재 [표 목록](../../contracts/lake/tables.json)과 다릅니다.

## 1. 근거와 상태

| 상태 | 근거와 범위 |
| --- | --- |
| 관측 | 2026-12-30 GitHub `origin/develop` [72205da](https://github.com/encore-ai-campus/mlo-03-p3-team3/tree/72205da0e9631535d4a29f083d07c83bcc71fdc7). [CREATOR_WEEKLY.md](../../data-pipelines/transforms/CREATOR_WEEKLY.md)와 [#503](https://github.com/encore-ai-campus/mlo-03-p3-team3/pull/503)의 배치는 조치 사본만 쓴다. 스케줄은 매일 06:30 KST로 선언되어 있다. [표 목록](../../contracts/lake/tables.json)에서 `clean.posts`·`clean.follows`는 `built`, `clean.users`와 `mart.fact_creator_week`는 `planned`다. `clean.members_db`를 새 회원 차원으로 간주할 수 없다. |
| 관측 | [db_daily.py](../../data-pipelines/transforms/db_daily.py)는 `clean.follows`에 `created_at`·`captured_at`을 남긴다. 실행 시점의 사본을 KST 전날 `dt`에 쓰고 한 번 저장한 날짜는 다시 뜨지 않는다. 예를 들어 월요일 05:50에 성공한 실행의 일요일 `dt`를 사용한다. 삭제된 팔로우를 되살릴 수 없으므로 주말 수치의 근사값이다. |
| 관측 | [Draft #511](https://github.com/encore-ai-campus/mlo-03-p3-team3/pull/511) [64e3db5](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/64e3db5047ae558dbd080f01514510be2f67da40/data-pipelines/transforms/mart.py)의 `received_rows()`·`received(grain="day"\|"week")`가 작성자에게 받은 반응을 붙이고 기간 내 고유 쌍을 센다. `creator_weekly.week()`은 결과를 반환하고 Gold에 쓰지 않는다. 회원 사본이 없으면 운영자 제외를 건너뛰는 경로가 있으므로 관리자 게시에는 별도의 필수 조건이 필요하다. 요청서 5의 `member_retention.RECEIVED` 전환과 완료 기준 조정도 후속이다. |
| 관측 | 로컬 참조 `.docs/db/{README,admin-analytics,admin-data,admin-moderation,sns-accounts}.md`, [설치 SQL](../../database/schema/install.sql), [관리자 ORM](../../services/admin/backend/tmi_admin/modules/admin/models.py)을 대조했다. 집계 표의 논리 참조와 `admin_audit_logs.actor_id`의 물리 FK, `users.handle`과 `profiles.nickname`의 분리, `BIGINT UNSIGNED` ID 관례를 따른다. 저장소 코드·DDL에서 확인한 사항이며 실제 배포 데이터 상태는 미검증이다. |
| 확정 | 가상 회원은 동일 집계하고 `is_virtual`만 표시한다. 좋아요와 북마크는 주 안에서 (회원, 게시물) 고유 쌍을 센다. 자기 활동, 운영자, 광고 게시물, 비회원 노출은 제외한다. 광고주 프로필의 일반 글은 포함한다. 반응률 분모는 회원의 피드 노출이고 100 미만이면 NULL이다. 운영자가 승인·보류를 기록하고 보상은 수동이다. 스키마 적용은 Owner의 별도 승인 대상이다. |
| 설계 승인 | Spark가 Gold를 만들고 같은 작업의 SQLAlchemy 연결이 MariaDB로 제공한다. API는 제공 표만 읽고 계산과 재처리는 Spark가 맡는다. [표 규칙 T2·T7·T9](../data/table-rules.md#2-지킬-것)에 따라 기존 레이크 표와 공용 함수를 사용한다. |
| TBD | Phase 4의 실제 Gold 스키마, 주별 완료 정보, 버전·순서 계약, 오래된 주 복구 범위와 `clean.users` 전환 시점. 운영 GRANT·타이머·적재 성공 여부는 각 담당이 확인한다. |

```mermaid
flowchart LR
  S[Silver와 조치 사본] --> G[Phase 4 Gold 주별 결과]
  G --> P[Phase 5 주 단위 검증과 게시]
  P --> W[(MariaDB 주 상태와 계정별 지표)]
  W --> A[관리자 FastAPI] --> V[관리자 Vue]
  A --> R[(심사 이력과 감사 로그)]
```

## 2. MariaDB 스키마

InnoDB, `utf8mb4_unicode_ci`, UTC `DATETIME(3)`를 기본으로 한다. 아래 `NOT NULL` 열은 모두 필수이며 별도 기본값이 없다. 불리언은 0/1 CHECK를 둔다. `week_start`는 KST 월요일이고 `WEEKDAY(week_start)=0`을 검사한다.

### creator_weekly

한 행은 게시된 기준 주의 작성자 한 명이다. PK는 `(week_start, author_id)`다. 작성자 ID는 `tmi.users.id`에 대한 논리 참조이며, 계정·Gold 정정 및 보존 종료가 심사 삭제로 전파되지 않는다. 주 게시 상태를 먼저 준비하고 `week_start`는 아래 게시 표를 `ON DELETE RESTRICT`로 참조한다.

| 열 | 자료형 | NULL과 제약 |
| --- | --- | --- |
| `week_start`, `author_id` | `DATE`, `BIGINT UNSIGNED` | NOT NULL. 월요일, ID > 0. |
| `post_count`, `hidden_post_count` | `BIGINT UNSIGNED` | NOT NULL. 해당 기간 측정값 0은 활동 없음. 숨김은 글 생성 주와 무관하게 그 주에 숨긴 고유 글 수. |
| `received_exposure_count`, `received_view_count`, `viewer_count` | `BIGINT UNSIGNED` | NOT NULL. 회원 피드 노출, 회원 열람, 둘 중 하나 이상인 주 단위 고유 회원 수. 주 사이 `viewer_count` 합산 금지. |
| `received_like_count`, `received_bookmark_count`, `received_comment_count`, `received_follow_count` | `BIGINT UNSIGNED` | NOT NULL. 기존 Gold 원천 횟수. 좋아요·북마크는 고유 쌍, 댓글·팔로우는 생성 이벤트. |
| `follower_count`, `lost_follower_count` | `BIGINT UNSIGNED` | NULL. 해당 주 사본이 없으면 주말 팔로워 수 미상. 직전·해당 주 사본 중 하나가 없거나 항등식이 유효하지 않으면 잃은 수 미상. 음수는 0으로 보정하지 않고 DQ에 기록한다. |
| `follower_net` | `BIGINT` | NULL. `lost_follower_count`가 NULL이면 NULL, 그 외 `received_follow_count - lost_follower_count`. 게시 시 산출하고 signed 산식·NULL 동치를 CHECK로 검사한다. |
| `engagement_rate`, `engagement_change_ratio` | `DECIMAL(7,4)` | NULL. 노출 100 미만이면 반응률 미산출. 4주 비교는 현재 또는 기준 반응률이 NULL·0이면 미산출. 비율은 배수로 저장하고 음수 금지. 1 초과 가능. |
| `engagement_up_streak_weeks` | `SMALLINT UNSIGNED` | NOT NULL. 직전 주보다 오른 연속 비교 횟수. 미산출 값이나 끊긴 주에서 0으로 재시작. |
| `active_week_count_8w`, `history_week_count` | `TINYINT UNSIGNED` | NOT NULL. `0 <= active_week_count_8w <= history_week_count <= 8`. 관측 가능 기간의 글 작성 주 수와 관측 가능 주 수. |
| `sanction_count` | `BIGINT UNSIGNED` | NULL. 조치 사본 미수집·불완전이면 미상. 완전한 원천에서 조치가 없으면 0. |
| `is_suspended`, `is_virtual` | `BOOLEAN` | NULL. 적격 회원 여부가 확인된 행에서 해당 시점의 상태·표시값을 모르는 경우. `false`는 확인된 값. 운영자 여부를 확인할 회원 사본 자체가 없으면 주 전체 게시를 막는다. |

`history_week_count`는 가입 및 원천 보존으로 관측할 수 있는 달력상의 주를 기준으로 한다. 관측 가능한 주에 작성자 행이 없으면 활동 0주로 계산하고 원천이 없던 주는 관측 기간에서 제외한다. 4주 기준 반응률은 이전 달력 4주의 반응 합/노출 합이다. 이전 4주를 모두 관측하지 못했거나 회원 노출 합이 100 미만이면 변화 비율은 NULL로 두고 작성자 행을 유지한다(소유자 승인). 조회는 NULL을 뒤에 정렬한다. Phase 4에서 원시 합으로 계산하고 최종 투영에서 소수점 4자리 HALF_UP을 한 번 적용한다. 999.9999 초과, 범위를 벗어난 카운트, 필수 NULL은 변환·잘림 없이 게시를 중단한다. API에 숫자로 내보내는 횟수는 JavaScript 안전 정수 범위(`0..9007199254740991`, 순증은 양·음)를 게시 검증에 포함한다.

### creator_reviews

append-only다. 한 행은 심사 한 건이고 PK는 `id`다. `(week_start, author_id)`를 재심사할 때 새로 추가한다. 가장 큰 `id`가 최신 결정이다. `creator_weekly` 또는 게시 표에 물리 FK를 두지 않는다. `reviewer_id`는 `tmi.users.id`에 대한 논리 참조이며 계정 정리와 독립적으로 보존한다. 기존 감사 표의 `actor_id` FK는 현행 제약을 따른다.

| 열 | 자료형 | NULL과 제약 |
| --- | --- | --- |
| `id`, `author_id`, `reviewer_id` | `BIGINT UNSIGNED` | NOT NULL, 양수. `id` AUTO_INCREMENT. 심사자는 세션의 계정 ID. |
| `week_start` | `DATE` | NOT NULL, KST 월요일. |
| `decision` | `VARCHAR(8)` ASCII 이진 비교 | NOT NULL. CHECK `approved\|held`. |
| `note` | `VARCHAR(500)` | NULL. 승인 메모 생략, 공백만 있는 메모는 정규화 후 NULL. 보류는 공백 제거 후 1~500자. CHECK로 보류의 NULL·빈 문자열을 막고 애플리케이션에서 유니코드 공백을 검증한다. |
| `idempotency_key` | `VARCHAR(36)` ASCII 이진 비교 | NOT NULL, 전역 UK. 소문자 표준 UUID v4 문자열만 수용. 응답·감사 기록에서 제외. |
| `expected_review_id` | `BIGINT UNSIGNED` | NULL. 요청자가 이력 없음 상태를 보았으면 NULL, 그 외 이전 최신 결정 ID. 양수 검사와 서비스 내 비교, FK 없음. |
| `publication_id`, `metric_version`, `metric_computed_at` | `BIGINT UNSIGNED`, `VARCHAR(32)` ASCII, `DATETIME(3)` | 모두 NOT NULL. 당시 기준 주 게시 번호, 지표 정의 버전, Gold 계산 시각. |
| `metric_snapshot` | `JSON` | NOT NULL. 당시 화면 판단 지표(§3), 판본·확정 표시를 보존. 사용자명·메일·게시물 본문·메모·인증값 제외. |
| `created_at` | `DATETIME(3)` | NOT NULL, DB 기본 `CURRENT_TIMESTAMP(3)`, UTC 세션. |

### creator_weekly_publications

한 행은 게시된 주 하나다. PK `week_start DATE`, 모두 NOT NULL. `publication_id BIGINT UNSIGNED`(양수, 대상 주별 Gold 검증 완료본 증가 번호), `metric_version VARCHAR(32)` ASCII(정의 묶음), `is_final BOOLEAN`, `computed_at DATETIME(3)`(Gold 계산 UTC), `published_at DATETIME(3)`(MariaDB 게시 UTC), `row_count BIGINT UNSIGNED`, `source_fingerprint CHAR(64)` ASCII(정규화 산출물·입력 버전의 SHA-256 소문자 16진수), `quality_warning JSON`(체크 ID·심각도·결과 목록, 미발생 시 빈 배열). `member_removal`을 포함한 개인 정정은 게시 번호 증가로 표시한다. 지표 행에서 `is_final`·`computed_at`·`metric_version`을 중복 저장하지 않고 이를 함께 읽는다.

주 상태가 없으면 미게시이고, 상태의 `row_count=0`이면 검증된 빈 주다. 이 PK를 게시·심사 트랜잭션의 잠금 기준으로 사용한다. 기존 `aggregation_freshness`는 작업당 한 줄이고 `pipeline_runs`는 실행 결과만 담으므로 빈 주의 확정·버전·방금 게시한 경고를 표현할 수 없다. 독립 표의 대안은 지표 표에 가상 작성자 행을 두는 방법이다. 그 경우 모든 조회·합계·FK·정합성 검사에서 예외가 필요하다.

### 인덱스와 쿼리

| 표 | 키 순서 | 쿼리 |
| --- | --- | --- |
| `creator_weekly` | PK `(week_start, author_id)`, IDX `(author_id, week_start)` | 주 교체·주 작성자 조회·보존 삭제, 작성자 상세 기간 범위. |
| `creator_weekly` | IDX `(week_start, active_week_count_8w DESC, engagement_up_streak_weeks DESC, author_id ASC)` | 꾸준함 정렬과 후보 활동 주 범위. |
| `creator_weekly` | IDX `(week_start, engagement_change_ratio DESC, author_id ASC)`, IDX `(week_start, follower_net DESC, author_id ASC)` | 변화율·순증은 각각 비NULL과 NULL 범위를 이어 keyset 조회. 제재 및 활동 필터는 같은 WHERE 적용. |
| `creator_reviews` | UK `(idempotency_key)`, IDX `(week_start, author_id, id)` | 재전송 조회, 작성자·주별 최신 결정/전체 이력, 요약 카드의 최신 행 집계. |
| `creator_reviews` | IDX `(week_start, id)`, IDX `(author_id, id)`, IDX `(created_at, id)` | 주 전체·계정 전체 이력, 순서가 정해진 감사 보존 삭제. |
| `creator_weekly_publications` | PK `(week_start)` | 주 상태·행 수·게시 번호 확인, 발행 트랜잭션 잠금과 기간 삭제. |

테이블 전체의 일회성 집계는 요청의 일관 읽기에서 시행한다. `EXPLAIN`은 배포 대상 버전과 같은 격리 MariaDB에서 설정된 후보 필터 및 필터 해제·세 정렬·NULL 뒤쪽·동점·해당 주 최신 심사·작성자 기간을 확인한다. 이 문서 시점에는 실행 계획과 처리 시간이 미검증이다.

## 3. 게시, 재처리와 심사 연결

1. Gold는 완료된 주의 필수 입력과 원천 기준 시각, 지표 버전, 파티션 식별 정보, 행 수, 검사 결과, fingerprint, 주별 증가 게시 번호를 내보낸다. Phase 4에서 산출물과 완료 정보의 원자적 게시 방식을 정한다. 번호는 run 재시도에 유지되고 새로운 원천 정정·정의 변경·확정 승격에서만 증가한다. 동일 번호와 다른 fingerprint는 오류다.
2. KST 월요일 직후 닫힌 주는 `provisional`이다. 그 다음 월요일의 `lake_daily`가 해당 주의 마지막 일요일에 대한 7일 지연 창까지 반영했고 필수 7일과 사본의 완료·중요 검사 통과를 확인한 뒤에만 `final`로 승격한다. 날짜와 타이머만으로 승격하지 않는다. 회원 적격성의 근거는 필수다. 원천 미완료·중요 검사 오류는 기존 게시를 유지한다. 이전 팔로워/조치처럼 승인된 선택 의존성만 미상으로 표시할 수 있다. 최근 주는 필요한 확정 주 산출 뒤 게시한다.
3. Phase 4의 `DQ-CR01`은 키 중복 0, `CR02`는 원천 건수의 분류 보존(동일 필터의 `acts()`와 대조, 주 고유 쌍 중복제거 수 별도), `CR03`은 작성자 미연결 비율 >1% 경고, `CR04`는 같은 사본의 팔로워 표본 최대 20명 비교 경고다. 게시 전에 Gold↔MariaDB의 키·행 수·핵심 합·NULL 건수·정규화 fingerprint를 확인한다. CR01/02 실패·미검사나 산출값 손실은 게시 차단, 경고만 있으면 경고 목록과 함께 게시한다. 회원 사본 누락을 CR03 경고로 치환하지 않는다.
4. Gold 전량은 트랜잭션 밖에서 제한된 배치 크기로 검증한 뒤 한 InnoDB 트랜잭션에서 해당 주 PK를 확보하고 잠근다. 신규 주는 PK 유일 삽입으로 서로의 생성을 직렬화한다. 이미 게시한 번호·fingerprint이면 시각과 심사에 손대지 않고 성공으로 반환한다. 낮은 번호나 확정→잠정은 거부한다. 새 번호이면 주 전체 DELETE → 묶음 INSERT → 정합성 대조 → 게시 상태·DQ·freshness를 갱신하고 커밋한다. `save_checks(Connection, ...)` 형태의 [트랜잭션 재사용](../../data-pipelines/transforms/lake_daily.py)을 따른다. 실패 시도는 `pipeline_runs`로 추적하고 게시에 노출된 DQ·freshness는 기존 주와 함께 유지한다. 과거 정정의 별도 이력은 실행 기록에 남긴다. **구현 변경(2026-12-30, PR B):** `aggregation_freshness`에는 쓰지 않는다. 관리자 상단 바(`/api/admin/freshness`)가 모든 행의 최대 지연으로 상태를 정해 주 단위 행이 있으면 v0.29.0을 포함한 모든 슬롯에서 화면 전체가 늘 지연으로 보이고, 계정 성장 API는 이 행을 읽지 않는다. 주의 계산·게시 시각은 `creator_weekly_publications`가 담는다.
5. 읽기는 한 요청의 일관 스냅샷에서 상태·지표·심사를 조회한다. 커밋 전 실패는 롤백, 커밋 응답 유실은 주의 게시 번호·fingerprint를 재확인하고 같은 입력을 재시도한다. 원본이 불완전하거나 보존 범위를 넘어서면 기존 제공값을 유지하고 원천 복구 승인을 받는다. 잘못된 게시를 되돌릴 때는 검증된 결과를 더 높은 정정 번호로 다시 게시하며, 가림/삭제 요청을 반영한 버전만 복원한다.
6. 늦은 이벤트·삭제·상태 정정으로 Gold에서 사라진 계정은 주 교체로 함께 사라진다. 원천 정정의 영향은 4주 비교의 다음 4주, 꾸준함의 다음 7주, 상승 연속 구간이 끊길 때까지, 팔로워 항등식의 다음 주까지 추적한다. 적용 순서는 오래된 주부터이며 원자성의 단위는 한 주다. 원천 유실과 확인된 빈 파티션을 구분한다. 일반 게시물 삭제의 과거 받은 활동 집계는 §2 파이프라인 정의를 따르고 개인정보 정정·삭제는 승인된 별도 정정 입력으로 처리한다.
7. 심사와 감사 한 건은 같은 트랜잭션에서 추가한다. 심사 당시 `CreatorWeek` 숫자·상태(이름과 결정 미포함), 게시 번호·지표 버전을 보존한다. 재게시로 해당 작성자의 심사 근거 지표·상태·지표 버전이 달라지거나 지표 행이 없어지면 기존 승인·보류는 이력에 유지하고 화면에 근거 변경을 표시한다. 게시 번호·시각만 달라지고 해당 작성자의 심사 근거가 같으면 변경 표시를 붙이지 않는다. 새 심사 요청은 현재 게시 번호를 확인한다.

## 4. 보존과 삭제

- 주간 지표·주 게시 상태는 해당 주 종료 후 KST 365일 경과 시 지표부터 제거한다. 만료된 주는 배치 재실행으로 되살리지 않는다. Gold·Silver의 서로 다른 보존 기간 때문에 365일 전체를 원천에서 다시 만들 수 있다는 보장은 없다.
- 심사 본문·멱등 키·판단 근거 및 해당 감사 이벤트는 **730일** 보존한다. 기간 기준은 심사 UTC 생성 시각이다. 평상시 앱과 배치에 심사·감사 UPDATE/DELETE를 주지 않는다. 보존 종료·삭제 요청은 승인된 데이터 관리 작업에서 대상·이유·기간을 확인하고 심사와 대응 감사 정리를 함께 처리한다. 개별 법적 보존 예외와 백업 만료·복구 후 삭제 절차는 실행 전 소유자가 확인한다.
- 탈퇴 회원/프로필 없는 계정의 이름은 현재 조인에서 숨긴다. 승인된 개인 삭제 절차는 Gold·관리자 지표의 재게시, 별도 심사·감사 접근 제한/가명화 또는 삭제, 로그·백업 만료 범위를 정한다. 기존 감사 actor FK를 자동 삭제로 바꾸지 않는다. 메모에 개인정보를 적지 않도록 안내하고 일반 운영 로그에서 메모·멱등 키·사용자 식별 필드를 제거한다.

## 5. 번호와 구현 순서

2026-12-30 확인 시 `origin/main` [af56e8f](https://github.com/encore-ai-campus/mlo-03-p3-team3/tree/af56e8fb9ce7d26db1389050ffce4afeea68236e)의 마지막은 `026_hidden_posts.sql`, `origin/develop` [72205da](https://github.com/encore-ai-campus/mlo-03-p3-team3/tree/72205da0e9631535d4a29f083d07c83bcc71fdc7)은 `030_add_search_reformulations_daily.sql`이다. 열린 [#509](https://github.com/encore-ai-campus/mlo-03-p3-team3/pull/509)는 develop→main에 동일한 027~030을 포함한다. [#511](https://github.com/encore-ai-campus/mlo-03-p3-team3/pull/511)·[#508](https://github.com/encore-ai-campus/mlo-03-p3-team3/pull/508)·[#502](https://github.com/encore-ai-campus/mlo-03-p3-team3/pull/502)의 변경 목록에는 마이그레이션이 없다. 확인한 범위의 **다음 후보 031**, 문서의 예전 025 기준을 대체한다. **예약 미완료.** 팀 채널의 별도 예약은 미확인으로, 구현 직전 최신 main/develop과 열린 PR을 다시 조회하고 콘텐츠 담당이 번호를 예약한다.

| 순서 | 구현 PR 위치와 작업 |
| --- | --- |
| 1. 의존성과 번호 예약 | 승인된 [ERD](erd.md#103-계정-성장-분석-제공-표)를 기준으로 Gold 계약을 확인하고 번호를 예약한다. Phase 4가 `contracts/lake/tables.json`, `docs/data/gold-dictionary.md`와 Gold 완료 정보를 동기화한다. |
| 2. 호환 DDL·설치본 | 새 `database/migrations/031_create_creator_admin_tables.sql`(후보 이름)을 추가한다. 상태 → 지표 → 심사 → 자산/정의 등록 순으로 진행한다. 기존 설치는 새 번호 순서, 신규 설치는 [database/schema/install.sql](../../database/schema/install.sql)의 생성 및 INSERT 절, [README.md](../../database/schema/README.md)의 업그레이드 절과 [verify.sql](../../database/schema/verify.sql)의 검증을 함께 맞춘다. 기존 설치본을 운영 DB에 재실행하지 않는다. |
| 3. ORM·메타데이터 | 새 `services/admin/backend/tmi_admin/modules/admin/creators/models.py`에 `creator_*` 매핑을 둔다. 기존 [admin/models.py](../../services/admin/backend/tmi_admin/modules/admin/models.py)의 `AuditLog`를 사용한다. `data_assets`는 새 설치본 하단과 새 마이그레이션에 계정 지표·심사·게시 상태의 분류/권한/보존을 등록한다. `metric_definitions`도 같은 두 SQL에서 `creator_engagement_rate`, `creator_engagement_change_ratio`, `creator_active_weeks_8w`, `creator_follower_net`의 버전·정의를 함께 넣는다. `dq_checks` 등록은 [lake_daily.py](../../data-pipelines/transforms/lake_daily.py)의 `CHECKS`·`save_checks` 및 새 SQL 초기 정의를 동기화하고 `dq_check_runs`에는 성공적으로 게시한 주의 검사 결과를 쓴다. |
| 4. GRANT·격리 검증 | 로컬 경로 [infra/local/grants.sql](../../infra/local/grants.sql). 관리자 앱은 새 표 SELECT와 심사/감사 INSERT만 필요하다. 게시 작업은 `creator_weekly`, 주 상태, freshness 및 DQ에 필요한 읽기·쓰기만 보유한다. [CREATOR_WEEKLY.md](../../data-pipelines/transforms/CREATOR_WEEKLY.md)와 [LAKE_DAILY.md](../../data-pipelines/transforms/LAKE_DAILY.md)에 배치 권한 기준을 적고 운영 GRANT는 별도 승인한다. 격리 MariaDB에서 빈 설치와 030 업그레이드를 각각 검증하고 권한별 거부, 행 잠금, 트랜잭션 롤백, 실행 계획을 검사한다. |
| 5. 제공 전환 | [creator_weekly.py](../../data-pipelines/transforms/creator_weekly.py)에 게시 단계를 붙이고 새 `tests/backend/tests/events/test_creator_weekly_serving.py`에서 검증한다. 구·신 슬롯 공존 동안 추가형 DDL → 게시 및 데이터 검증 → 서버 API → access 메뉴·Vue 순서로 켠다. DDL은 암시 커밋되므로 DDL 전에 백업 및 단계별 중지 지점을 확인한다. 실패 시 메뉴·신규 쓰기를 중지하고 추가 표는 다음 수정까지 보존한다. 대상 데이터를 폐기하는 조치는 별도 승인을 받는다. |

마이그레이션은 별도 구현 PR에서 작성하고, 운영 적용은 소유자에게 별도로 승인받는다. 구현 전 확인 사항과 검증 사례는 [API 문서 §5](creator-growth-admin-api.md#5-남은-결정과-검증-사례)에 모았다.
