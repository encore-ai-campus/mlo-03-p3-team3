# 요청서 5 회원 일별 배치

매일 한국 시간 06:14에 전날 사본을 만든다. 월요일에는 일요일 사본을 만든다. 팩트에는 `members_daily`의 활동일, `lake_daily`의 활동·반응·이용, `db_daily`(05:50)의 같은 날 `clean.posts` 완료 파티션도 필요하다. 사본은 팩트보다 먼저 완료되므로 팩트 입력이 늦어도 `feed_daily`(06:20)와 `creator_weekly`(06:30)가 회원 사본을 읽을 수 있다. 배치는 [`run_batch.sh`](run_batch.sh)의 잠금으로 한 번에 하나씩 돈다.

| 표 | 열 | 완료 조건 |
| --- | --- | --- |
| `raw.db_users` | `id BIGINT`, `role STRING`, `status STRING`, `created_at TIMESTAMP`, `suspended_until TIMESTAMP` | 그날 24:00 KST 전에 가입한 계정을 한 번 조회해 저장. 시각은 UTC |
| `clean.users` | `user_id BIGINT`, `status STRING`, `joined_date DATE`(KST), `is_virtual BOOLEAN`(NULL 허용), `suspended_until TIMESTAMP`(UTC, NULL 허용) | `role = 'member'`만 저장. 탈퇴 상태도 포함. `dt=일자/_SUCCESS`가 있는 파티션을 소비 |

회원 사본과 팩트는 회원 번호로 이어지는 가명정보(`pseudonymous`)다. 보존 기간은 브론즈 30일, 실버 180일, 골드 365일이다.

완료된 사본은 재실행해도 유지한다. 정지 회원의 `suspended_until`이 NULL이면 기간 제한이 없고, 일요일 마감 시각과 같거나 앞이면 정지가 만료된 것으로 본다. 아래 권한 전이나 옛 사본처럼 열 자체가 없으면 두 사본 모두 그 열 없이 저장하고, 정지 상태 회원의 `is_suspended`는 NULL(미확정)이다. 사본을 뜨는 시각과 자정 사이에 바뀐 상태는 구분할 수 없다.

가상 회원은 일반 회원으로 집계한다(소유자 결정). `is_virtual`은 참고 열이다. 시뮬레이션 담당자가 그날 명단을 `clean.virtual_members`(`hdfs:///clean/virtual_members/dt=일자/_SUCCESS`, `user_id BIGINT`)에 06:00 전까지 둔다. 06:14에 명단이 없거나 늦으면 그날 사본의 `is_virtual`을 NULL로 쓰고 작업은 계속한다. 나중에 명단이 와도 완료된 사본은 바꾸지 않는다. 이탈 학습은 `is_virtual = false`인 회원만 쓰므로 NULL인 날이 있는 회원은 학습에서 빠진다. 외부 Parquet 명단이 있으면 `VIRTUAL_MEMBERS_PATH`로 지정할 수 있고, 복구 대상 날짜의 상태와 일치하는지 확인한다.

`LAKE_DIR`, `MEMBER_DAYS_DIR`는 `run_batch.sh`가 정한다. `/etc/tmi-spark/spark.env`에는 `ANALYTICS_DATABASE_URL`과 팩트의 첫 관측일 `RETENTION_START`(YYYY-MM-DD)가 필요하다. `RETENTION_START`가 없으면 회원 사본만 만들고 실패로 끝낸다.

## 배포 단계

TMI DevOps가 배포 때 아래 순서로 진행한다. 타이머는 `install_spark.sh`가 다른 배치와 함께 넣고 켠다.

1. **옛 경로 확인(읽기 전용).** 운영에는 `member_retention` 타이머가 없었으므로(`members_daily` 04:30 등만 있음) `raw/members_db`, `clean/members_db`는 비어 있을 것으로 본다(소유자 판단). 배포 전에 HDFS를 읽기만 해서 확인한다.

   ```bash
   hdfs dfs -ls -R /raw/members_db /clean/members_db
   ```

   - **비어 있거나 경로가 없으면** 바로 새 이름으로 시작한다.
   - **날짜가 있으면** 날짜마다 한 번 `raw/db_users`, `clean/users`로 복사하고 행 수가 같은지 확인한다. 브론즈는 옛 `user_id`를 그대로 두어도 읽을 때 `id`와 같이 다룬다. 옛 파일에 없던 `suspended_until`은 NULL로 채우지 않는다. 같은 날짜에 새 사본이 이미 있으면 덮지 않고 소유자에게 알린다. `_SUCCESS`가 없는 날짜는 복사하지 않는다.
