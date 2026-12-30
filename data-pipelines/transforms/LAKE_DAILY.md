# 데이터 레이크와 분석 표 (Spark)

[lake_daily.py](lake_daily.py)는 하루에 한 번 도는 Spark 배치입니다. Kafka의 이벤트를 HDFS에 남기고, 정리와 검사를 거쳐 분석 표를 만듭니다. Kafka는 기록을 7일만 두므로 이 작업이 멈추면 그 뒤의 원본은 다시 구할 수 없습니다.

| 순서 | 저장하는 곳 | 내용 | 폴더 날짜 | 보존 |
| --- | --- | --- | --- | --- |
| 1 | `/raw/events` | 받은 메시지 그대로. 글과 댓글의 본문이 있어 작업 계정만 읽습니다 | Kafka가 받은 날 | 30일 |
| 2 | `/clean/*` | 형식을 맞추고 중복과 잘못된 기록을 뺀 공통 이벤트 표와 유형별 표. 본문은 글자 수만 남깁니다 | 일어난 날 | 180일 |
| 3 | `tmi_admin.dq_check_runs` | 품질 검사 결과 | | |
| 4 | `/mart/*` | 회원, 글, 이용 단위로 묶은 표 | 일어난 날 | 365일 |
| 5 | `tmi_admin.activity_hourly` | 가입 후 전환 단계 네 개 | | |

파일은 Parquet이고 하루가 폴더 하나(`dt=2026-12-27`)입니다. 날짜는 모두 한국 시간이고 시각 값은 UTC입니다. 표의 열은 [lake.py](lake.py)에 있습니다. 채팅은 저장하지 않습니다.

## 검색 결과와 클릭

검색 횟수는 `searches`의 `search.completed`로만 셉니다. `search_refinements`는 탭·정렬 변경을, `search_clicks`는 유형별 결과 클릭을 한 행씩 남깁니다. [`search.served`](../../contracts/events/examples/search.served.v1.json)는 서버가 반환한 한 쪽입니다. `clean.search_results`는 그중 일반 게시글 한 순위마다 한 행입니다. 화면에 실제로 보였는지는 `post.exposed`로 확인합니다.

