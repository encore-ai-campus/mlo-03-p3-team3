# Hive Metastore에 레이크 표 등록 (#538)

[hive_catalog.py](hive_catalog.py)는 HDFS에 이미 있는 Parquet 표를 Hive Metastore에 등록합니다. 데이터는 옮기거나 바꾸지 않습니다. 규칙은 [메타데이터 관리 규칙](../../docs/data/metadata.md) 4~6장, 설치는 [Hive로 표 목록 관리하기](../../docs/data/hive.md)를 따릅니다.

```bash
spark-submit hive_catalog.py plan  clean.searches 2026-12-29                     # 문장만 출력(기본으로 먼저 실행)
spark-submit hive_catalog.py apply clean.searches 2026-12-29                     # 표와 그날 파티션 등록
spark-submit hive_catalog.py check clean.searches 2026-12-29                     # 폴더와 표의 행 수 비교
spark-submit hive_catalog.py plan  clean.searches 2026-12-29 hdfs://<nameservice> # 위치에 논리 nameservice
```

| 상황 | 하는 일 |
| --- | --- |
| 표가 없음 | 그날 폴더의 Parquet 스키마로 `CREATE EXTERNAL TABLE IF NOT EXISTS`. `external.table.purge=false` |
| 표가 있고 맨 뒤에 열이 더해짐 | `ADD COLUMNS`로 따라감 |
| 열이 빠짐, 순서·타입·파티션이 바뀜 | **아무것도 바꾸지 않고 실패**(fail-closed). 새 열을 만들어 옮기는 방법은 규칙 6장 |
| 그날 `_SUCCESS`가 없음 | 등록하지 않고 실패 |
| 같은 날을 다시 등록 | `ADD IF NOT EXISTS`라 그대로 |
| `contracts/lake/tables.json`에 없거나 없애는 중인 표 | 등록하지 않음. 표 설명은 목록의 "한 행"을 씀 |

- 위치는 `/clean/searches`처럼 경로만 쓰거나 `hdfs://이름` 형태의 논리 nameservice만 앞에 붙입니다. IP나 포트는 받지 않습니다(M2).
- 파티션 폴더의 `dt=`는 그대로 둡니다. `%3D`로 바꾸면 Hive가 0행을 읽습니다(hive-01 시험, 2026-12-30).
- 이름은 모두 백틱으로, 문자열은 작은따옴표로 씁니다. Metastore DB에 `ANSI_QUOTES`를 켜도 뜻이 같습니다.
- 세션 시간대는 UTC로 둡니다(M7).
- 아직 하지 않는 것: `raw.events`처럼 두 단계 파티션 표, 날짜로 나누지 않는 `dim_` 표, `lake_daily`에서 자동 등록, 보존 기간이 지난 파티션 삭제. HDFS 권한은 바꾸지 않으므로 `/raw`는 등록해도 작업 계정만 읽습니다.
- 운영 Metastore에 등록하는 일은 따로 승인을 받고 합니다.
