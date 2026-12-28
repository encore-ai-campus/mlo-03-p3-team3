# 하루 단위 집계

MongoDB에 쌓인 행동 기록을 한국 시간 하루마다 계산해 분석 DB(`tmi_admin`)에 넣습니다. 계산 기준은 [행동 이벤트 명세 9장](../../docs/design/behavior-events.md#9-모은-데이터로-계산할-지표)에 있습니다.

| 파일 | 결과 | 자동 실행 |
| --- | --- | --- |
| [post_dwell.py](post_dwell.py) | 게시물별 체류 시간 `post_dwell_daily` | 매일 새벽 4시 |
| [ad_performance.py](ad_performance.py) | 광고 성과 `ad_hourly` 등 | 광고를 켤 때 함께 켭니다 |
| [members_daily.py](members_daily.py) | DAU·WAU·MAU, 재방문율. Spark로 계산합니다: [안내](MEMBERS_DAILY.md) | 매일 새벽 4시 30분, 클러스터 |
| [content_hourly.py](content_hourly.py) | 시간별·유형별 글, 댓글, 좋아요, 열람. Spark로 계산합니다: [안내](CONTENT_HOURLY.md) | 매시 10분, 클러스터 |
| [trend_daily.py](trend_daily.py) | 태그와 검색어의 하루 트렌드. Spark로 계산합니다: [안내](TREND_DAILY.md) | 매일 새벽 4시 50분, 클러스터 |
| [lake_daily.py](lake_daily.py) | 이벤트 원본의 HDFS 저장, 품질 검사, 분석 표. Spark로 계산합니다: [안내](LAKE_DAILY.md) | 매일 새벽 5시 20분, 클러스터 |

항상 켜 두는 Spark 작업은 따로 있습니다: [관심 급증 글](POST_SURGE.md), [시간별 이용 집계](USAGE_HOURLY.md), [도배와 반복 활동](ABUSE_WATCH.md)

지난 날짜를 다시 계산하거나 값이 다른 이유를 찾을 때는 [재처리 안내](../workflows/README.md)를 봅니다.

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
