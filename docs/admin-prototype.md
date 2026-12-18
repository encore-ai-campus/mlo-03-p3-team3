# 관리자 프로토타입

공용 로그인과 세션 쿠키를 사용한다. `GET /api/admin/access`는 현재 세션의
`role`과 허용된 메뉴 `sections`를 반환한다. 미인증은 401, 일반 회원·광고관리자·정지 계정은
403으로 거절한다. 각 API에서도 별도로 역할을 검증한다.

| 역할 | 개요 | 회원·게시물·신고 | 감사 기록 | 통계 |
| --- | --- | --- | --- | --- |
| admin | 전체 | 조회·조치 | 전체 | 허용 |
| operator | 신고 | 조회·조치 | 본인 | 제한 |
| analyst | 집계 | 제한 | 제한 | 허용 |

운영 조치는 개인정보를 제외한 변경 전후 상태와 처리자, 사유, 요청 ID를 기록한다.
프로토타입의 로컬 테스트 계정과 데이터는 공유 환경에 배포하지 않는다.

## MariaDB
기존 로컬 DB는 002 이후에 `010_create_moderation.sql`을 한 번 적용한다. 새 볼륨에서는 자동 실행된다. 신고(reports)와 검토 사건(moderation_incidents)을 연결하며, 조치(moderation_actions)의 중복 방지 키는 유일하다. 감사 로그(admin_audit_logs)는 추가만 한다. 공유 DB에는 실행하지 않는다. 기존 DB에서는 먼저 백업하고 테이블이 이미 있거나 부분 적용됐다면 중지한다. 되돌릴 때에는 이전 앱으로 전환하고 신규 테이블은 보존한다.

## 로컬 시연 데이터

`infra/local`에서 `docker compose up -d` 후 `docker compose exec backend python -m scripts.seed_admin`을 실행한다. 비밀번호는 프롬프트로만 입력한다. 테스트 관리자는 `admin@demo.test`이다. 사용자 1,000명과 운영자 2명, 분석가 1명은 시연용 합성 계정으로 로그인할 수 있는 비밀번호를 제공하지 않는다. 게시글 5,000건, 신고 200건, 기각 100건을 함께 생성한다. 동일 관리자가 있으면 건너뛰고, 기존 회원과 충돌하면 중단한다. 공유 환경과 운영 환경에서는 실행하지 않는다.

## 접속

공용 `/#/login`에서 로그인을 처리한다. Vite 개발 서버에서만 아이디 `admin`이 `admin@demo.test`로 변환된다. 운영 계정으로 로그인 버튼으로 이메일 인증을 선택할 수 있다. 시연용 비밀번호는 로컬에서만 입력한다. 기존 `POST /api/auth/login`의 세션 쿠키를 사용하며 관리자·운영자·분석가는 `/admin`, 일반 회원은 기존 탭 미리보기를 그대로 사용한다. 세션 만료 시 로그인으로 돌아간다.

## 대시보드

`GET /api/admin/overview`는 한국 시각 오늘의 신규 가입과 작성 수(삭제 포함), 현재 미탈퇴 회원 수, 미처리 신고 건수와 최근 신고 5건을 역할에 맞게 반환한다. 신고자 정보와 원문은 포함하지 않는다.

## 일별 통계

`GET /api/admin/stats/{metric}?days=7`은 관리자와 분석가에게 가입(joins) 또는 작성(posts) 수를 반환한다. 한국 시각 오늘을 포함한 1~30일 동안의 값이며 빈 날짜는 0이다. 전체 명세 중 기간별 일 단위 집계만 우선 제공한다.

## 회원 조회

`GET /api/admin/users`는 q(핸들·닉네임), status, limit, cursor로 필터링한다. `GET /api/admin/users/{handle}`은 이메일과 비밀번호를 제외한 운영 정보만 반환한다. 운영자와 관리자에게만 허용한다.

## 운영 조치

`POST /api/admin/actions`는 운영자·관리자에게만 허용한다. UUID 형식의 `Idempotency-Key` 헤더와 target_type, target_id, action_type, reason을 보낸다. 일반 회원(user) 정지(suspend)는 시간대가 있는 미래 expires_at이 필요하고 기존 세션을 폐기한다. 해제는 unsuspend다. 상태 변경, 조치, 감사 이력과 Outbox 기록이 함께 커밋된다. 동일 키 재시도는 같은 201 응답을 돌려주고 다른 요청에 재사용하면 409를 반환한다.

