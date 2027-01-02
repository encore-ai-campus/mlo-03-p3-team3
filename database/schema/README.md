# TMI 운영 DB 신규 설치

[확정 ERD v0.2](../../docs/design/erd.md)와 [설치 SQL](install.sql)에 포함된 033번까지의 변경을 반영해 MariaDB 10.11.14에 SNS·공용 DB `tmi`, 광고 DB `tmi_ads`, 관제·집계 DB `tmi_admin`을 생성합니다. **이 세 DB나 이전 분석 DB `tmi_analytics` 중 하나라도 이미 있으면 설치가 중단됩니다.**

**기존 DB**는 적용 이력을 확인한 뒤 [마이그레이션](../migrations/)에서 누락된 SQL만 번호순으로 적용하세요. [027~033 변경 이력](#027033-변경-이력)과 아래 기능별 적용 순서를 참고하세요. 이전 SQL 11개는 Git 이력(`c58645a`)에 보존했습니다. 이후 변경은 새 번호로 추가하고 설치본과 동기화합니다.

## 1. 설치

저장소 루트에서 `DB_HOST`에 대상 서버 주소를, `DB_USER`에 설치 계정명을 설정하세요. 다음 명령을 실행하고 프롬프트에 비밀번호를 입력하세요.

```bash
mariadb -h "${DB_HOST:?}" -u "${DB_USER:?}" -p < database/schema/install.sql
```

- [로컬 Compose](../../infra/local/README.md)는 새 볼륨에서 이 파일을 한 번 실행합니다. 운영용 Jenkins에는 자동 실행을 연결하지 않았습니다. 신규 설치 후에는 이미 반영한 번호별 SQL을 다시 실행하지 마세요.
- DDL은 자동 커밋되므로 실패하면 일부 객체가 남을 수 있습니다. 오류가 나면 실행을 멈추고 생성된 객체와 원인을 확인하세요. `--force`로 계속 진행하지 마세요.

## 2. 설치 결과 검증

설치가 성공하면 읽기 전용 [검증 SQL](verify.sql)을 실행하세요. 아래 수치는 033번까지 반영한 신규 설치의 기대값입니다.

```bash
mariadb -h "${DB_HOST:?}" -u "${DB_USER:?}" -p < database/schema/verify.sql
```

| DB | 테이블 | 컬럼 | PK가 있는 테이블 | 외래 키 |
| --- | ---: | ---: | ---: | ---: |
| `tmi` | 25 | 173 | 25 | 40 |
| `tmi_ads` | 14 | 111 | 14 | 29 |
| `tmi_admin` | 36 | 309 | 36 | 12 |
| 합계 | 75 | 593 | 75 | 81 |

검증 결과를 출력 순서대로 확인하세요. 기대값과 다르면 앱을 연결하기 전에 원인을 확인하세요.

1. `matches_production`이 1이면 **서버 버전**이 기준과 일치합니다. 세 스키마만 표시되고 문자 집합과 정렬 규칙은 모두 `utf8mb4` / `utf8mb4_unicode_ci`여야 합니다.
2. 스키마별 테이블·컬럼·PK·외래 키 수를 위 표와 대조하세요.
3. 자산 누락·엔진·정렬 규칙 오류, 작성자 없는 게시글, 감사 로그의 잘못된 JSON을 찾는 세 조회는 각각 **0행**이어야 합니다.
4. `creator_metric_definitions`와 `creator_quality_checks`는 각각 **4**입니다. 마지막 조회에서 주별 게시 행 수가 일치하지 않는 주는 **0행**이어야 합니다.

설치 직후 `tmi_admin.data_assets`에는 세 DB의 테이블마다 한 건씩 **75건**이 있어야 합니다. 검증 SQL은 누락을 검사합니다. 전체 건수는 별도로 확인하세요.

```sql
SELECT COUNT(*) AS assets_total FROM tmi_admin.data_assets;
```

## 3. 운영 앱 연결 전 확인

- 관리자 감사 로그의 상태 값은 유효한 JSON으로 저장하고 읽어야 합니다. ORM은 문자열 값을 JSON으로 직렬화하고 요청 ID를 36자 이내로 제한합니다. 구버전 앱과 기존 DB를 그대로 혼용하지 마세요.
- 게시글을 작성하는 모든 경로에서 유효한 작성자 ID를 전달하세요.
- 앱 연결 시간대는 UTC로 설정하세요. 설치 계정, 앱 계정, 분석 계정을 분리하세요. 앱이 접근하는 세 스키마의 권한을 확인하고, `tmi_admin.admin_audit_logs`와 `tmi_ads.ad_transactions`는 앱에 SELECT·INSERT만 허용하세요. 계정 생성과 권한 부여는 별도로 진행하세요.

## ERD 해석과 검증 기록

- 최초 설치본은 ERD v0.2의 개별 표에 명시한 410개 컬럼을 기준으로 삼았습니다. 일괄 시각 컬럼을 추가하지 않았습니다. 미지정 소수는 DECIMAL(24,10)으로 정했고 길이, 기본값, NULL 여부는 설치 SQL에 명시했습니다. 기존 신고 사건의 탐지 근거 등 알 수 없는 값은 NULL을 허용합니다.
- 분석 테이블은 논리적으로만 참조합니다. 실험 지표는 지표 코드만 참조하므로 특정 지표 버전으로 고정되지 않습니다. MariaDB 10.11.14에서 JSON 타입에 자동 생성되는 JSON_VALID 제약을 사용합니다.
- 설치 시 `tmi_admin.data_assets`에 테이블별 자산을 등록하고 `tmi_ads.ad_policies`에 기본 광고 정책 1건을 넣습니다. 자산의 개인정보 등급은 기존 설치본과 021번의 분류를 따릅니다. 담당자가 소유 서비스와 개인정보 등급, 보존 기간, 접근 역할을 검토한 뒤 분석 반출을 활성화하세요.
- 격리된 MariaDB 10.11.14에서 신규 설치, PK와 컬럼 대조, 중복 설치 차단, 외래 키·중복 신고·JSON 검증과 작성자별 게시글 조회 인덱스를 확인했습니다. 실제 운영 환경은 검증하지 않았습니다.
- 022번 반영 설치본은 격리된 MariaDB 10.11.14에서 이전 설치 SQL에 021·022를 순서대로 적용한 결과와 스키마·시드를 대조했습니다. 기존 데이터가 있는 업그레이드와 로컬 신규 초기화에서 앱 계정 권한 및 SNS·광고·관제 조회를 확인했습니다.

## 기존 DB에 채팅 공감 추가

[012_chat_message_reactions.sql](../migrations/012_chat_message_reactions.sql)을 새 백엔드 배포 전에 적용하세요. 기존 메시지와 회원은 수정하지 않으며 구버전 앱도 같은 DB를 사용할 수 있습니다. 운영 실행 전 스키마와 자산 목록을 백업하세요. DDL 중에는 참조 테이블의 메타데이터 잠금을 기다릴 수 있으므로 장기 트랜잭션에 막히거나 테이블·자산 정의가 예상과 다르면 배포를 멈추세요. 앱을 이전 버전으로 돌릴 때는 공감 데이터를 보존하고 새 테이블을 유지하세요. Jenkins는 이 SQL을 실행하지 않습니다.

## 기존 DB에 글 배경색 추가

[013_post_background_color.sql](../migrations/013_post_background_color.sql)을 **새 백엔드 배포 전에** 적용하세요. 새 백엔드는 글을 읽을 때마다 이 컬럼을 조회하므로, 적용하지 않고 배포하면 피드·검색·상세가 모두 실패합니다. 기존 글은 NULL(기본색)로 남고, 구버전 앱도 같은 DB를 계속 사용할 수 있습니다. CHECK 제약을 추가하는 동안 `posts` 쓰기가 잠시 기다립니다. 운영 실행 전 스키마를 백업하고, 오래 걸리는 트랜잭션이 없는 시간에 실행합니다. 앱을 이전 버전으로 돌릴 때는 컬럼을 그대로 두세요. Jenkins는 이 SQL을 실행하지 않습니다.

## 기존 DB에 댓글 답글 추가

[014_comment_replies.sql](../migrations/014_comment_replies.sql)을 **새 백엔드 배포 전에** 적용하세요. 새 백엔드는 댓글을 읽을 때마다 `parent_id`를 조회하므로, 적용하지 않고 배포하면 댓글 조회와 작성이 실패합니다. 기존 댓글은 NULL(원댓글)로 남고, 구버전 앱도 같은 DB를 계속 사용할 수 있습니다. 다만 구버전 앱은 답글을 일반 댓글처럼 보여 줍니다. 운영 실행 전 스키마를 백업하세요. 앱을 이전 버전으로 돌릴 때는 컬럼과 답글을 그대로 두세요. Jenkins는 이 SQL을 실행하지 않습니다.

## 기존 DB에 광고용 계정 추가

[015_business_profiles.sql](../migrations/015_business_profiles.sql)을 **새 백엔드 배포 전에** 적용하세요. 새 백엔드는 로그인과 내 정보, 프로필을 읽을 때마다 `business_profiles`를 조회하므로, 적용하지 않고 배포하면 이 화면들이 모두 실패합니다. 기존 회원은 행이 없는 상태로 남아 개인 계정으로 보이고, 구버전 앱도 같은 DB를 계속 사용할 수 있습니다. 앱 계정에 새 테이블의 SELECT·INSERT·UPDATE 권한이 있는지 확인하세요. 앱을 이전 버전으로 돌릴 때는 테이블과 데이터를 그대로 두세요. Jenkins는 이 SQL을 실행하지 않습니다.

## 기존 DB에 채팅 답장과 화남 공감 추가

[016_chat_reply_and_angry.sql](../migrations/016_chat_reply_and_angry.sql)을 **새 백엔드 배포 전에** 적용하세요. 새 백엔드는 메시지를 읽을 때마다 `reply_to_id`를 조회하므로, 적용하지 않고 배포하면 대화 조회와 전송이 실패합니다. 기존 메시지는 NULL(답장 아님)로 남고, 구버전 앱도 같은 DB를 계속 사용할 수 있습니다.

구버전 앱은 화남(`angry`)을 몰라, 화남 공감이 하나라도 저장된 대화를 읽으면 오류가 납니다. **두 백엔드가 모두 새 버전이 된 뒤에** 화남 버튼이 있는 화면을 배포하세요. 화남이 저장된 뒤에 앱을 이전 버전으로 돌려야 하면, 먼저 화남 공감을 어떻게 처리할지 정하세요. 답장 컬럼과 데이터는 그대로 두세요. Jenkins는 이 SQL을 실행하지 않습니다.

## 기존 DB에 게시물 체류 시간 집계 추가

[017_post_dwell_daily.sql](../migrations/017_post_dwell_daily.sql)은 분석 DB에 새 표만 추가합니다. [집계 배치](../../data-pipelines/transforms/post_dwell.py)를 처음 실행하기 전, 그리고 관리자 관심도 조회(`GET /api/admin/content/interest`)를 배포하기 전에 적용하세요. 적용하지 않고 배포하면 이 API만 503이고 다른 기능은 그대로입니다. 앱 계정에는 이 표의 SELECT가, 배치 계정에는 `tmi.posts` SELECT와 `tmi_analytics.post_dwell_daily`·`pipeline_runs`의 SELECT·INSERT·UPDATE·DELETE가 필요합니다. Jenkins는 이 SQL을 실행하지 않습니다.

## 기존 DB에 관심 급증 게시물 추가

[020_post_surge_5m.sql](../migrations/020_post_surge_5m.sql)은 분석 DB에 새 표만 추가합니다. [Spark 작업](../../data-pipelines/transforms/POST_SURGE.md)을 켜기 전, 그리고 관리자 급증 목록 조회(`GET /api/admin/content/surge`)를 배포하기 전에 적용하세요. 적용하지 않고 배포하면 이 API만 503이고 다른 기능은 그대로입니다. 앱 계정에는 이 표의 SELECT가, Spark 계정에는 이 표의 SELECT·INSERT·DELETE만 필요합니다. Jenkins는 이 SQL을 실행하지 않습니다.

## 기존 DB에 광고 성과 리포트 추가

[018_ad_performance.sql](../migrations/018_ad_performance.sql)은 분석 DB에 새 표 두 개만 추가합니다. 리포트 API(`GET /api/admin/ads/reports`)를 쓰기 전에 적용하세요. 적용하지 않고 배포하면 이 API만 503이고 다른 기능은 그대로입니다. 앱 계정에는 `tmi_analytics`의 새 표와 `ad_hourly`·`pipeline_runs` SELECT가, [집계 배치](../../data-pipelines/transforms/ad_performance.py) 계정에는 `tmi.ad_campaigns`·`ad_groups`·`ad_creatives` SELECT와 이 표들의 SELECT·INSERT·UPDATE·DELETE가 필요합니다. Jenkins는 이 SQL을 실행하지 않습니다.

## 기존 DB에 광고 클릭 기록 추가

[019_ad_clicks.sql](../migrations/019_ad_clicks.sql)은 새 표만 추가합니다. **광고를 켜기 전에** 적용하세요. 앱은 CPC 광고를 눌렀을 때만 이 표를 쓰므로, 적용하지 않고 배포해도 광고가 꺼져 있으면 영향이 없습니다. 광고를 켠 채 적용하지 않으면 클릭 비용이 예산에서 빠지지 않아 CPC 광고가 멈추지 않습니다. 앱 계정에 SELECT·INSERT·UPDATE가 필요합니다. Jenkins는 이 SQL을 실행하지 않습니다.

## 기존 DB에 광고 P0와 스키마 분리 적용

기존 DB를 백업하고 적용 이력을 확인한 뒤 [021_ad_p0.sql](../migrations/021_ad_p0.sql), [022_split_databases.sql](../migrations/022_split_databases.sql) 순서로 누락된 SQL을 적용하세요. 021은 광고 심사 컬럼과 정책·과금 테이블 등을 추가하고 기존 캠페인의 심사 상태와 광고주 잔액을 채웁니다. 022를 실행하기 전에 옮길 테이블을 참조하는 서비스와 Spark 작업을 중지하세요. 새 위치에 앱과 집계 계정의 권한을 부여하고 새 코드로 전환한 뒤 서비스를 다시 여세요. 신규 설치에서는 두 SQL이 이미 반영되어 있으므로 설치 SQL 한 번으로 적용됩니다.

## 채팅 물음표 공감 적용 순서

1. 기존 설치에서는 `tmi.chat_message_reactions`를 백업하고 행 수와 공감별 건수를 기록하세요. 긴 트랜잭션이 없는 시점에 [025번 SQL](../migrations/025_chat_question_reaction.sql)을 적용하세요. 제약 교체는 자동 커밋되며 검사 중 메타데이터 잠금이 발생할 수 있습니다. 잠금 대기나 오류가 발생하면 배포를 중단하세요.
2. `SHOW CREATE TABLE tmi.chat_message_reactions`로 기존 6종과 `question`을 확인하고 행 수와 공감별 건수를 비교하세요. 같은 SQL을 다시 실행해도 허용 목록은 같습니다. 데이터가 다르면 쓰기를 중단하고 백업과 대조하세요.
3. 구버전은 새 값을 받으면 메시지 조회 또는 표시가 실패할 수 있습니다. 두 백엔드 슬롯의 읽기 호환성을 확보하고 기존 브라우저 세션을 새 화면으로 갱신한 뒤 물음표 사용을 시작하세요. 전환 중에는 구버전으로 새 공감이 전달되지 않도록 채팅 이용을 일시 중지하세요.
4. 장애 시 새 공감 쓰기를 중단하세요. 새 값이 없을 때만 016번의 기존 6종 CHECK 정의로 복구하세요. 이미 저장됐다면 확장된 제약과 호환 백엔드를 유지하고 데이터를 삭제하지 마세요.

## 027~033 변경 이력

기존 DB의 적용 범위를 확인할 때 사용하세요. 각 검색 테이블을 추가하면 자산도 한 건 늘어납니다. 검색 집계의 적용 순서와 롤백 조건은 [DB 검토 기록](../../docs/design/search-storage-review.md)을 참고하세요.

| 번호 | 변경 | `tmi_admin` 테이블 / 컬럼 / PK가 있는 테이블 / 외래 키 | 세 DB의 테이블 수와 자산 수 |
| --- | --- | --- | --- |
| [027](../migrations/027_add_search_quality_hourly.sql) | `search_quality_hourly`까지 반영 | 29 / 241 / 29 / 11 | 각 68 |
| [028](../migrations/028_add_search_rank_hourly.sql) | `search_rank_hourly` 추가 (6열) | 30 / 247 / 30 / 11 | 각 69 |
| [029](../migrations/029_add_content_tag_hourly.sql) | `content_tag_hourly` 추가 (6열) | 31 / 253 / 31 / 11 | 각 70 |
| [030](../migrations/030_add_search_reformulations_daily.sql) | `search_reformulations_daily` 추가 (5열) | 32 / 258 / 32 / 11 | 각 71 |
| [031](../migrations/031_create_creator_admin_tables.sql) | 계정 성장 분석·게시·심사 테이블 3개 추가 | 35 / 302 / 35 / 12 | 각 74 |
| [032](../migrations/032_add_ad_frequency_last_counted.sql) | `tmi_ads.ad_user_frequency.last_counted_at` 추가. `tmi_ads` 컬럼 110개 → 111개 | 35 / 302 / 35 / 12 | 각 74 |
| [033](../migrations/033_add_user_interest_scores.sql) | 회원의 지금 관심도 `user_interest_scores` 추가 (7열) | 36 / 309 / 36 / 12 | 각 75 |

028~030은 각각 테이블과 PK가 있는 테이블이 한 개씩 늘고 외래 키는 그대로입니다. 032 적용 전후 모두 `tmi_ads`에는 테이블 14개, PK가 있는 테이블 14개, 외래 키 29개가 있습니다.

## 검색 품질 집계 적용 순서 (#450)

1. 팀에서 다음 번호와 적용 이력을 확인하세요. 신규 설치는 설치 SQL에 포함되어 있습니다. 기존 DB는 백업 후 `tmi_admin.search_hourly`의 날짜별 행 수를 기록하고 [027번 SQL](../migrations/027_add_search_quality_hourly.sql)을 한 번 적용하세요. Jenkins는 이 SQL을 실행하지 않습니다.
2. 새 표와 자산 등록만 추가합니다. DDL은 자동 커밋되며 메타데이터 잠금 대기나 오류가 발생하면 중단하세요. 기존 동명 표가 있으면 자동으로 수정하지 않으므로 `SHOW CREATE TABLE tmi_admin.search_quality_hourly`를 설치본과 대조하세요. 자산 등록과 기존 검색량이 유지되는지도 확인하세요.
3. 집계 계정에는 새 표의 SELECT·INSERT·DELETE, 관리자 앱에는 SELECT만 부여하세요. [검색 품질 집계](../../data-pipelines/transforms/SEARCH_QUALITY_HOURLY.md)를 검색 Gold 성공 후 날짜별로 실행해 자료를 채우고 관리자 화면의 수치를 대조하세요. 기존 시간별 집계의 0을 클릭 수로 복사하지 마세요.
4. 호환성에 문제가 있으면 새 집계 실행을 중지하고 기존 조회 코드로 복귀하세요. 이전 앱과 두 이용 집계는 계속 기존 표만 사용합니다. 검색 품질의 새 표와 저장된 행은 보존하세요. 계정 변경과 운영 환경 적용은 별도 작업입니다.

## 계정 성장 분석 제공 및 보상 후보 심사 (#515)

1. 기존 DB는 030까지 적용했는지 확인하고 스키마, 자산·지표·품질 정의를 백업한 뒤 [031번 SQL](../migrations/031_create_creator_admin_tables.sql)을 한 번 적용하세요. 세 표를 추가한 뒤 메타데이터를 등록합니다. DDL은 암시적으로 커밋합니다. 잠금 대기나 오류가 발생하면 중단하고 `SHOW CREATE TABLE`과 메타데이터를 대조하세요.
2. [격리 로컬 앱 권한](../../infra/local/grants.sql)은 새 표를 조회하고 심사와 감사에 INSERT할 수 있습니다. [별도 로컬 게시 계정](../../infra/local/creator-weekly-grants.sql)의 기본 DB는 `tmi_admin`입니다. 운영 권한은 별도로 승인받으세요.
3. [Gold 게시 검증](../../docs/design/creator-growth-admin-serving.md#3-게시-재처리와-심사-연결) 후 `CREATOR_GROWTH_ENABLED=1`인 관리자 API 슬롯과 화면을 차례로 여세요. 문제가 생기면 메뉴와 심사 쓰기를 설정으로 닫고 게시 작업을 중지하세요. 추가한 표와 심사·감사 기록을 보존하세요.
4. 주 지표와 게시 상태는 주 종료 365일 후 주 단위로 삭제합니다. 730일이 지난 심사 및 해당 감사는 승인된 작업에서 함께 정리하세요. 앱과 게시 계정에 심사·감사 수정 또는 삭제 권한을 주지 마세요.

## 광고 하루 횟수 재노출 기준 (#224)

1. 기존 DB는 031까지 적용했는지 확인하고 `tmi_ads.ad_user_frequency`의 스키마와 행 수를 기록한 뒤 [032번 SQL](../migrations/032_add_ad_frequency_last_counted.sql)을 **새 SNS 백엔드 배포 전에** 한 번 적용하세요. NULL 허용 열 하나만 더하고 기존 행은 바꾸지 않습니다. DDL은 자동 커밋되며 잠금 대기나 오류가 발생하면 중단하세요. Jenkins는 이 SQL을 실행하지 않습니다.
2. `SHOW CREATE TABLE tmi_ads.ad_user_frequency`로 `last_counted_at DATETIME(3) NULL`을 확인하세요. 이전 백엔드는 이 열을 쓰지 않아 두 슬롯이 함께 돌아도 됩니다.
3. 적용하지 않고 새 백엔드를 배포하면 피드 광고만 나오지 않고(오류 기록 후 빈 목록) 피드는 그대로입니다. 되돌릴 때는 백엔드만 이전 버전으로 돌리고 열은 그대로 두세요.
