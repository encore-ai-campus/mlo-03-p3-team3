# 안전 관제 API

관리자(`admin`)와 운영자(`operator`)가 신고를 맡아 검토하고 결과를 기록하는 절차입니다. [관리자 앱](../services/admin/README.md)에 로그인한 뒤 `GET /api/admin/access`의 `role`과 `sections`를 확인하세요. [권한 검사](../services/admin/backend/tmi_admin/modules/admin/access.py)는 요청마다 적용됩니다.

## 신고와 사건 검토

### 계정 상세

`GET /api/admin/users/{handle}`은 작성한 글 수(`post_count`), 계정 대상 신고 수(`report_count`), 최근 10건의 계정 조치 종류와 시각(`history`)을 반환합니다. 신고자, 조치 담당자와 다른 담당자의 감사 사유는 제공하지 않습니다.

### 신고 검토

1. [신고 목록](../services/admin/backend/tmi_admin/modules/admin/reports/router.py)에서 `GET /api/admin/reports`로 게시글·댓글·회원 신고를 조회하세요. 응답에는 신고자 식별자가 없습니다.
2. 사건이 없는 신고는 `POST /api/admin/reports/{report_id}/review`로 맡으세요. 같은 대상의 미배정 신고(`received` 또는 `pending`)를 잠근 뒤 한 사건으로 묶습니다. 이미 열린 사건은 `PATCH /api/admin/incidents/{incident_id}`로 맡으세요. [배정 처리](../services/admin/backend/tmi_admin/modules/admin/reports/service.py)가 사건과 연결된 신고를 `in_review`로 바꾸고 감사 로그를 남깁니다. `409`가 나오면 최신 담당자와 상태를 다시 조회하세요.
3. `GET /api/admin/incidents/{incident_id}`에서 처리 이력을 확인하세요. 원문이 필요할 때만 `?reveal=true`를 지정하세요. 실제로 원문을 제공하면 열람 기록을 남깁니다. 삭제됐거나 탐지 이후 버전이 바뀐 원문은 제공하지 않습니다.
4. 담당자가 [`POST /api/admin/actions`](../services/admin/backend/tmi_admin/modules/admin/actions/router.py)에 UUID 형식의 `Idempotency-Key` 헤더와 `incident_id`, 대상, 조치 종류, 사유를 보내세요. 성공하면 `201`을 반환합니다. 경고(`warn`), 게시글·댓글 숨김과 복원을 지원합니다. 회원 정지는 별도 회원 패널에서 검토하세요.

[종결 처리](../services/admin/backend/tmi_admin/modules/admin/actions/service.py)는 사건과 관련 신고를 기각 시 `dismissed`, 조치 시 `actioned`로 변경합니다. `GET /api/admin/audit`에서 관리자는 전체 기록을, 운영자는 본인 기록만 조회할 수 있습니다.

### 이의제기

`GET /api/admin/appeals`에서 상태와 커서로 대상을 찾아 `PATCH /api/admin/appeals/{appeal_id}`에 `status`와 `decision_note`를 보내세요. 접수(`received`) 또는 검토 중(`in_review`)인 건에 대해 원결정 유지(`upheld`)나 번복(`reversed`)을 기록합니다. 원처리자와 신청자는 재심할 수 없습니다. 숨김이나 정지를 취소할 때 같은 대상에 관련 후속 조치가 있으면 `409`를 반환합니다.

[재심 및 품질 조회](../services/admin/backend/tmi_admin/modules/admin/appeals/service.py)의 `GET /api/admin/quality`는 한국 시간 전날의 `safety_daily` 성공 기록이 있으면 전날까지 7일간 규칙별 사건·탐지·조치·기각 수를 반환합니다. 성공 기록이 없으면 최근 7일 내 종결한 사건에서 규칙별 조치·기각 수를 조회합니다.

### 사건과 탐지

`GET /api/admin/incidents`는 `source`, `severity`, `assignee`(`me` 또는 `none`), `status`와 커서를 지원합니다.

관리자만 `POST /api/admin/detection/scans`로 활성 정책을 [수동 실행](../services/admin/backend/tmi_admin/modules/admin/detection/service.py)할 수 있습니다. M02(표현)·M03(링크)는 시간 창 내 최근 수정된 공개 글 또는 댓글 최대 1,000개를, N01·N02는 같은 창 안의 작성 빈도를 조회합니다. 정책·대상·버전 또는 구간별 중복을 방지하고 실행 기록을 남깁니다.

수동 검사는 DB를 조회합니다. Kafka 또는 Spark 작업을 시작하지 않습니다. 자동 탐지는 [Spark 작업](../data-pipelines/transforms/ABUSE_WATCH.md)이 같은 정책으로 N01·N02의 사건을 만들며 해당 정책이 있으면 N03·N07도 처리합니다.

## 정책과 운영 권한

[정책과 역할 관리](../services/admin/backend/tmi_admin/modules/admin/policies/router.py)는 관리자 전용입니다.

| 요청 | 입력과 처리 |
| --- | --- |
| `GET /api/admin/policies` | 규칙별 버전을 조회합니다. |
| `POST /api/admin/policies` | `rule_code`(M02·M03·N01·N02), 최신 `base_version`(최초 0), `target`, `window_seconds`(1~86,400), `threshold`, `severity`, `active`, `terms`(M02만), `reason`을 받습니다. |
| `PATCH /api/admin/users/{handle}/role` | 현재 역할 `expected`, 새 `role`(`member`·`operator`·`analyst`), `reason`을 받습니다. 정상 계정만 변경할 수 있습니다. 관리자 부여와 본인 역할 변경은 금지합니다. |

정책을 복원하려면 이전 설정을 불러와 활성 여부를 선택한 뒤 새 버전으로 저장하세요. 같은 버전을 동시에 수정하면 `409`를 반환합니다. 정책 저장과 검사는 별도이며 자동 제재는 없습니다.

역할을 변경하면 대상의 기존 세션을 만료하고 변경 전후 역할과 사유를 감사 로그에 기록합니다.