2. **첫 관측일.** `RETENTION_START`는 완전한 `clean.users` 일자 사본이 있는 첫 운영일, 곧 배포 후 첫 실행이 만드는 날(06:14 실행의 전날)이다. 과거의 회원 상태와 정지 시각은 현재 DB에서 되살릴 수 없으므로 그 전 날짜는 소급하지 않는다. 옮긴 옛 사본이 있어도 팩트의 시작은 소유자가 따로 정하지 않는 한 이 날이다.
3. **권한.** 소유자 승인 하에 TMI DevOps가 적용한다. 적용 전까지 사본은 이 열 없이 만들어지고 `is_suspended`는 NULL이다. 적용한 다음 날 사본부터 정지 만료를 판정한다.

   ```sql
   GRANT SELECT (suspended_until) ON tmi.users TO 'tmi_spark'@'192.168.0.234';
   ```

4. **확인.** 첫 실행 뒤 두 경로의 `_SUCCESS`, ID 중복, DB 계정 수와 실버 회원 수, 스키마를 대조한다. 필요하면 먼저 `run_batch.sh member_retention --snapshot-only`로 사본만 만들 수 있다. 다른 날짜는 `--date YYYY-MM-DD`와 저장된 사본으로 재계산한다.
5. **옛 표 정리.** 옛 두 표는 [표 목록](../../contracts/lake/tables.json)에 `retiring`으로 둔다. 새 경로로 1주 동안 `feed_daily`, `creator_weekly`, `member_retention`이 정상 실행되면 별도 PR에서 옛 등록을 제거한다. 1단계에서 날짜를 옮겼다면 옛 HDFS 폴더의 삭제는 그때 TMI DevOps가 소유자 승인 하에 한다.

옛 경로의 운영 적재 여부는 저장소 기록으로 확인하지 못했다. `origin/main`에는 #430 코드가 포함되지만 `install_spark.sh`에는 회원 팩트 배치가 없었다. [배포 PR #445](https://github.com/encore-ai-campus/mlo-03-p3-team3/pull/445)와 [v0.28.0 릴리스](https://github.com/encore-ai-campus/mlo-03-p3-team3/releases/tag/v0.28.0)는 Spark 별도 설치를 안내하며 회원 사본 실행 내역은 없다. [배포 PR #509](https://github.com/encore-ai-campus/mlo-03-p3-team3/pull/509)의 배치 기록은 검색 작업을 다룬다. Phase 2의 옛 경로 적재는 [로컬 시험](../../docs/design/creator-growth-phase2-record.md)이다. 수동 실행 여부는 1단계에서만 확인할 수 있다.

## 시뮬레이션 담당자에게 요청할 내용

- 운영 실행 전 시간, 대상 환경, 계정 수를 합의해 주세요. 비밀번호나 이메일 없이 가입이 끝난 가상 회원의 누적 user_id 명단과 갱신 시각을 전달해 주세요. 활동을 멈춘 계정도 유지해 주세요.
- 격리 환경에서 매일 활동, 21일간 매일 활동 후 7일간 이틀만 활동, 28일 무활동, 14일째 복귀 사례를 나눠 주세요. 글 작성자와 반응자를 분리해 좋아요 추가·취소, 댓글 생성, 팔로우를 확인해 주세요.
- 임의의 과거 시각으로 운영 이벤트를 보내지 마세요. 회원 팩트에는 가상 회원을 포함하고 이탈 학습에서는 제외합니다.

## 검증 및 제한

일자별 유효 회원 수, member_days와의 교집합, 가입일과 탈퇴 상태, 글 작성자를 찾지 못한 반응을 대조한다.
GRW-D2는 유효 회원이 받은 반응을 `mart.received()`와 같은 모집단으로 확인한다. 켠 좋아요·북마크는 `clean.posts`와 결합한 뒤 시험 회원과 자기 글에 한 행을 빼고 (반응한 회원, 글) 고유 쌍을 세어 팩트와 비교한다. 댓글과 팔로우도 자기 반응을 제외하되 생성 이벤트마다 센다.
신규 → 관측 부족 시 일반 → 휴면 → 감소 → 활동일 상위 10%(동률 포함) → 일반 순이다.
28일 전에는 분류가 잠정적이다. 42일째부터 하루 한 기준일을 저장하고 같은 버전을 덮어쓰지 않는다.
알림 열은 수집 전까지 NULL이다. 실험 집계는 공용 배정·노출 계약 확정 후 연동한다.
기존 버전의 탈퇴자 삭제, 지연 이벤트 재처리, 누적 가상 회원 명단의 완전성 검증은 운영 투입 전 해결해야 한다.
