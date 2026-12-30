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
- 표 목록은 `--registry`, 환경 변수 `TMI_LAKE_REGISTRY`, 저장소의 `contracts/lake/tables.json` 순서로 찾습니다. 지금 Spark 배포 묶음([infra/spark](../../infra/spark/README.md#배포))에는 `contracts/`가 없으므로, 묶음에 `contracts/lake`를 더하거나 정본 경로를 넘겨야 합니다. 찾지 못하면 등록하지 않습니다.
- 아직 하지 않는 것: `raw.events`처럼 두 단계 파티션 표, 날짜로 나누지 않는 `dim_` 표, `lake_daily`에서 자동 등록, 보존 기간이 지난 파티션 삭제. HDFS 권한은 바꾸지 않으므로 `/raw`는 등록해도 작업 계정만 읽습니다.
- 운영 Metastore에 등록하는 일은 따로 승인을 받고 합니다.
