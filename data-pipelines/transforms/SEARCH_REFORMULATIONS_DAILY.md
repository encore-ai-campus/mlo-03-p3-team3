# 무결과 검색의 재검색어 제안

[검색어 쌍 집계](search_reformulations_daily.py)는 [SRC-D4](../../docs/planning/data-requests/02-search-content-gap.md)의 기준을 적용합니다. 검색이 시작된 한국 시간 날짜별로, 같은 방향으로 검색어를 바꾼 고유 회원이 5명 이상인 쌍만 저장합니다.

- [검색별 Gold](SEARCH_DAILY.md)의 `search_id`와 `requery_keyword_id`를 사용합니다. 같은 회원이 검색 직후부터 5분이 되기 전에 처음으로 바꿔 찾은 검색어입니다. 299초는 포함하고 300초와 동시 검색은 제외합니다. 자정 뒤에 다른 말로 검색해도 첫 검색일에 셉니다.
- 번호가 없는 검색, 비회원, 시험 번호, 같은 단어, 연결되지 않은 검색은 제외합니다. 한 검색 번호에 서로 다른 기록이 있으면 제외하고 완전한 재전송은 한 건으로 봅니다. 같은 회원이 다른 검색 번호로 반복해도 방향별로 한 명입니다. 반대 방향은 별도로 셉니다.
- 두 검색어가 모두 `tmi.search_keywords`에서 승인되어야 합니다. 연락처·주소 의심 표현과 해시태그를 제외합니다. [SNS 조회](../../docs/design/api-spec-user.md#get-apisearchreformulations)에서도 이 기준을 다시 확인합니다.
- `tmi_admin.search_reformulations_daily`는 한국 날짜, 원래 검색어 번호, 바꾼 검색어 번호를 복합 기본 키로 사용합니다. 나머지 두 열은 고유 인원과 UTC 계산 시각입니다. 원문·회원 번호·검색 번호·개인 이력은 저장하지 않습니다.

## 실행과 복구

1. [설치 SQL](../../database/schema/install.sql) 또는 [기존 DB용 변경 SQL](../../database/migrations/030_add_search_reformulations_daily.sql)의 적용 여부를 확인합니다. SNS DB 계정에 새 집계 표의 **SELECT만** 허용합니다. Spark 계정에는 집계 표의 SELECT·DELETE·INSERT, `tmi.search_keywords`의 SELECT, `tmi_admin.pipeline_runs`의 SELECT·INSERT·UPDATE가 필요합니다.
2. [정식 예약](README.md#검색-배치-예약)은 매일 한국 시간 07:45에 [`search_daily`](search_daily.py)가 성공한 어제 자료를 처리합니다. 이전에 성공한 날짜 중 검색별 Gold가 바뀐 날은 [예약 범위](README.md#자정을-넘긴-행동과-지연-입력) 안에서 다시 계산합니다. 수동 재처리는 `run_batch.sh search_reformulations_daily --date YYYY-MM-DD`를 사용합니다. 수동 실행에서 날짜를 생략하면 어제와 최근 7일 및 자정 직전 하루 중 Gold가 바뀌거나 집계가 빠진 날을 처리합니다. 작업마다 `pipeline_runs`에 저장한 쌍의 수를 기록합니다.
3. 같은 날짜의 최신 `search_daily` 성공 기록과 `_SUCCESS`, 검색 수가 맞아야 합니다. 해당 날짜 삭제와 재삽입을 한 트랜잭션으로 묶습니다. MariaDB에서는 읽어 온 Gold 실행 행만 기본 키로 잠급니다. 커밋 전 같은 날짜의 최신 실행 번호·상태·건수를 다시 확인합니다. 새 실행 또는 쓰기 오류가 확인되면 기존 값을 유지합니다. 같은 날의 재집계에서 자격을 잃은 쌍은 제거합니다.
4. HDFS 교체와 DB 커밋은 별개이므로 기존 `run_batch.sh`의 동시 실행 잠금을 사용합니다. 새 Gold가 나온 뒤에는 같은 날짜의 재검색어 집계를 다시 실행합니다. SNS는 한국 시간 어제 자료만 사용합니다. 집계 누락·조회 권한 오류 시에는 지난 날짜로 대체하지 않고 제안을 숨깁니다.