- 첫 쪽, 탭 전환, 정렬 변경은 `first_position=1`입니다. 서명을 확인한 이어 받기는 앞서 반환한 개수 다음부터 셉니다. 순서가 있는 `post_ids`의 0부터 시작하는 첨자에 `first_position`을 더한 값이 `rank`입니다. 예를 들어 2개를 받고 다음 쪽에 [50605, 50602]가 오면 50605가 3위입니다. 글이 없는 응답은 `clean.events`에만 남고 결과 행을 만들지 않습니다.
- 서명 문맥이 없거나 만료되어 이전 검색과 연결할 수 없는 후속 응답은 별도 `search_id`와 `rank_basis=page`를 사용합니다. 이 순위는 해당 쪽 안에서만 유효합니다. 문맥 없이 시작한 첫 쪽은 새 검색입니다.
- 재전송은 `event_id`로 거릅니다. 같은 한국 날짜에 같은 `search_id, scope, sort, rank_basis, first_position, post_ids`를 재요청하면 `occurred_at, event_id` 순서의 첫 쪽만 펼칩니다. 순서나 내용이 바뀐 쪽은 유지합니다. 결과 표의 키는 `event_id, rank`입니다.
- 클릭을 연결할 때는 `rank_basis=search`인 글과 `object_type=post`인 클릭을 `search_id, search_scope, sort, post_id=object_id, rank`로 맞춥니다. 자정에 걸친 재요청이나 결과가 바뀐 쪽에서 같은 글이 같은 순위에 반복되면 이 조합을 한 번만 셉니다. 검색 Gold(#449)에는 각 표를 `search_id`별로 먼저 묶어 연결합니다. 페이지와 결과 행 수를 검색 수에 더하지 않습니다.

## 분석 표

| 표 | 한 행 | 담는 값 |
| --- | --- | --- |
| `user_daily` | 회원 한 명의 하루 | 활동별 횟수, 첫 활동과 마지막 활동 시각 |
| `post_daily` | 글 하나의 하루 | 노출, 열람, 동영상, 좋아요, 북마크, 댓글 수와 본 사람 수 |
| `session` | 이용 한 번 | 시작과 끝 시각, 활동 수 |

- 활동은 글 노출·열람, 동영상, 검색, 좋아요·북마크·팔로우, 글·댓글 작성입니다. 취소, 광고, 숨김, 처음 옮긴 글(`*.captured`)은 세지 않습니다. `members_daily`의 DAU는 광고와 취소도 활동으로 보므로 값이 조금 다릅니다.
- **30분 이상 끊기면 새 이용으로 셉니다.** 자정을 넘긴 이용은 시작한 날에 넣습니다. 비회원은 화면이 만든 `session_id`로 나눕니다.
- DB에 없는 회원의 시험 기록과 DB에 없는 글은 뺍니다.

전환 단계는 최근 30일에 가입한 회원 중 가입, 첫 열람(노출이나 상세), 첫 팔로우나 글, 첫 반응(좋아요, 북마크, 댓글)까지 간 사람 수입니다. **앞 단계를 모두 한 회원만 다음 단계에 셉니다.** `user_daily`가 30일치 쌓이기 전에는 잠정 값입니다.

## 다시 만드는 날

- 매일 어제 받은 기록을 저장하고, 어제와 그제를 다시 만듭니다. 발행기가 멈췄다가 늦게 보낸 기록이 있으면 그 기록이 일어난 날도 다시 만듭니다. 일주일 넘게 늦은 기록은 제외합니다.
- 최근 엿새 중 저장하지 못한 날이 있으면 함께 저장합니다. 작업이 며칠 멈췄어도 다시 켜면 채워집니다.
- 같은 날짜를 다시 돌려도 결과가 같습니다. 하루를 통째로 바꿉니다.
- 어제 받은 이벤트가 하나도 없으면 실패로 끝내고 저장된 것을 바꾸지 않습니다.

## 품질 검사

제외한 행은 지우지 않고 `/clean/excluded_rows`에 위치와 이유를 남깁니다. 내용은 `raw`에서 찾습니다.

| 번호 | 확인하는 것 | 기준 | 실패하면 |
| --- | --- | --- | --- |
| DQ-U01 | 두 번 온 이벤트의 비율 | 1% | 경고 |
| DQ-U02 | 번호는 같은데 내용이 다른 이벤트 | 0건 | 경고 |
| DQ-U03 | 정리한 표에서 겹친 번호 | 0건 | **분석 표를 바꾸지 않음** |
| DQ-U08, DQ-C08 | [검색 표](SEARCH_DAILY.md)의 중복 검색 번호 수와 실버의 유효 검색 수 대비 차이 | 0건 | 검색 표를 바꾸지 않음 |
| DQ-S13 | 같은 날 검색 표와 시간별 검색 수 합계의 차이 비율 | 1% | 경고 |
| DQ-C01 | 꼭 있어야 할 값이 빈 이벤트 | 0건 | 경고 |
| DQ-C02 | Kafka 위치가 건너뛴 수 | 0건 | 경고 |
| DQ-C03 | 그날 받은 이벤트 수 | 1건 이상 | **분석 표를 바꾸지 않음** |
| DQ-C04 | `raw`에는 있는데 정리도 제외도 되지 않은 행 | 0건 | **분석 표를 바꾸지 않음** |
| DQ-V01 | 읽을 수 없거나 형식이 다른 메시지의 비율 | 0.1% | 경고 |
| DQ-V02 | 처음 보는 이벤트나 버전 | 0건 | 경고 |
| DQ-V06 | DB에 없는 회원의 시험 기록 | 0건 | 경고 |
| DQ-R01 | DB에 없는 글을 가리키는 비율 | 1% | 경고 |
| DQ-S01, S02 | 글, 댓글이 DB와 어긋난 비율. 번호로 견줍니다 | 1% | 경고 |
| DQ-S03 | 가입이 DB와 어긋난 수 | 0건 | 경고 |
| DQ-T01 | 하루의 마지막 이벤트가 자정보다 앞선 시간 | 1시간 | 경고 |
| DQ-C05 | 토픽마다 받은 수가 최근 7일의 가운데 값과 몇 배 다른지. 늘어도 줄어도 잡습니다 | 3배 | 경고 |
| DQ-V03 | 정해지지 않은 코드 값(화면 이름, 상태, 신고 이유 등) | 0건 | 경고 |
| DQ-V04, V05 | 이어서 본 시간이 전체보다 긴 노출, 본 구간이 길이보다 긴 동영상 | 0건 | 경고 |
| DQ-R02 | DB에 없는 글이나 원댓글에 단 댓글 | 0개 | 경고 |
| DQ-R03, R04, R05 | DB에 없는 광고, 회원, 검색어 번호 | 0개 | 경고 |
| DQ-R07 | 품질 배치 입력 중 검색어 사전에 없는 키 수 | 0 | 검색 품질 게시 보류 |
| DQ-U09, DQ-C09 | 품질 입력의 중복 검색 번호와 Gold 실행 건수 대비 차이 | 0 | 검색 품질 게시 보류 |
| DQ-S14 | 입력 오류나 시간별 클릭·반응의 분자·분모 모순 | 0 | 검색 품질 게시 보류 |
| DQ-S04 | 마지막 이벤트와 DB의 상태가 다른 글 | 0개 | 경고 |
| DQ-S07 | 내보낸 기록이 없는 광고 노출과 클릭의 비율 | 1% | 경고 |
| DQ-S08 | 1분 집계와 다음 날 다시 센 값의 차이. [usage_daily](USAGE_HOURLY.md#다음-날-확정하기)가 잽니다 | 1% | 경고 |
| DQ-U05, S05, S06, S09 | 광고 표의 겹친 번호와 거래 기록의 금액. [ad_mart](../../docs/planning/data-requests/04-ad-performance.md#8-확인-방법과-정할-것)가 잽니다 | 0 | 광고 표만 바꾸지 않음. S06은 경고 |
| DQ-U06, U07, C06, S10 | 글 노출 표와 차원의 겹친 번호, 빠진 노출, 노출 두 개에 붙은 반응. [feed_daily](feed_daily.py)가 잽니다 | 0 | 노출 표와 차원을 바꾸지 않음 |
| DQ-C07, S12 | 글 사본에 없던 글의 노출, 추천된 이유가 없는 추천 노출의 비율. feed_daily가 잽니다 | 1% | 경고 |
| DQ-R06, S11 | 글 사본에 없던 글, 관심 표와 노출 표의 노출 수 차이. feed_daily가 잽니다 | 0 | 경고 |
| DQ-U10 | DB 사본 6개에서 겹치거나 빈 번호. [db_daily](db_daily.py)가 잽니다 | 0건 | 사본의 `clean` 표를 만들지 않음 |
| DQ-C10 | DB 사본의 `raw`와 `clean`의 행 수 차이. db_daily가 잽니다 | 0건 | 작업을 실패로 끝냄 |
| DQ-T06 | 글이 보인 뒤에 뜬 사본을 쓴 학습 자료. [feed_ranking](feed_ranking.py)이 잽니다 | 0 | 학습 자료를 만들지 않음 |
| DQ-CR01, DQ-CR02 | [작성자 주간 표](CREATOR_WEEKLY.md)의 키 중복과 제외하기 전 활동 건수 차이 | 0건 | 해당 주를 바꾸지 않음 |
| DQ-CR03 | 작성자를 붙이지 못한 글 활동의 비율 | 1% | 경고 |
| DQ-CR04 | 같은 일요일 팔로워 사본과 컷오프로 다시 셌을 때 수가 다른 작성자 수(최대 20명 대조) | 0명 | 경고 |
| DQ-T02, T03 | 받은 시각보다 늦거나 하루 넘게 앞선 이벤트 | 0건 | 경고 |
| DQ-T04 | 만들기 전에 지운 것으로 적힌 글과 댓글 | 0개 | 경고 |

- 기준은 실제 데이터로 재기 전의 값입니다. 운영에서 일주일쯤 본 뒤 고칩니다.
- 참조(`R`), `V03`~`V05`, `S04`, `S07`, `T02`, `T03`에 걸린 행은 빼거나 고치지 않고 `/clean/value_issues`에 표, 열, 값을 남깁니다.
- DQ-C05는 견줄 날이 3일보다 적거나 하루에 100건도 오지 않는 토픽은 보지 않습니다.
- DB 권한이 없어 재지 못한 검사는 `status`가 `error`이고, 분석 표는 그대로 만듭니다.
- DB에 직접 넣은 글은 이벤트가 없어 DQ-S01에 잡힙니다. 광고의 반응을 모으는 글(`status = 'ad'`)은 원래 이벤트가 없어 뺍니다.

```sql
SELECT partition_dt, check_id, observed, expected FROM tmi_admin.dq_check_runs WHERE status <> 'pass' ORDER BY partition_dt DESC;
```

## 켜기

준비와 설치는 [클러스터에서 돌리기](../../infra/spark/README.md#클러스터yarn에서-돌리기)를 따릅니다. 이 작업에는 아래가 더 필요합니다.

1. `gateway`에서 `prepare_vm.sh gateway`를 다시 실행합니다. HDFS에 `/raw` 폴더를 만듭니다.
2. 다른 Spark 작업과 같은 DB 계정에 권한을 더합니다.

   ```sql
   GRANT SELECT (id, status, created_at, updated_at, deleted_at) ON tmi.posts TO 'tmi_spark'@'<VM IP>';
   GRANT SELECT (id, created_at, deleted_at) ON tmi.comments TO 'tmi_spark'@'<VM IP>';
   GRANT SELECT (id, role, created_at) ON tmi.users TO 'tmi_spark'@'<VM IP>';
   GRANT SELECT (id) ON tmi.search_keywords TO 'tmi_spark'@'<VM IP>';
   GRANT SELECT (id) ON tmi_ads.ad_creatives TO 'tmi_spark'@'<VM IP>';
   GRANT SELECT (id) ON tmi_ads.ad_campaigns TO 'tmi_spark'@'<VM IP>';
   GRANT SELECT, INSERT, DELETE ON tmi_admin.dq_checks TO 'tmi_spark'@'<VM IP>';
   GRANT SELECT, INSERT, DELETE ON tmi_admin.dq_check_runs TO 'tmi_spark'@'<VM IP>';
   GRANT SELECT, INSERT, DELETE ON tmi_admin.activity_hourly TO 'tmi_spark'@'<VM IP>';
   GRANT SELECT, INSERT, UPDATE ON tmi_admin.pipeline_runs TO 'tmi_spark'@'<VM IP>';
   ```

값이 이상할 때 찾는 순서와 다시 계산하는 방법은 [재처리 안내](../workflows/README.md)에 있습니다.
