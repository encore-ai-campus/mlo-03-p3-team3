# 집계와 탐지 작업

결과는 분석 DB(`tmi_admin`)에 넣고, 데이터 레이크만 HDFS에도 저장합니다. 체류 시간과 광고의 계산 기준은 [행동 이벤트 명세 9장](../../docs/design/behavior-events.md#9-모은-데이터로-계산할-지표)에 있습니다.

**가입해서 쓰는 가상 회원도 실제 회원처럼 셉니다.** 빼는 것은 [시험 도구](../../simulation/events/README.md)가 지어낸, DB에 없는 회원(90억번대)의 기록뿐입니다. 광고 성과만 가상 회원의 화면 기록을 모두 뺍니다.

| 작업 | 결과 | 실행 |
| --- | --- | --- |
| [시간별 이용 집계](USAGE_HOURLY.md) | 활동 회원, 방문, 피드 조회, DAU, 검색 수 | Spark, 항상 |
| [관심 급증 글](POST_SURGE.md) | 최근 5분에 관심이 몰린 글 | Spark, 항상 |
| [도배와 반복 활동](ABUSE_WATCH.md) | 검토할 사건. 자동 제재는 없음 | Spark, 항상 |
| [유형별 게시글과 반응](CONTENT_HOURLY.md) | 글, 댓글, 좋아요, 열람 | Spark, 매시 10분 |
| [이용자와 재방문율](MEMBERS_DAILY.md) | DAU·WAU·MAU, D1·D7·D30 | Spark, 04:30 |
| [회원 일별 팩트와 이탈 자료](MEMBER_RETENTION.md) | 회원 사본, 받은 반응, 회원 묶음 | Spark, 매일 06:10 |
| [태그와 검색어 트렌드](TREND_DAILY.md) | 많이 늘어난 단어, 함께 쓰인 태그 | Spark, 04:50 |
| [데이터 레이크](LAKE_DAILY.md) | 이벤트 원본, 품질 검사, 분석 표, 가입 후 전환 | Spark, 05:20 |
| [작성자 주간 성장](CREATOR_WEEKLY.md) | 지금은 제재 기록의 하루 사본만 | Spark, 06:30 |
| [광고 노출 표와 학습 자료](AD_MART.md) | 노출, 클릭, 금액, 전환, 피로도. 가상 회원은 구분해 둠 | Spark, 06:00 |
| [시간별 이용 확정](USAGE_HOURLY.md#다음-날-확정하기) | 어제의 시간별 이용을 다시 센 값 | Spark, 05:40 |
| [검색 배치 6종](#검색-배치-예약) | 시간별 검색 순위·태그, 검색 행동·품질·재검색어, 수요와 공급 | Spark, 시간별 2개와 일별 5개 예약 |
| [가상 회원 명단](VIRTUAL_MEMBERS.md) | 가입한 가상 회원의 번호 | Spark, 아직 예약하지 않음 |
| [체류 시간](post_dwell.py) | 게시물별 관심도 | Python, 04:00 |
| [광고 성과](ad_performance.py) | 노출, 클릭, 피로도 | Python, 광고를 켤 때 함께 |

Spark 작업은 [실행 환경 안내](../../infra/spark/README.md), Python 작업은 아래 순서로 켭니다. 다시 계산하거나 값이 다른 이유를 찾을 때는 [재처리 안내](../workflows/README.md)를 봅니다.

## 검색 배치 예약

[Gateway 정식 설치기](../../infra/spark/README.md)를 적용하면 `tmi-search-batch@<예약 이름>.timer`가 같은 이름의 서비스에서 `run_batch.sh --scheduled <예약 이름>`을 호출합니다. 모든 시각은 한국 시간입니다. 아래 `D`는 실행일 기준 어제입니다.

| 예약 시각 | 예약 이름 | Python 배치와 인자 | 결과 |
| --- | --- | --- | --- |
| 매시 02분 | `rank_recent` | `search_rank_hourly.py --recent 2` | [최근 완료된 2시간의 잠정 순위](../../docs/design/search-ranking.md) |
| 매시 06분 | `hourly_tags` | `hourly_tags.py` | [최근 완료된 2시간의 태그](../../docs/design/search-keyword-trends.md) |
| 매일 07:16 | `search_daily` | `search_daily.py --date D` | [검색별 행동 Gold](SEARCH_DAILY.md) |
| 매일 07:28 | `search_quality_hourly` | `search_quality_hourly.py --date D` | [시간·검색어별 검색 품질](SEARCH_QUALITY_HOURLY.md) |
| 매일 07:37 | `search_rank_hourly` | `search_rank_hourly.py --date D` | 전날 순위 확정 |
| 매일 07:45 | `search_reformulations_daily` | `search_reformulations_daily.py --date D` | [재검색어 제안](SEARCH_REFORMULATIONS_DAILY.md) |
| 매일 07:52 | `keyword_gap_daily` | `keyword_gap_daily.py --date D` | [검색 수요와 콘텐츠 공급 비교](keyword_gap_daily.py) |

- [공용 실행기](run_batch.sh)는 배치 잠금을 최대 600초 기다립니다. 잠금을 얻은 뒤 [실행 조건](search_schedule.py)을 검사합니다. 시간별 작업은 UTC 정시부터 다음 정시 전까지 같은 작업의 정기 실행 이력이 한 번이라도 있으면 중단합니다. 일별 예약은 KST 어제 날짜(D)로 한 번만 제출합니다. 같은 작업·날짜의 실행 이력이 하나라도 있으면 다시 제출하지 않습니다. `search_daily`는 D−1과 D의 `lake_daily`, 나머지 네 작업은 D의 `search_daily` 최신 실행이 성공해야 합니다. `keyword_gap_daily`는 D의 `trend_daily` 성공도 확인합니다.
- 정기 실행은 모두 `tmi_admin.pipeline_runs.is_backfill=0`입니다. 잠정 순위의 이력 이름은 `search_rank_hourly_recent`, 확정 순위는 `search_rank_hourly`, 태그는 `content_tag_hourly`입니다. 나머지는 예약 이름과 같습니다.
- 검색 예약은 `Persistent=false`, `Restart=no`입니다. 꺼져 있던 동안 놓친 예약이나 실패한 작업은 자동으로 재실행하지 않습니다. 먼저 서비스 저널과 실행 이력을 확인하세요. 별도 승인을 받아 복구할 때는 `run_batch.sh <작업> --date YYYY-MM-DD` 또는 `--from YYYY-MM-DD --to YYYY-MM-DD`를 사용합니다. 이때는 `is_backfill=1`입니다.

### 자정을 넘긴 행동과 지연 입력

예를 들어 12월 30일 23시 55분 검색의 클릭이 31일 0시 2분에 발생하면, 30일 자료만 있는 첫 집계는 잠정값입니다. 31일 실버가 완성되면 31일 대상 예약에서 30일 검색을 다시 계산합니다. 이때 `search_daily`는 29일의 검색 시작과 30일의 클릭도 비교해 같은 반응을 두 검색에 연결하지 않습니다.

- 예약이 D를 처리한 뒤 같은 잠금 안에서 이전 8일(지연 허용 7일과 자정 직전 하루)을 확인합니다. `search_daily`는 기존 Gold보다 새 실버가 있을 때만, `search_quality_hourly`와 `search_reformulations_daily`는 해당 집계 이후 Gold를 갱신했을 때만 다시 계산합니다.
- 예약 시작일(2026-12-30)부터 대상 작업과 필요한 원천의 최신 실행이 모두 성공한 날짜만 갱신합니다. 갱신은 날짜별 `is_backfill=1`로 기록합니다. 이력이 없거나 실패·진행 중인 날은 복구 대상입니다. 날짜를 지정한 수동 실행은 지정한 날짜만 처리합니다.
- 자정 이후 클릭·반응·재검색은 순위와 글감 산정에 쓰지 않습니다. 지연된 **검색 시작** 때문에 검색량이나 무결과 수가 바뀌면 해당 날짜의 이용 통계와 트렌드를 대조하고 순위·글감 집계의 별도 재처리 여부를 확인합니다.

## 서버에서 켜기

**FastAPI 서버 한 대에서만 켭니다.** 백엔드와 별도 프로세스이고 blue/green 전환과 관계없습니다. 실행 계정(`tmi-ingest`), 가상환경, 코드 폴더는 [컨슈머](../ingestion/mongodb/README.md#서버에서-켜기)와 같은 것을 씁니다.

1. **DB 계정을 준비합니다.** [017_post_dwell_daily.sql](../../database/migrations/017_post_dwell_daily.sql)이 먼저 적용돼 있어야 합니다.

   ```sql
   -- MariaDB
   CREATE USER 'tmi_daily'@'<서버 IP>' IDENTIFIED BY '<비밀번호>';
   GRANT SELECT (id, title, content) ON tmi.posts TO 'tmi_daily'@'<서버 IP>';
   GRANT SELECT, INSERT, DELETE ON tmi_admin.post_dwell_daily TO 'tmi_daily'@'<서버 IP>';
   GRANT SELECT, INSERT, UPDATE ON tmi_admin.pipeline_runs TO 'tmi_daily'@'<서버 IP>';
   ```

   ```js
   // MongoDB의 admin DB
   db.createRole({ role: "tmiActivityRead", roles: [], privileges: [
     { resource: { db: "tmi", collection: "user_activities" }, actions: ["find"] }] })
   db.createUser({ user: "tmi_daily", pwd: passwordPrompt(), roles: ["tmiActivityRead"] })
   ```

2. **`/etc/tmi/daily.env`를 만듭니다.** 소유자는 `root:tmi-ingest`, 권한은 `640`입니다. 비밀번호의 특수 문자는 URL 인코딩합니다.

   ```ini
   ANALYTICS_DATABASE_URL=mysql+pymysql://tmi_daily:<비밀번호>@<MariaDB 주소>:3306/tmi_admin?charset=utf8mb4
   MONGODB_URI=mongodb://tmi_daily:<비밀번호>@<MongoDB 주소>:27017/?authSource=admin
   ```

3. **코드를 설치하고 유닛을 등록합니다.** 코드는 Jenkins의 `data-pipelines` 작업이 설치합니다.

   ```bash
   sudo cp infra/systemd/tmi-daily@.service infra/systemd/tmi-daily@.timer /etc/systemd/system/
   sudo systemctl daemon-reload
   ```

4. **한 번 실행해 보고 타이머를 켭니다.** 어제의 기록이 있어야 합니다.

   ```bash
   sudo systemctl start tmi-daily@post_dwell
   journalctl -u tmi-daily@post_dwell -n 20
   sudo systemctl enable --now tmi-daily@post_dwell.timer
   systemctl list-timers 'tmi-daily@*'
   ```

## 확인과 다시 계산

실행 기록은 `tmi_admin.pipeline_runs`에 남습니다. 실패하면 10분 간격으로 모두 세 번까지 실행하고, 그래도 실패하면 이전 결과를 그대로 둡니다. 그날 기록이 하나도 없을 때도 실패로 봅니다.

새벽 4시에 서버가 꺼져 있었으면 켜진 뒤 바로 어제 것을 계산합니다. 이틀 넘게 꺼져 있었거나 컨슈머가 밀렸으면 빠진 날짜를 직접 계산합니다. 여러 번 실행해도 결과가 같고, 원본이 지워지는 30일 안에만 할 수 있습니다.

```bash
sudo systemd-run --pipe --wait -p User=tmi-ingest -p EnvironmentFile=/etc/tmi/daily.env \
  -p WorkingDirectory=/opt/tmi/releases/current \
  /opt/tmi/.venv/bin/python -B data-pipelines/transforms/post_dwell.py --mongo --date 2026-12-24
```
