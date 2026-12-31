# Hive Metastore에 레이크 표 등록 (#538)

[hive_catalog.py](hive_catalog.py)는 HDFS에 이미 있는 Parquet 표를 Hive Metastore에 등록합니다. 데이터는 옮기거나 바꾸지 않습니다. 규칙은 [메타데이터 관리 규칙](../../docs/data/metadata.md) 4~6장, 설치는 [Hive로 표 목록 관리하기](../../docs/data/hive.md)를 따릅니다.

```bash
spark-submit hive_catalog.py plan  clean.searches 2026-12-29               # 문장만 출력(먼저 실행)
spark-submit hive_catalog.py apply clean.searches 2026-12-29               # 데이터베이스·표·그날 파티션 등록
spark-submit hive_catalog.py check clean.searches 2026-12-29               # 폴더와 표의 열·행 비교
spark-submit hive_catalog.py plan  mart.ad_daily 2026-12-29 hdfs://tmi    # 위치에 논리 nameservice
spark-submit hive_catalog.py plan  mart.ad_daily 2026-12-29 --registry /opt/tmi-spark/contracts/lake/tables.json
```

| 상황 | 하는 일 |
| --- | --- |
| 데이터베이스가 없음 | `CREATE DATABASE IF NOT EXISTS clean LOCATION '/clean'`. 있는데 다른 폴더면 실패 |
| 표가 없음 | 그날 폴더의 Parquet 스키마로 `CREATE EXTERNAL TABLE IF NOT EXISTS`. `external.table.purge=false` |
| 표가 있는데 관리형이거나, 다른 폴더를 가리키거나, purge가 켜짐 | 실패. 지우면 파일이 사라지거나 다른 데이터를 읽을 수 있음 |
| 표가 있고 맨 뒤에 열이 더해짐 | `ADD COLUMNS`로 따라감 |
| 열이 빠짐, 순서·타입·파티션이 바뀜 | **아무것도 바꾸지 않고 실패**(fail-closed). 새 열을 만들어 옮기는 방법은 규칙 6장 |
| 그날 `_SUCCESS`가 없음 | 등록하지 않고 실패 |
| 같은 날을 다시 등록 | 이미 같은 폴더로 등록돼 있으면 아무것도 하지 않음. 다른 폴더(예: `dt%3D…`)로 등록돼 있으면 실패 |
| 같은 날 파일끼리 스키마가 다름 | 실패. `mergeSchema`로 읽은 것과 한 파일로 읽은 것이 다르면 멈춤 |
| `contracts/lake/tables.json`에 없거나 `built`가 아닌 표 | 등록하지 않음 |
| 문장에 영문이 아닌 글자가 있음 | 실행하지 않고 실패. 운영 Metastore가 latin1이라 한글이 들어가면 실패하거나 깨짐 |

- 위치는 `/clean/searches`처럼 경로만 쓰거나 `hdfs://이름` 형태의 논리 nameservice만 앞에 붙입니다. IP나 포트는 받지 않습니다(M2).
- 파티션 폴더의 `dt=`는 그대로 둡니다. `%3D`로 바꾸면 Hive가 0행을 읽습니다(hive-01 시험, 2026-12-30).
- 이름은 모두 백틱으로, 문자열은 작은따옴표로 씁니다. Metastore DB에 `ANSI_QUOTES`를 켜도 뜻이 같습니다.
- 세션 시간대는 UTC로 둡니다(M7).
- 표 설명은 `TMI lake table clean.searches. Row meaning: contracts/lake/tables.json`처럼 영문으로 둡니다. 운영 Metastore의 `TABLE_PARAMS.PARAM_VALUE`가 `latin1_bin`이라 한글 설명을 넣으면 `CREATE`가 `Incorrect string value`로 실패합니다(hive-01 격리 시험과 CODEX 재현, 2026-12-30). 한 행의 뜻은 표 목록과 데이터 사전에서 봅니다. Metastore를 UTF-8로 바꾸는 일은 따로 검토하고 승인을 받습니다.
- `check`는 행 수만이 아니라 열 이름·타입이 같고, 한쪽에만 있는 행(`exceptAll`)이 양쪽 모두 0인지 봅니다. 잘못된 폴더를 가리킨 표가 우연히 행 수만 같아도 통과하지 않습니다. `MAP` 열이 있는 표는 Spark가 비교하지 못해 실패로 끝납니다.
- 표 목록은 `--registry`, 환경 변수 `TMI_LAKE_REGISTRY`, 저장소의 `contracts/lake/tables.json` 순서로 찾습니다. Spark 배포 묶음([package_spark.sh](../../infra/jenkins/package_spark.sh))에 같은 커밋의 `contracts/lake/tables.json`이 들어가므로 운영에서는 따로 주지 않아도 됩니다. 찾지 못하면 등록하지 않습니다.
- 아직 하지 않는 것: `raw.events`처럼 두 단계 파티션 표, 날짜로 나누지 않는 `dim_` 표, 보존 기간이 지난 파티션 삭제. HDFS 권한은 바꾸지 않으므로 `/raw`는 등록해도 작업 계정만 읽습니다.
- 운영 Metastore에 등록하는 일은 따로 승인을 받고 합니다.

