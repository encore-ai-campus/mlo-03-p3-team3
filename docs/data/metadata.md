# 메타데이터 관리 규칙: Hive를 쓴다면 (초안)

HDFS에 쌓이는 표를 **이름, 뜻, 위치, 주인**으로 찾을 수 있게 하는 규칙입니다. 2026-12-29 develop 코드에서 상태를 확인했습니다. 아직 합의 전이고 Hive는 설치하지 않았습니다. [정할 것](#8-정할-것)이 끝나야 확정됩니다.

| 이미 있는 기준 | 이 문서에서 다루지 않는 것 |
| --- | --- |
| [표준화 규칙](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/docs/bronze-silver-gold/docs/data/standardization.md) S01~S12 (초안 브랜치) | 열 이름, 시각, 코드값 |
| [실버 데이터 사전](https://github.com/encore-ai-campus/mlo-03-p3-team3/blob/docs/bronze-silver-gold/docs/data/data-dictionary.md) (초안 브랜치) | 실버 열의 뜻. 이벤트 표 13개는 지금 코드와 열이 모두 같음 |
| [골드와 AI-ready 데이터 사전](gold-dictionary.md) | 골드와 학습 자료 열의 뜻 |
| [데이터 레이크](../../data-pipelines/transforms/LAKE_DAILY.md) | 저장 순서, 보존 기간, 품질 검사 |

## 1. 무엇을 어디에 적나

같은 내용을 두 곳에 손으로 적지 않습니다. 한 곳을 고치면 나머지는 거기서 만들거나 링크합니다.

```mermaid
flowchart LR
    C["코드 lake.py<br/>표와 열의 정의"] --> D["Hive 표 정의<br/>CREATE TABLE"]
    W["데이터 사전 docs/data<br/>열의 뜻"] --> D
    D --> H["Hive Metastore<br/>이름, 타입, 폴더, 날짜"]
    H --> S["Spark SQL로 조회"]
    A["data_assets<br/>주인, 개인정보, 보존"] -.->|"표 이름으로 연결"| H
```

| 적는 곳 | 적는 것 | 지금 상태 |
| --- | --- | --- |
| Hive Metastore | 표, 열, 타입, 폴더, 날짜별 파티션 | **없음.** 폴더 경로를 알아야 읽을 수 있음 |
| `docs/data` | 열의 뜻, 한 행의 뜻, 겹치지 않아야 할 열 | 실버는 초안 브랜치, 골드는 [초안](gold-dictionary.md) |
| `tmi_admin.data_assets` | 맡은 서비스, 개인정보 등급, 보존 기간, 볼 수 있는 역할 | 저장소의 SQL은 DB 표만 등록. **HDFS 표는 0개**이고, 등록을 확인하는 CI 검사도 아직 없음 |
| `tmi_admin.metric_definitions` | 지표의 계산식과 버전 | 표만 있고 채우는 SQL이 없음 |
| `tmi_admin.dq_checks` | 품질 규칙과 기준값 | `lake_daily`가 채움 |

## 2. Hive가 맡는 범위

**처음에는 Metastore만 켜고, 조회와 계산은 지금처럼 Spark가 합니다.** Hive의 조회 서버(HiveServer2)까지 켜면 계산 자리를 Spark 작업과 나눠 써야 하는데, 항상 켜 두는 작업과 배치가 이미 7,680MB 가운데 4,992MB를 씁니다.

| | 지금 | Hive를 붙인 뒤 |
| --- | --- | --- |
| 읽는 방법 | `parquet("/clean/searches/dt=2026-12-28")` | `SELECT … FROM clean.searches WHERE dt = '2026-12-28'` |
| 저장하는 방법 | Spark가 날짜 폴더를 통째로 바꿈 | 그대로. 저장이 끝나면 날짜를 등록 |
| 열과 뜻 확인 | 코드를 읽어야 함 | `DESCRIBE clean.searches` |

**버전은 Hive Metastore 3.1.3을 제안합니다.**

| 후보 | [Spark 3.5.8에서 연결](https://spark.apache.org/docs/3.5.8/sql-data-sources-hive-tables.html) | [Hive 지원](https://hive.apache.org/general/downloads/) |
| --- | --- | --- |
| 3.1.3 | 됨(3.0.0~3.1.3) | 2024년 10월에 끝남 |
| 4.2.x | 안 됨. Java 21도 필요 | 지금 지원되는 유일한 버전 |

보안 수정이 더 나오지 않으므로 내부망에서만 열고, Spark를 4.x로 올릴 때 함께 바꿉니다.

## 3. 데이터베이스와 표 이름

Hive의 데이터베이스는 지금 폴더와 [ERD 10.2](../design/erd.md#102-데이터-레이크-테이블-hdfs-parquet)의 이름을 그대로 씁니다. 폴더를 옮기지 않아도 됩니다.

| 데이터베이스 | 단계 | 폴더 | 읽을 수 있는 사람 | 보존 |
| --- | --- | --- | --- | --- |
| `raw` | Bronze | `/raw` | 작업 계정만. 글과 댓글의 본문이 있음 | 30일 |
| `clean` | Silver | `/clean` | 데이터 담당 | 180일 |
| `mart` | Gold | `/mart` | 데이터 담당, 분석가 | 365일 |
| `ai` | AI-ready | `/ai` (새로 만듦) | 데이터 담당, 모델 담당 | 자료마다 정함 |

| 번호 | 표 이름 규칙 | 예 |
| --- | --- | --- |
| N1 | 소문자 snake_case. 단계 이름을 표 이름에 다시 넣지 않음 | `clean.searches` (O), `clean.clean_searches` (X) |
| N2 | 실버는 일어난 일이나 대상의 복수형 | `post_views`, `reactions` |
| N3 | 골드에서 일 하나가 한 행이면 `fact_`, 대상을 설명하면 `dim_` | `fact_search`, `dim_post` |
| N4 | 골드에서 기간으로 묶었으면 끝에 기간 | `post_daily`, `ad_daily` |
| N5 | DB 표를 하루 한 번 복사한 브론즈는 `db_` | `raw.db_ad_clicks` |
| N6 | AI-ready는 푸는 문제의 이름. 버전은 표 이름이 아니라 폴더 `v=`에 | `ai.feed_ranking` |
| N7 | 임시와 시험 표는 네 데이터베이스에 만들지 않음 | |

## 4. 표를 만드는 규칙

```sql
CREATE EXTERNAL TABLE IF NOT EXISTS clean.searches (
    search_id     STRING    COMMENT '검색 번호. 겹치지 않음',
    occurred_at   TIMESTAMP COMMENT '검색한 시각(UTC)',
    user_id       BIGINT    COMMENT '검색한 회원. 비회원이면 NULL',
    result_count  INT       COMMENT '찾은 결과 수'
    -- 나머지 열은 줄였습니다
)
COMMENT '검색 한 번이 한 행'
PARTITIONED BY (dt DATE COMMENT '검색한 날(한국 시간)')
STORED AS PARQUET
LOCATION '/clean/searches'
TBLPROPERTIES ('external.table.purge' = 'false');
```

| 번호 | 규칙 | 이유 |
| --- | --- | --- |
| M1 | 모두 `EXTERNAL`로 만들고 `external.table.purge`를 켜지 않음 | 표를 지워도 HDFS의 파일은 남음 |
| M2 | 위치에 서버 이름이나 IP를 적지 않음 | 마스터가 바뀌어도 그대로 읽음 |
| M3 | 표와 모든 열에 `COMMENT`. 데이터 사전의 "뜻"과 같은 글 | `DESCRIBE`만으로 뜻을 앎 |
| M4 | 날짜 파티션은 `dt DATE`. `raw.events`만 `dt`, `event_type` 두 단계 | 지금 폴더 구조와 같음 |
| M5 | 열과 타입은 `lake.py`에서 만들어 냄. 손으로 따로 적지 않음 | 코드와 표가 어긋나지 않음 |
| M6 | `raw.events`의 `partition`과 `offset`은 백틱으로 감쌈 | Hive에서 특별하게 쓰는 단어 |
| M7 | Metastore와 조회하는 쪽의 시간대를 모두 UTC로 | 값이 UTC라서 한국 시간으로 읽으면 9시간 틀림 |

`raw`는 품질이 확인되지 않은 원본이라 화면과 지표에서 바로 읽지 않습니다.

## 5. 날짜 등록과 삭제

Spark가 폴더만 바꾸면 Hive는 새 날짜를 모릅니다. 저장하는 작업이 등록까지 맡습니다.

| 때 | 할 일 |
| --- | --- |
| 하루치 저장이 끝남 | `_SUCCESS`를 확인한 뒤 `ALTER TABLE … ADD IF NOT EXISTS PARTITION (dt='…')` |
| 같은 날을 다시 계산 | 폴더가 같으므로 새로 등록하지 않음 |
| 보존 기간이 지남 | 파티션을 먼저 지우고 폴더를 지움. 반대로 하면 없는 폴더를 읽음 |
| 과거 날짜를 한꺼번에 등록 | 처음 한 번만 `MSCK REPAIR TABLE …` |
| 등록에 실패 | 데이터는 그대로 두고 작업을 실패로 남김. 다시 실행하면 등록됨 |

## 6. 바꿀 때

| 바꾸는 것 | 방법 |
| --- | --- |
| 열 추가 | 맨 뒤에 NULL을 허용해 더함. 옛날 날짜는 NULL로 읽힘 |
| 열 이름이나 타입 변경 | 새 열을 만들고, 읽는 곳을 옮긴 뒤 옛 열을 없앰. 같은 이름의 뜻을 바꾸지 않음 |
| 한 행의 뜻이 바뀜 | 새 표를 만듦. 옛 표는 읽는 곳이 없어지면 없앰 |
| 지표 계산식 | `metric_definitions`에 새 버전 추가 |
| 이벤트 형식 | [이벤트 명세](../design/kafka-event-spec.md)에 따라 버전을 올린 뒤 실버를 고침 |

**새 표를 더하는 PR에는 네 가지가 함께 있어야 합니다.**

- [ ] 데이터 사전: 한 행의 뜻, 겹치지 않아야 할 열, 열마다 뜻
- [ ] 표 정의: `lake.py`와 거기서 나온 `CREATE TABLE`
- [ ] `data_assets` 등록: 맡은 서비스, 개인정보 등급, 보존 기간, 볼 수 있는 역할
- [ ] 품질 규칙: 번호 중복과 행 수 검사

| 개인정보 등급 | 뜻 | 예 | 둘 수 있는 곳 |
| --- | --- | --- | --- |
| `none` | 회원과 이어지지 않음 | `dim_date` | 모두 |
| `pseudonymous` | 회원 번호로 이어짐 | `clean.searches`, `mart.user_daily` | 실버, 골드, AI-ready |
| `identifiable` | 본문이나 연락처처럼 그 자체로 알아볼 수 있음 | `raw.events` | 브론즈만 |

## 7. 할 일 순서

| 순서 | 할 일 | 끝난 기준 |
| ---: | --- | --- |
| 1 | 초안 브랜치의 사전과 이 규칙을 팀이 확인 | [정할 것](#8-정할-것)에 답이 적힘 |
| 2 | `lake.py`에서 `CREATE TABLE`을 만들어 내는 스크립트 | 실버 13개와 골드 3개의 열이 코드와 같음 |
| 3 | 시험 환경에서 Metastore와 Spark 연결 | 아래 네 가지를 모두 확인 |
| 4 | 운영에 Metastore 설치 | Spark 배치가 켜기 전과 같은 결과를 냄 |
| 5 | `lake_daily`에 날짜 등록과 삭제 추가 | 새벽 배치 뒤 어제 날짜가 조회됨 |
| 6 | `data_assets`에 HDFS 표 등록, 빠지면 실패하는 CI 검사 | 등록하지 않은 표가 0개 |

3번에서 확인할 것:

- [ ] `occurred_at`이 Spark로 바로 읽은 값과 같음(9시간 차이 없음)
- [ ] `DECIMAL(5,4)`인 `max_visible_ratio`를 읽을 수 있음
- [ ] 하루치 행 수가 폴더를 바로 읽은 것과 같음
- [ ] 표를 지웠을 때 HDFS 파일이 남아 있음

## 8. 정할 것

| 번호 | 정할 것 | 제안 |
| --- | --- | --- |
| H1 | Hive 범위 | Metastore만 먼저. 조회 서버는 Spark 밖에서 SQL로 볼 사람이 생기면 |
| H2 | 버전 | 3.1.3 |
| H3 | Metastore가 쓸 DB | MariaDB에 전용 데이터베이스와 계정을 새로 만듦. 업무 데이터베이스와 섞지 않음 |
| H4 | Metastore를 켤 서버 | `gateway`. 작업을 보내는 곳과 같아 가깝지만, 꺼지면 함께 멈춤 |
| H5 | `clean.member_days`의 보존 | 회원 번호만 있는 표인데 **지우는 코드가 없어 계속 쌓임.** 다른 실버처럼 180일 |
| H6 | `data_assets.layer`의 값 | 설명에 `ai`를 더함 |
| H7 | `data_assets`의 개인정보 등급 | 지금은 대부분 `identifiable`이고 검토한 날짜가 비어 있음. 맡은 서비스가 다시 확인 |
| H8 | ERD의 광고 표 | [ERD 10.2](../design/erd.md#102-데이터-레이크-테이블-hdfs-parquet)의 `mart.ad_events`, `mart.ad_attribution`은 아직 만들지 않은 설계. `fact_ad_impression` 하나로 바꿀지 승인 필요 |
| H9 | 단계별 MinIO 버킷으로 옮길지 | [요청서 1](../planning/data-requests/01-feed-personalization.md#8-확인-방법과-정할-것)에서 정함. 옮기면 Hive의 위치만 바뀌고 표 이름은 그대로 |
