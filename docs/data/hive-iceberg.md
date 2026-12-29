# Hive와 Iceberg: 버전과 쓰는 범위 (초안)

2026-12-29에 공식 문서와 배포 저장소에서 확인한 버전입니다. **아직 설치하거나 시험하지 않았습니다.** 표 이름과 등록 규칙은 [메타데이터 관리 규칙](metadata.md)에 있습니다.

## 1. 역할

```mermaid
flowchart LR
    S["Spark 3.5<br/>읽기, 쓰기, 계산"] --> M["Hive Metastore<br/>표 이름과 위치"]
    M --> P["그냥 Parquet 표<br/>raw, 지금의 clean과 mart"]
    M --> I["Iceberg 표<br/>고쳐 쓰는 팩트 표"]
    P --> H["HDFS"]
    I --> H
```

| | 하는 일 | 없으면 |
| --- | --- | --- |
| Hive Metastore | 표의 이름, 열, 위치를 기억함 | 폴더 경로를 알아야 읽음 |
| Iceberg | 파일 묶음을 표처럼 고치고, 지우고, 되돌림 | 한 행을 고치려면 하루치를 통째로 다시 씀 |

둘은 서로 대신하지 않습니다. Hive는 **목록**, Iceberg는 **저장 방식**입니다.

## 2. 버전

