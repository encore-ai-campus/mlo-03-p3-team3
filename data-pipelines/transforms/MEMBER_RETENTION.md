# 요청서 5 회원 일별 배치

매일 한국 시간 06:10에 전날 사본을 만든다. 월요일에는 일요일 사본을 만든다. `clean.virtual_members`의 전날 명단을 먼저 준비한다. 팩트에는 `members_daily`의 활동일, `lake_daily`의 활동·반응·이용, `db_daily`의 같은 날 `clean.posts` 완료 파티션도 필요하다. 사본은 팩트보다 먼저 완료되므로 팩트 입력이 늦어도 `feed_daily`(06:20)와 `creator_weekly`(06:30)가 회원 사본을 읽을 수 있다.

| 표 | 열 | 완료 조건 |
| --- | --- | --- |
| `raw.db_users` | `id BIGINT`, `role STRING`, `status STRING`, `created_at TIMESTAMP`, `suspended_until TIMESTAMP` | 그날 24:00 KST 전에 가입한 계정을 한 번 조회해 저장. 시각은 UTC |
| `clean.users` | `user_id BIGINT`, `status STRING`, `joined_date DATE`(KST), `is_virtual BOOLEAN`, `suspended_until TIMESTAMP`(UTC, NULL 허용) | `role = 'member'`만 저장. 탈퇴 상태도 포함. `dt=일자/_SUCCESS`가 있는 파티션을 소비 |

회원 사본과 팩트는 회원 번호로 이어지는 가명정보(`pseudonymous`)다. 보존 기간은 브론즈 30일, 실버 180일, 골드 365일이다.

완료된 사본은 재실행해도 유지한다. 정지 회원의 `suspended_until`이 NULL이면 기간 제한이 없고, 일요일 마감 시각과 같거나 앞이면 정지가 만료된 것으로 본다. 옛 사본에 열 자체가 없으면 정지 상태 회원의 판정은 미확정이다. 사본을 뜨는 시각과 자정 사이에 바뀐 상태는 구분할 수 없다.

`LAKE_DIR`, `MEMBER_DAYS_DIR`, `ANALYTICS_DATABASE_URL`과 팩트의 첫 관측일 `RETENTION_START`(YYYY-MM-DD)를 준비한다. `VIRTUAL_MEMBERS_PATH`는 기본적으로 레이크의 `clean.virtual_members`를 쓰고, 기존 외부 Parquet 명단(`user_id BIGINT`)이 있으면 경로를 지정할 수 있다. 외부 명단은 복구 대상 날짜의 상태와 일치하는지 확인한다.

## 켜기 전에