## 게시글 조회

`GET /api/admin/posts`는 q(제목·작성자), status, limit, cursor를 지원한다. `GET /api/admin/posts/{id}`로 상세를 본다. 삭제된 글은 원문·제목을 제외하고 검색어로 찾을 수 없도록 처리한다.

### 게시글 숨김·복원

`POST /api/admin/actions`에서 `target_type=post`와 게시글 번호, 사유, `Idempotency-Key`를 사용한다. `hide`는 정상 글을 숨기고 `restore`는 숨김 글을 복원한다. 삭제 글이나 상태가 이미 바뀐 글은 409로 거절한다. 작성자는 숨김 상태의 글을 확인할 수 있다.

## 게시글 신고 검토

- `GET /api/admin/reports?status=received`에서 게시글 신고를 최신순으로 조회한다. status, limit, cursor를 지원한다. 신고자 계정은 반환하지 않는다.
- 기존 사건은 `PATCH /api/admin/incidents/{id}`에 `{"assignee":"me","status":"in_review"}`를 보낸다. 사건이 없는 사용자 신고는 `POST /api/admin/reports/{id}/review`로 사건을 생성하면서 맡는다.
- `GET /api/admin/incidents/{id}`는 관련 신고와 처리 이력을 제공한다. 원문은 `?reveal=true`로 명시적으로 요청하면 감사 로그를 남기고 보여준다. 삭제한 원문은 제공하지 않는다.
- 검토 담당자만 `POST /api/admin/actions`에 incident_id를 포함해 같은 글을 숨기거나(hide, post) 사건을 기각(dismiss, incident)한다. 연관 신고와 사건은 각각 actioned 또는 dismissed로 함께 종결된다.

## 운영 기록

`GET /api/admin/audit`에서 관리자는 전체, 운영자는 본인 기록만 최신순으로 조회한다. 분석가는 조회할 수 없다. actor(담당자 아이디 부분 일치), action, target_type, target_id, from(이상), to(미만), limit, cursor 필터를 지원한다. 시각에는 시간대를 포함한다. 화면은 담당자와 조치를 필터링하며 상세에서 사유, 전후 상태, 요청 ID를 보여 준다. 수정·삭제 API는 제공하지 않는다.

## 실행과 검증 순서

1. [로컬 실행 안내](../infra/local/README.md)에 따라 각자 `infra/local/.env`를 준비하고 같은 폴더에서 `docker compose up -d`를 실행한다. 신규 볼륨에서는 현재 마이그레이션이 순서대로 적용된다. 기존 볼륨은 백업 후 010, 015(이의제기), 016(진행 중 중복 신고 방지)을 포함해 누락된 파일만 순서대로 적용한다. 016 적용 전 파일 상단의 중복 조회를 먼저 실행한다.
2. `docker compose exec backend python -m scripts.seed_admin`을 한 번 실행하고 로컬 전용 비밀번호를 정한다. 이미 생성한 계정의 비밀번호는 바뀌지 않는다. 이 계정은 개발 DB에만 두고 공유 서버에 복사하지 않는다.
3. [공용 로그인](http://localhost:15173/#/login)에 아이디 `admin`과 입력했던 비밀번호로 로그인한다. 회원·게시글 검색, 상태 필터와 상세, 신고 검토, 서비스 통계, 운영 기록을 확인한다. 개요는 전체 신고를 집계하고 검토 화면은 게시글 신고만 처리한다.
4. 시연 데이터가 있는 Compose에서 `docker compose exec backend python -m tests.admin.test_integration`으로 FastAPI와 MariaDB를 함께 검증한다. 사건에 연결된 미처리 시연 신고가 필요하다. 로그인, 검토 배정, 원문 열람, 숨김과 동일 키 재시도, 감사 기록, 로그아웃을 확인하고 검증 트랜잭션은 롤백한다.
5. 저장소 루트에서 `python3 scripts/verify.py`로 로컬 검사를 실행한다. 실행 후 `infra/local`에서 `docker compose stop`으로 종료하면 로컬 DB 볼륨과 계정이 유지된다.