## 매일 자동 등록

[hive_daily.py](hive_daily.py)는 하루 배치가 끝난 뒤 정한 표들의 어제와 그제 폴더를 위와 같은 방법으로 등록합니다. 그제까지 보는 것은 `lake_daily`가 매일 그날을 다시 만들기 때문입니다.

| 환경 변수 | 뜻 |
| --- | --- |
| `HIVE_TABLES` | 등록할 표. `clean.searches,mart.ad_daily`처럼 쉼표로 적거나 `all`(만든 표 전부, `raw.events` 제외). 없으면 돌지 않음 |
| `HIVE_LAKE_BASE` | 위치 앞에 붙일 `hdfs://이름`. 없으면 경로만 |
| `HIVE_METASTORE_URI` | Metastore 주소(`thrift://<주소>:9083`). `spark-submit --conf spark.hadoop.hive.metastore.uris=…`로 줘도 됨. 둘 다 없으면 멈춤 |
| `HIVE_APPLY` | `1`이면 등록. 아니면 문장만 출력 |
| `TMI_LAKE_REGISTRY` | 표 목록 경로(위와 같음) |

```bash
HIVE_TABLES=mart.ad_daily HIVE_LAKE_BASE=hdfs://tmi spark-submit hive_daily.py --date 2026-12-29   # 문장만
```

- `HIVE_TABLES`에 목록에 없는 표(오타), 아직 만들지 않은 표, `raw.events`가 있으면 Spark를 켜기 전에 멈춥니다.
- 같은 표의 준비된 날끼리 폴더 스키마를 먼저 견줍니다. 처음 등록할 때 앞날과 뒷날의 열이 맞지 않으면(맨 뒤에 더한 열 말고) 그 표는 아무 날도 등록하지 않습니다.
- 표마다 따로 등록합니다. 한 표에서 실패하면 그 표의 남은 날은 건너뛰고 다른 표는 계속한 뒤, 끝에 실패로 끝납니다. 실패한 표는 위 표의 조건을 보고 고칩니다.
- 그날 `_SUCCESS`가 없는 표는 `not_ready`로 적고 넘어갑니다. 날짜 폴더가 없는 차원 표도 같습니다.
- 앞 작업이 늦어지면:
  - 아직 도는 중이면 배치 잠금이 풀릴 때까지 기다립니다. 30분이 넘으면 실패로 끝내고 10분 뒤 다시 합니다(모두 세 번).
  - 실패했거나 아직 시작하지 않아 폴더가 없으면 그 표만 `not_ready`로 넘어가고, 다음 날 그제 폴더로 등록합니다. 이틀 넘게 늦은 날은 `--date`로 직접 등록합니다.
  - 바로 앞의 `keyword_gap_daily`(7시 52분)는 MariaDB에만 쓰므로, 실패해도 등록 결과는 같습니다.
- `ANALYTICS_DATABASE_URL`이 있으면 `pipeline_runs`에 `hive_daily`로 남깁니다. 등록한 파티션 수가 `rows_written`입니다.
- 열 이름이 바뀐 날을 사이에 둔 표는 열 비교에서 실패합니다. #518 전에 만든 `clean.follows`, `clean.post_hashtags`는 `run_batch.sh db_daily --date <그날>`로 사본에서 다시 만든 뒤 등록합니다. 사본이 없는 표는 바뀐 뒤의 날부터 등록합니다.

켜는 순서는 아래와 같습니다. 운영 Metastore를 바꾸므로 각 단계는 승인을 받고 합니다.

1. `gateway`에서 몇 개 표로 문장만 출력해 봅니다(`HIVE_APPLY` 없이).
2. 같은 표로 `HIVE_APPLY=1` 실행 후 `hive_catalog.py check`로 대조합니다.
3. `/etc/tmi-spark/spark.env`에 위 변수를 넣습니다. [타이머](../../infra/systemd/tmi-spark-batch@hive_daily.timer)(매일 8시 14분, 하루 배치와 검색 예약, 매시 10분 작업이 끝난 뒤)와 [install_spark.sh](../../infra/jenkins/install_spark.sh)의 `batches`에 `hive_daily`가 있어 배포하면 설치되지만, 설치기는 새 예약을 켜지 않습니다. 변수를 넣고 2번을 확인한 뒤 `sudo systemctl enable --now tmi-spark-batch@hive_daily.timer`로 켭니다. `HIVE_TABLES`가 없으면 작업은 실패로 끝납니다.
4. 문제가 없으면 `HIVE_TABLES`에 표를 늘려 갑니다.
