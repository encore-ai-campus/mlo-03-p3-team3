# Hive로 표 목록 관리하기 (초안)

**결정(2026-12-29): 표 목록은 Hive Metastore로 관리합니다.** 데이터는 지금처럼 HDFS의 Parquet에 두고, 계산은 Spark가 합니다. Iceberg는 [추후 후보](#6-추후-후보-iceberg)로 남깁니다.

2026-12-29에 공식 문서와 배포 저장소에서 버전을 확인했습니다. 당시 Metastore 설치와 시험은 진행하지 않았습니다. 표 이름과 등록 규칙은 [메타데이터 관리 규칙](metadata.md)에 있습니다.

| 확인할 내용 | 확인 방법 |
| --- | --- |
| 설치 계획 | [설치 계획](#3-설치-계획)에서 서버, Java 버전, 메타데이터 DB와 권한을 확인합니다. |
| 개발 중인 표 정의 | [표 목록](../../contracts/lake/tables.json)과 [검사 도구](../../scripts/verify_lake_tables.py)로 코드와 사전을 대조합니다. 이 검사는 카탈로그에 표를 등록하지 않습니다. |
| 등록 도구 | [`hive_catalog.py` 사용법](../../data-pipelines/transforms/HIVE_CATALOG.md)에서 날짜별 Parquet 스키마를 확인하세요. `plan`은 SQL을 출력하고, `apply`는 메타데이터를 변경하며, `check`는 열과 행을 대조합니다. |
| 실제 카탈로그 반영 | [시험 절차](#5-시험할-것)에 따라 대상 Metastore에 연결한 Spark에서 표 정의와 날짜별 파티션, 조회 결과를 확인합니다. 이 문서에는 해당 환경의 실행 결과가 없습니다. |

2026-12-30의 격리 시험에서 파티션 경로의 `dt=`를 그대로 유지하고, latin1 환경에서 설명을 영문으로 제한해야 함을 확인했습니다. 등록 도구는 `built` 표와 `_SUCCESS`가 있는 날짜를 대상으로 합니다. 다중 파티션, 날짜가 없는 기준 표와 만료 파티션 삭제는 지원하지 않습니다.

[일별 등록 도구](../../data-pipelines/transforms/HIVE_CATALOG.md#매일-자동-등록)는 지정한 표의 어제와 그제 파티션을 확인합니다. `HIVE_TABLES`가 비어 있으면 실행하지 않고, `HIVE_APPLY=1`을 지정해야 등록합니다. 패키지에 도구가 포함됐는지, [정기 실행](../../infra/spark/README.md#실행-간격)을 설정했는지, 대상 파티션을 실제로 등록했는지 각각 확인하세요.

## 1. 구성

```mermaid
flowchart LR
    S["gateway의 Spark 작업"] -->|"표 이름으로 물음"| M["gateway의 Hive Metastore"]
    M -->|"표 정보 저장"| D["MariaDB의 hive_metastore"]
    S -->|"데이터를 읽고 씀"| H["HDFS의 raw, clean, mart, ai"]
```

Metastore에는 표의 이름, 열, 폴더, 날짜만 있습니다. 데이터는 지나가지 않으므로 Metastore가 고장 나도 HDFS의 파일은 그대로입니다. **대신 표 이름으로 읽는 작업은 멈춥니다.**

## 2. 버전

| | 우리 것 | 가장 새 버전 | 쓸 버전 |
| --- | --- | --- | --- |
| Hive Metastore | 없음 | [4.2.1](https://hive.apache.org/general/downloads/) (2026-08-24) | **3.1.3** |
| Spark | 3.5.8 | 3.5.10 (3.5 계열), 4.3.0 | 3.5.8 그대로 |

| Spark | [연결할 수 있는 Hive Metastore](https://spark.apache.org/docs/3.5.10/sql-data-sources-hive-tables.html) |
| --- | --- |
| 3.5.8, 3.5.10 | 2.3.9까지, 3.0.0~3.1.3 |
| 4.0.3 | 4.0.1까지 |
| 4.1.2, 4.3.0 | 4.1.0까지 |

- **지원되는 Hive는 4.2.x뿐인데, 가장 새 Spark도 4.1.0까지만 연결합니다.** Spark를 올려도 지금은 해결되지 않아 3.1.3을 씁니다.
- 3.1.3은 2024년 10월에 지원이 끝나 보안 수정이 나오지 않습니다. 그래서 Metastore 포트는 Spark를 돌리는 서버에서만 접속하게 막습니다.
- 3.1.3은 [Java 8](https://github.com/apache/hive/blob/rel/release-3.1.3/README.md)에서 돕니다. 우리 서버에는 Java 11과 17만 있어 **Metastore용으로 Java 8을 따로 설치합니다.** Spark와 Hadoop의 Java는 바꾸지 않습니다.
- Spark 3.5의 보안 수정은 [2027년 11월까지](https://spark.apache.org/versioning-policy.html) 나옵니다. 그 전에 Spark와 Hive를 함께 올릴지 정합니다.

## 3. 설치 계획

| 항목 | 제안 |
| --- | --- |
| 서버 | `gateway`. 꺼지면 Spark 작업도 멈추는 서버라 멈출 곳이 늘지 않음 |
| 켜는 방법 | Docker 없이 systemd 서비스 `tmi-hive-metastore`, 전용 계정 `tmi-hive` |
| 표 정보를 둘 곳 | MariaDB의 새 데이터베이스 `hive_metastore`와 전용 계정. 업무 데이터베이스 권한은 주지 않음 |
| 포트 | 9083. `gateway` 안과 Spark 워커에서만 접속 |
| 접속 정보 | `/etc/tmi-hive/`에 두고 저장소에는 넣지 않음 |
| 켜지 않는 것 | 조회 서버(HiveServer2). 조회는 `spark-sql`로 함 |

| 순서 | 할 일 | 문제가 생기면 |
| ---: | --- | --- |
| 1 | 시험 환경에서 [5장](#5-시험할-것)을 모두 확인 | 운영은 그대로 |
| 2 | `gateway`의 메모리를 늘릴지 정함. 6GB 가운데 [Spark 작업이 한도까지 쓰면 4.8GB](../../infra/spark/README.md#vm-크기)라, Metastore에 512MB를 주면 운영체제 몫이 0.6GB 아래로 줄어듦. **8GB 제안** | 늘리기 전에는 설치하지 않음 |
| 3 | MariaDB에 데이터베이스와 계정을 만듦. [백업 대신 다시 등록](#7-metastore를-잃었을-때) | 새로 만든 것만 지움 |
| 4 | Java 8과 Hive 3.1.3 설치, `schematool`로 초기화, 서비스 시작 | 서비스를 끔. 배치는 아직 Hive를 쓰지 않음 |
| 5 | 지금 있는 표를 등록하고 행 수를 견줌 | 표 등록만 지움. `EXTERNAL`이라 파일은 남음 |
| 6 | `lake_daily`가 저장한 뒤 날짜를 등록하게 바꿈 | 이전 코드로 되돌림 |

운영 서버와 DB를 바꾸는 3~6번은 하나씩 승인을 받고 합니다.

Spark에는 아래 설정을 더합니다.

```properties
spark.sql.catalogImplementation   hive
spark.sql.hive.metastore.version  3.1.3
spark.sql.hive.metastore.jars     path
spark.hadoop.hive.metastore.uris  thrift://<gateway>:9083
```

`path`를 쓰면 Hive 3.1.3 파일이 있는 폴더를 `spark.sql.hive.metastore.jars.path`에 적어야 합니다. 실행할 때마다 인터넷에서 내려받는 `maven`은 쓰지 않습니다.

## 4. 나중에 값이 바뀌는 표

Hive의 Parquet 표는 한 행만 고칠 수 없습니다. **값이 바뀐 날의 폴더를 통째로 다시 씁니다.** 지금 `lake_daily`가 늦게 온 기록을 다루는 방식과 같습니다.

| 표 | 다시 쓰는 날 | 이유 |
| --- | --- | --- |
| `mart.fact_safety_case` | [안전 관제 배치](../../data-pipelines/transforms/SAFETY_DAILY.md)가 집계하는 365일 범위 안의 사건 탐지일 | 조치와 이의제기가 여러 날에 걸칩니다. 초안은 어제 상태가 바뀐 사건의 탐지일만 다시 쓰는 방식이었습니다. |
| `mart.fact_ad_impression` | 최근 9일. 과금을 취소하면 그 클릭의 8일 전부터 | 전환을 클릭 뒤 7일까지 기다림. 자정을 넘긴 클릭 때문에 하루를 더함 |
| `mart.fact_feed_impression`, `fact_search` | 어제와 그제 | 자정을 넘긴 반응과 클릭 |
| `mart.fact_member_day` | 어제와 그제 | 늦게 온 활동 기록 |

- 하루치가 작아 다시 쓰는 부담이 크지 않습니다. 2026년 12월 29일 HDFS에는 세 벌씩 저장한 것을 모두 합쳐 1.2GB가 있습니다.
- **다시 쓰는 몇 초 동안 읽으면 그날이 비어 보일 수 있습니다.** 새벽 배치 시간에는 이 표를 읽는 작업을 두지 않습니다.
- 탈퇴한 회원의 기록을 지울 때도 그 회원이 있는 날의 폴더를 모두 다시 써야 합니다.

## 5. 시험할 것

- [ ] Hive 3.1.3이 우리 Hadoop 3.3.6과 함께 켜짐(두 프로그램에 든 `guava` 버전이 달라 충돌할 수 있음)
- [ ] MariaDB 10.11에서 `schematool` 초기화와 재시작이 됨
- [ ] Java 17로 도는 Spark 3.5.8이 연결되고, 지금 있는 표의 행 수가 폴더를 바로 읽은 것과 같음
- [ ] 시각과 `DECIMAL` 값이 폴더를 바로 읽은 것과 같음
- [ ] 작업 계정만 읽는 `/raw`도 권한 오류 없이 등록되고, 다른 계정으로는 여전히 읽지 못함
- [ ] 표를 지워도 HDFS 파일이 남음
- [ ] Metastore를 끄면 어떤 작업이 실패하는지, 다시 켜면 이어지는지
- [ ] 항상 켜 두는 작업 3개와 배치 1개가 도는 동안 메모리가 모자라지 않음

## 6. 추후 후보: Iceberg

한 행만 고치거나 지우고, 저장 도중에도 앞의 내용을 그대로 읽게 해 주는 저장 방식입니다. Hive를 대신하는 것이 아니라 **Hive에 등록한 표에 더해서** 씁니다.

| 확인한 것 | 결과 |
| --- | --- |
| 버전 | [1.12.0](https://iceberg.apache.org/releases/) (2026-09-29). Spark 3.5용 파일이 함께 나옴 |
| 우리 서버 | Java 17이 필요하고, Spark 작업은 이미 Java 17로 돎 |
| Hive 3.1.3과 함께 | Spark에서 읽고 쓰는 것은 됨(문서 기준). Hive에서 직접 조회는 4.0부터 온전히 지원 |

아래 가운데 하나라도 생기면 다시 봅니다.

- 날짜를 다시 쓰는 시간이 새벽 배치 시간을 넘김
- 다시 쓰는 동안 빈 날짜가 화면이나 학습 자료에 나타남
- 회원의 기록을 자주 지워야 함

## 7. Metastore를 잃었을 때

**백업하지 않고 다시 등록합니다.** Metastore에는 표 이름, 열, 폴더, 날짜만 있고 모두 HDFS 폴더와 [표 목록](../../contracts/lake/tables.json)에서 다시 만듭니다. 데이터는 HDFS에 그대로 있습니다. 손으로 만든 표나 뷰를 Metastore에만 두면 되살릴 수 없으므로 만들지 않습니다.

1. Hive 서버에서 `tmi-hive-metastore`를 멈춥니다. 새 이름의 빈 데이터베이스(`CHARACTER SET latin1`)를 만들어 기존 계정에 권한을 주고, 접속 주소(`javax.jdo.option.ConnectionURL`)를 그쪽으로 바꿉니다. 주소는 `hive-site.xml`과 systemd 추가 설정에 함께 있을 수 있어 둘 다 봅니다. `schematool -dbType mysql -initSchema`로 초기화한 뒤 다시 켭니다. 망가진 데이터베이스는 다시 등록이 끝날 때까지 지우지 않습니다.
2. `gateway`의 Spark가 새 Metastore를 보는지 확인합니다. `spark.hadoop.hive.metastore.uris`가 없으면 Spark가 자기 폴더에 임시 Metastore를 만들어, 등록에 성공한 것처럼 보입니다.
3. `hive_daily`와 같은 환경 변수(`HIVE_TABLES`, `HIVE_LAKE_BASE`, `HIVE_APPLY=1`)로 남아 있는 날을 앞에서부터 등록합니다.

   ```bash
   bash data-pipelines/transforms/run_batch.sh hive_daily --from <가장 오래된 날> --to <어제>
   ```

4. 표마다 `hive_catalog.py check`로 폴더와 견줍니다. 중간에 열이 바뀐 표가 있으면 3번이 그날에서 멈추므로 `HIVE_TABLES`에서 빼고, [등록 도구의 조건](../../data-pipelines/transforms/HIVE_CATALOG.md#매일-자동-등록)에 따라 바뀐 뒤의 날부터 등록합니다.
