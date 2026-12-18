# 안전 관제 API

### 계정 상세

회원 상세 응답에 post_count(작성 글), report_count(계정 대상 신고), history(최근 10개 계정 조치 종류와 시각)를 추가한다. 신고자·조치 담당자·타인 감사 사유는 제공하지 않는다.

### 신고 검토

`GET /api/admin/reports`에서 게시글·댓글·회원 신고를 조회한다. `POST /api/admin/reports/{id}/review`는 미배정된 동일 대상 신고를 잠금 후 한 사건으로 묶는다. 원문은 열람 시 감사하며 신고자 식별자는 제외한다. `POST /api/admin/actions`는 경고(warn)와 댓글 숨김·복원을 추가 지원한다. 회원 정지는 별도 회원 패널에서 검토한다.

### 이의제기

`GET /api/admin/appeals`는 상태와 커서를 받는다. `PATCH /api/admin/appeals/{id}`에 status(upheld/reversed)와 decision_note를 보낸다. 원처리자와 신청자는 재심할 수 없으며 재심자는 이후 조치가 없는 경우에만 복원할 수 있다. `GET /api/admin/quality`는 최근 7일 내 종결한 사건의 규칙별 조치·기각 수다.

### 사건과 탐지

`GET /api/admin/incidents`는 source, severity, assignee(me/none), status와 커서를 지원한다. 관리자만 `POST /api/admin/detection/scans`로 활성 정책을 실행할 수 있다. M02(표현)·M03(링크)는 시간 창 내 최근 수정된 공개 글 또는 댓글 최대 1,000개, N01·N02는 같은 창 안의 작성 빈도를 조회한다. 정책·대상·버전 또는 구간별 중복을 방지한다. DB 조회 기반 수동 검사이며 Kafka 또는 Spark 작업을 시작하지 않는다.