1. 아래 [회원 사본 전환](#회원-사본-전환)과 가상 회원 명단의 갱신 완료를 확인한다. Spark 계정에는 기존 `tmi.users(id, role, status, created_at)`과 다음 권한이 필요하다. 글 작성자는 `clean.posts`에서 읽는다.

   ```sql
   GRANT SELECT (suspended_until) ON tmi.users TO 'tmi_spark'@'192.168.0.234';
   ```

2. 운영 담당자가 승인한 환경에서 `run_batch.sh member_retention --snapshot-only`로 전날 사본을 먼저 확인한다. 두 경로의 `_SUCCESS`, ID 중복, DB 계정 수 및 실버 회원 수와 스키마를 대조한다. 팩트 입력과 첫 관측일 준비를 마치면 `run_batch.sh member_retention`을 실행한다. 다른 날짜는 `--date YYYY-MM-DD`와 저장된 사본으로 재계산할 수 있다. 과거의 상태·정지 시각을 현재 DB에서 새로 가져오는 대신 저장 사본을 요구한다.
3. [06:10 타이머](../../infra/systemd/tmi-spark-batch@member_retention.timer)는 전환·권한·실행 결과를 확인한 뒤 운영 담당자가 별도로 등록하고 켠다. 자동 설치 대상에는 포함하지 않는다. 가상 회원 명단이 먼저 완료되도록 하고, 일요일 사본이 월요일의 작성자 집계 전에 준비되는지 확인한다.

## 회원 사본 전환

PR #430의 당시 논의에는 이전할 데이터가 없다는 예상이 있다. `origin/main`에는 #430 코드가 포함되지만 `install_spark.sh`에는 회원 팩트 배치가 등록되어 있지 않다. [배포 PR #445](https://github.com/encore-ai-campus/mlo-03-p3-team3/pull/445)와 [v0.28.0 릴리스](https://github.com/encore-ai-campus/mlo-03-p3-team3/releases/tag/v0.28.0)는 Spark 별도 설치를 안내하며 회원 사본 실행 내역은 없다. [배포 PR #509](https://github.com/encore-ai-campus/mlo-03-p3-team3/pull/509)의 배치 기록은 검색 작업을 다룬다. Phase 2의 옛 경로 적재는 [로컬 시험](../../docs/design/creator-growth-phase2-record.md)이다. 수동으로 만든 운영 사본의 존재 여부는 이 기록에서 확인할 수 없다.

1. 전환 전 운영 담당자가 실제 `LAKE_DIR`의 `/raw/members_db`, `/clean/members_db`를 재귀적으로 조사한다. 두 경로의 존재 여부, 날짜별 Parquet 파일과 `_SUCCESS`, 행 수, 키·스키마를 확인한다. 새 이름의 같은 날짜 파일, `member_retention` 수동 실행 이력, 구버전 생산자·소비자와 42일 학습 이력·일요일 사본의 필요 범위도 기록한다.
2. 옛 경로에 유효한 사본이 없으면 새 이름부터 시작한다. 발견되면 구버전 쓰기를 멈춘 상태에서 보존 및 재처리에 필요한 날짜를 새 이름의 임시 경로로 복사한다. 브론즈는 옛 `user_id`를 `id`로 맞춘다. 실버는 옛 파일의 `joined_date` 및 `is_virtual`을 보존한다. 두 경로 모두 옛 파일에 없던 `suspended_until`을 NULL로 채우지 않는다. 실버 없이 브론즈만 있는 날은 그날의 가상 회원 명단이 있을 때 복원할 수 있다.
3. 날짜별 행 수, 중복 없는 키, 열 타입과 값을 대조하고 성공 표지를 확인한 뒤 새 경로를 공개한다. 같은 날짜에 완료된 새 사본과 충돌하면 담당자가 기준 사본을 결정한다. 불완전 파티션은 완료된 것으로 공개하지 않는다. `feed_daily`, `creator_weekly`, `member_retention`의 기록 조회 및 재처리를 새 경로로 검증한다. 구버전으로 되돌릴 때는 옛 사본이 여전히 있는지와 새 쓰기에서 생긴 날짜 차이를 확인한다.
4. 옛 경로는 `retiring`으로 등록해 둔다. 운영 사본 검사, 필요한 이력 이전, 모든 사용처 전환과 롤백 기간 확인이 끝나면 별도 PR에서 옛 등록을 제거한다. 물리 저장소 삭제는 별도 승인 사항이다.

## 시뮬레이션 담당자에게 요청할 내용

- 운영 실행 전 시간, 대상 환경, 계정 수를 합의해 주세요. 비밀번호나 이메일 없이 가입이 끝난 가상 회원의 누적 user_id 명단과 갱신 시각을 전달해 주세요. 활동을 멈춘 계정도 유지해 주세요.
- 격리 환경에서 매일 활동, 21일간 매일 활동 후 7일간 이틀만 활동, 28일 무활동, 14일째 복귀 사례를 나눠 주세요. 글 작성자와 반응자를 분리해 좋아요 추가·취소, 댓글 생성, 팔로우를 확인해 주세요.
- 임의의 과거 시각으로 운영 이벤트를 보내지 마세요. 가상 회원은 집계 검증에만 쓰고 학습에서는 제외합니다.

## 검증 및 제한

일자별 유효 회원 수, member_days와의 교집합, 가입일과 탈퇴 상태, 글 작성자를 찾지 못한 반응을 대조한다.
GRW-D2는 유효 회원이 받은 반응을 `mart.received()`와 같은 모집단으로 확인한다. 켠 좋아요·북마크는 `clean.posts`와 결합한 뒤 시험 회원과 자기 글에 한 행을 빼고 (반응한 회원, 글) 고유 쌍을 세어 팩트와 비교한다. 댓글과 팔로우도 자기 반응을 제외하되 생성 이벤트마다 센다.
신규 → 관측 부족 시 일반 → 휴면 → 감소 → 활동일 상위 10%(동률 포함) → 일반 순이다.
28일 전에는 분류가 잠정적이다. 42일째부터 하루 한 기준일을 저장하고 같은 버전을 덮어쓰지 않는다.
알림 열은 수집 전까지 NULL이다. 실험 집계는 공용 배정·노출 계약 확정 후 연동한다.
기존 버전의 탈퇴자 삭제, 지연 이벤트 재처리, 누적 가상 회원 명단의 완전성 검증은 운영 투입 전 해결해야 한다.