| | 우리 것 | 가장 새 버전 | 제안 | 이유 |
| --- | --- | --- | --- | --- |
| Hive Metastore | 없음 | [4.2.1](https://hive.apache.org/general/downloads/) (2026-08-24) | **3.1.3** | Spark 3.5가 연결할 수 있는 가장 높은 버전 |
| Iceberg | 없음 | [1.12.0](https://iceberg.apache.org/releases/) (2026-09-29) | **1.12.0** | Spark 3.5용 파일이 함께 나오고 계속 지원됨 |
| Spark | 3.5.8 | 3.5.10 (2026-11-22), 4.3.0 | 3.5.10 | [2027년 11월까지 보안 수정만](https://spark.apache.org/versioning-policy.html) 나옴. 급하지 않음 |

### Hive: 왜 새 버전을 못 쓰나

| Spark | [연결할 수 있는 Hive Metastore](https://spark.apache.org/docs/3.5.10/sql-data-sources-hive-tables.html) |
| --- | --- |
| 3.5.8, 3.5.10 | 2.3.9까지, 3.0.0~3.1.3 |
| 4.0.3 | 4.0.1까지 |
| 4.1.2, 4.3.0 | 4.1.0까지 |

- **지원되는 Hive는 4.2.x뿐인데, 가장 새 Spark도 4.1.0까지만 연결합니다.** 그래서 Spark를 올려도 지금은 해결되지 않습니다.
- 3.1.3은 2024년 10월에 지원이 끝나 보안 수정이 더 나오지 않습니다. 4.2.1에서는 Metastore의 보안 문제도 고쳤습니다. 그래서 Metastore 포트는 Spark를 돌리는 서버에서만 접속하게 막습니다.
- 3.1.3은 [Java 8](https://github.com/apache/hive/blob/rel/release-3.1.3/README.md)에서 돕니다. 우리 서버에는 Java 11과 17만 있어 **Metastore용으로 Java 8을 따로 설치해야 합니다.** 설치 파일은 312MB입니다.

### Iceberg: 우리 서버에서 되나

| 조건 | 우리 것 | 결과 |
| --- | --- | --- |
| Spark 3.5, Scala 2.12 | 3.5.8, 2.12 | 맞음. `iceberg-spark-runtime-3.5_2.12-1.12.0.jar` (약 46MB) |
| Java 17 이상(1.11.0부터 Java 11은 안 됨) | Spark 작업은 `gateway`와 워커 모두 Java 17 | 맞음 |
| 표 목록을 둘 곳 | Hive Metastore, DB(JDBC), HDFS 폴더, REST 가운데 고름 | [아래](#3-표-목록을-어디에-둘까) |
| Hive에서 직접 SQL로 조회 | Hive 4.0 이상에서 온전히 지원 | 3.1.3으로는 하지 않음. 조회는 Spark로 |

Iceberg 1.12.0은 Spark 3.5.9와 Hadoop 3.4.3으로 만들어졌고 우리는 Spark 3.5.8과 Hadoop 3.3.6입니다. 문서로는 맞지만 실제로 읽고 쓰는 시험이 필요합니다.

## 3. 표 목록을 어디에 둘까

| | 가. Hive Metastore 3.1.3 **(제안)** | 나. MariaDB에 바로(Iceberg JDBC) |
| --- | --- | --- |
| 새로 켤 서버 프로그램 | Metastore, Java 8 | 없음 |
| 그냥 Parquet 표도 이름으로 찾기 | 됨 | 안 됨. Iceberg로 바꾼 표만 |
| 지원이 끝난 프로그램 | 있음 | 없음 |
| 알맞은 때 | 지금 표를 그대로 두고 이름만 붙일 때 | 모든 표를 Iceberg로 바꿀 때 |

지금 쌓이는 표가 모두 그냥 Parquet라서 가를 제안합니다. `SparkSessionCatalog`로 연결하면 두 종류의 표를 같은 이름 규칙으로 씁니다. 나중에 모든 표를 Iceberg로 바꾸면 나로 옮겨 Hive를 없앨 수 있습니다.

## 4. 어느 표에 Iceberg를 쓰나

**나중에 값이 바뀌는 새 팩트 표부터 씁니다.** 한 번 쓰고 끝나는 표는 지금 방식으로 충분합니다.

| 표 | 방식 | 이유 |
| --- | --- | --- |
| `raw.events` | 그냥 Parquet | 받은 그대로 더하기만 함 |
| 지금의 `clean`, `mart` 표 | 그냥 Parquet | 하루치를 통째로 바꾸는 코드가 이미 돌고 있음 |
| `mart.fact_safety_case` | **Iceberg** | 조치와 이의제기가 며칠 뒤에 붙음. 가장 먼저 |
| `mart.fact_ad_impression` | **Iceberg** | 전환이 7일 뒤에 확정됨 |
| `mart.fact_feed_impression`, `fact_search`, `fact_member_day` | 처음에는 그냥 Parquet | 하루가 지나면 거의 바뀌지 않음 |
| `ai` 표 | 그냥 Parquet | 한 번 만든 버전은 고치지 않음 |

### Iceberg 표에서 달라지는 것

| 지금 규칙 | Iceberg 표에서는 |
| --- | --- |
| `EXTERNAL`로 만들고 폴더를 지정 | `USING iceberg`로 만듦. 폴더 안은 Iceberg가 관리 |
| 날짜를 `ADD PARTITION`으로 등록 | 필요 없음. 저장과 함께 등록됨 |
| 하루치 폴더를 덮어씀 | `MERGE INTO`로 바뀐 행만 고침 |
| 보존 기간이 지난 폴더를 지움 | **폴더를 직접 지우면 표가 깨짐.** `DELETE`로 지움 |
| `_SUCCESS`로 다 썼는지 확인 | 저장 기록(스냅샷)으로 확인 |

- **`DELETE`만으로는 파일이 바로 사라지지 않습니다.** 되돌릴 수 있게 옛 파일을 남기기 때문입니다. 탈퇴한 회원의 기록은 `expire_snapshots`까지 실행해야 실제로 지워집니다.
- 옛 기록을 정리하지 않으면 용량이 계속 늘어납니다. 일주일에 한 번 `expire_snapshots`와 작은 파일 합치기를 돌립니다. 되돌릴 수 있는 기간은 7일을 제안합니다.

## 5. 시험할 것

운영에 넣기 전에 따로 만든 환경에서 확인합니다.

- [ ] Metastore 3.1.3에 Spark 3.5.8이 연결되고, 지금 표 3개의 행 수가 폴더를 바로 읽은 것과 같음
- [ ] Metastore가 쓰는 DB로 우리 MariaDB 10.11이 됨
- [ ] Iceberg 표를 만들고 `MERGE INTO`를 두 번 돌려도 결과가 같음
- [ ] 저장하는 중에 작업을 끊어도 앞의 내용이 그대로 읽힘
- [ ] `DELETE`와 `expire_snapshots` 뒤에 HDFS에서 파일이 실제로 없어짐
- [ ] 항상 켜 두는 작업 3개와 함께 돌 때 메모리가 모자라지 않음

시험을 통과하면 [prepare_vm.sh](../../infra/spark/prepare_vm.sh)의 파일 목록에 Iceberg를 더합니다. 이 스크립트가 HDFS의 공용 Spark 폴더에도 올립니다.
