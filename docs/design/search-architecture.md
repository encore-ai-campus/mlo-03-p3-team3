# 검색에서 FastAPI, MariaDB, Elasticsearch의 관계

## 게시물이 검색되기까지

1. SNS의 [검색 API](api-spec-user.md#get-apisearch)는 [검색 서비스](../../services/sns/backend/tmi_sns/modules/search/service.py)의 `SEARCH_BACKEND` 설정에 따라 게시물 후보를 찾습니다. 기본값은 MariaDB입니다. `elasticsearch`를 선택하면 `scope=posts`와 `scope=all`의 게시물 후보를 [Elasticsearch](../../services/sns/backend/tmi_sns/modules/search/es_repository.py)에서 가져옵니다. 사용자와 태그는 MariaDB에서 찾습니다.
2. Elasticsearch 구성에서 API는 [읽기 별칭 `tmi-posts`](../../infra/elasticsearch/README.md)을 사용합니다. 후보가 있어도 현재 공개 상태와 차단 관계 등 MariaDB의 조회 조건을 통과한 글만 응답에 포함합니다.
3. 글을 작성하거나 변경하면 MariaDB의 Outbox에도 기록합니다. [발행 경계](../../data-pipelines/ingestion/kafka/README.md)에 따라 Python 또는 Debezium이 `tmi.posts.changed.v1`으로 전달합니다. [Logstash](../../infra/logstash/README.md)는 게시물 ID와 버전을 사용해 `tmi-posts-v2`에 변경을 반영합니다. 기존 `sync.py`를 함께 실행하지 마세요.

새 글이 검색되지 않으면 **DB의 공개 상태 → Outbox와 Kafka → Logstash → 색인과 별칭 → API 응답** 순서로 [색인 지연](../../infra/monitoring/SEARCH_PIPELINE.md)을 확인하세요. 글은 검색되지만 관리자 통계가 비어 있다면 [검색 행동 집계](../../data-pipelines/README.md#2-검색-품질과-콘텐츠-수요)와 [최신성](search-freshness.md)을 확인하세요.

## 2026년 12월 동기화 방식 검토 기록

12월 22일에는 세 서버의 역할과 새 글을 Elasticsearch(ES)에 반영하는 방법을 비교했습니다. 당시 선택한 방법 C(Outbox를 읽는 프로그램)를 [sync.py](../../data-pipelines/ingestion/elasticsearch/sync.py)로 구현했습니다. 아래의 시점과 실험 결과는 당시 환경을 기준으로 읽으세요.

> **2026-12-23:** ES는 ELK 구성으로 전환하기로 했습니다. `sync.py`는 운영에 설치하지 않습니다. 이 문서의 역할 구분과 4장의 이벤트·삭제·숨김 처리 규칙은 전환할 때 참고할 수 있습니다. 측정 결과는 [검색 엔진 비교](search-es-mariadb-comparison.md)에 있습니다.

> **2026-12-28:** 새 글은 이제 자동으로 검색에 나옵니다. 발행기가 Kafka로 보낸 변경을 [Logstash](../../infra/logstash/README.md)가 ES에 반영합니다(#245). 3장의 "안 나옴"과 4장의 비교는 2026-12-22 당시의 조사 기록입니다.

- 조사일: 2026-12-22, 운영 v0.9.0
- 관련: [#144](https://github.com/encore-ai-campus/mlo-03-p3-team3/issues/144), [ES 인덱스 문서](../../infra/elasticsearch/README.md), [검색 성능 기록](search-performance-requirements.md)

## 1. 역할

| 서버 | 역할 | 멈추면 |
|---|---|---|
| FastAPI | 검색어 정리, 권한·차단 확인, 두 저장소를 조합해 응답 | 서비스 전체 중단 |
| MariaDB | **원본.** 글, 회원, 차단, 공개 상태를 저장 | 서비스 전체 중단 |
| ES | **글을 빨리 찾기 위한 사본.** 검색어가 들어 있는 글 번호만 알려 줌 | 두 글자 이상 글 검색만 503 |

ES의 내용은 MariaDB에서 언제든 다시 만들 수 있습니다. 그래서 둘이 다르면 항상 MariaDB가 맞습니다.

## 2. 읽기: 검색할 때

```mermaid
sequenceDiagram
    participant U as 사용자
    participant F as FastAPI
    participant M as MariaDB
    participant E as ES
    U->>F: "고양이" 검색
    F->>M: 로그인·차단 목록 확인
    F->>E: 단어가 든 글 번호 요청
    E-->>F: 글 번호 (최대 101개)
    F->>M: 그 번호의 글이 지금도 공개·일치하는지 확인
    F->>M: 제목·본문·작성자·사진 읽기
    F-->>U: 결과
```

- ES는 번호만 찾고, 보여 줄 내용은 MariaDB에서 읽습니다. 삭제·숨김·차단된 글이 ES에 남아 있어도 화면에는 나오지 않습니다.
- 한 글자 검색, 회원·태그 검색은 ES를 쓰지 않습니다.

### 코드로 확인한 것

로컬에서 검색 한 번에 실행되는 DB 조회를 셌습니다(글 3건, ES는 모의 응답).

| 로그인 사용자의 글 검색 | MariaDB 검색 | ES 검색 |
|---|---|---|
| DB 조회 횟수 | 10번 | **10번 (같음)** |
| 글 전체를 훑는 조회 | 1번 | **없음** (받은 번호만 확인) |
| ES를 기다리는 동안 잡고 있는 DB 연결 | - | **1개** |

1. **ES는 가장 무거운 조회 하나를 가볍게 바꿉니다.** 나머지 조회는 남으므로 DB 부하가 0이 되지는 않습니다.
2. **ES가 느려지면 DB 연결도 묶입니다.** 백엔드 한 대의 DB 연결은 기본값인 최대 15개입니다. ES 응답이 1초로 늘면 로그인 검색은 초당 약 15건에서 연결이 바닥나고, 피드와 글쓰기까지 기다리게 됩니다(계산값. 2026-12-23 측정에서는 ES가 느려지지 않아 확인하지 못했습니다). 로그인하지 않은 검색은 해당하지 않습니다.

## 3. 쓰기: 글이 바뀔 때

```mermaid
flowchart LR
    A[글 작성·수정·삭제·숨김] --> F[FastAPI]
    F -->|한 트랜잭션| P[(posts)]
    F -->|한 트랜잭션| O[(event_outbox)]
    O -. "읽어 가는 프로그램 없음" .-> E[(ES)]
    B[일괄 색인 스크립트] -->|사람이 실행| E
    P --> B
```

새 글은 MariaDB에만 저장되고 ES에는 들어가지 않습니다. 2026-12-22에 운영에서 확인했습니다.

| 확인 | 결과 |
|---|---|
| ES의 마지막 글 번호 | 50599 |
| 50601번 글을 한 글자로 검색(MariaDB) | 나옴 |
| 같은 글을 두 글자로 검색(ES) | **안 나옴** |

| 글의 변화 | 지금 검색 결과 |
|---|---|
| 새 글 | **안 나옴** |
| 수정해서 새로 들어간 단어 | **안 나옴** |
| 숨겼다가 복구한 글 | 색인할 때 숨김이었다면 **안 나옴** |
| 수정해서 빠진 단어, 삭제, 숨김 | 안 나옴(정상). 단, 원문은 ES에 남음 |

### 권한

| 키 | 권한 | 확인 |
|---|---|---|
| 백엔드용 | 읽기만 | 운영에서 확인: `read` 가능, `index`·`delete`·`create_index`·`delete_index` 불가 |
| 색인용 | 쓰기, 매핑 조회, 새로 고침 | 저장소 문서에 정의됨. 실제 키는 확인하지 않음 |

백엔드 키가 새어 나가도 검색 데이터를 바꿀 수 없게 나눈 것으로, 유지하는 것이 좋습니다. 새 글이 안 나오는 것은 권한 문제가 아닙니다.

## 4. 새 글을 ES에 넣는 방법

FastAPI가 MariaDB와 ES에 각각 쓰면, 한쪽만 성공했을 때 둘이 어긋납니다. 이를 이중 쓰기 문제라고 하고, 보통 [Outbox 패턴](https://microservices.io/patterns/data/transactional-outbox.html)으로 풉니다. 변경 사실을 원본과 **같은 트랜잭션**에 적어 두고 다른 프로그램이 읽어 전달하는 방식이며, TMI는 `event_outbox`에 적는 부분까지 만들어져 있습니다.

| 방법 | 반영 시간 | 장점 | 문제 | 새로 필요한 것 |
|---|---|---|---|---|
| A. 일괄 색인을 주기적으로 실행 | 실행 간격 | 코드가 이미 있음 | 매번 약 3.6만 건을 다시 보냄. 삭제한 글의 원문이 남음 | 예약 실행, 쓰기 키 |
| B. FastAPI가 저장하면서 ES에도 씀 | 약 1초 | 흐름이 단순 | 한쪽만 성공하면 어긋남. 백엔드에 쓰기 권한을 줘야 함 | 백엔드 권한 변경 |
| **C. Outbox를 읽어 반영하는 작은 프로그램** | 수 초 | 빠뜨리지 않고 재시도 가능. 백엔드는 읽기 전용 유지 | 프로그램이 멈췄는지 살펴야 함 | 프로그램, 쓰기 키 |
| D. `posts.updated_at`을 주기적으로 조회 | 수 초~분 | [Elastic이 소개하는 방식](https://www.elastic.co/blog/how-to-keep-elasticsearch-synchronized-with-a-relational-database-using-logstash) | 좋아요·댓글에도 `updated_at`이 바뀌어 불필요한 작업이 많음. 인덱스가 없어 매번 전체를 훑음 | DB 인덱스, 쓰기 키 |
| E. Debezium + Kafka | 수 초 | 다른 데이터 작업에도 쓸 수 있음 | 지금 규모에 비해 서버와 운영 부담이 큼 | Kafka, Debezium |

### 결정: C와 하루 한 번 전체 대조

- 필요한 이벤트(`post.created`·`post.updated`·`post.deleted`, 숨김·복구의 `moderation.action_applied`)가 이미 쌓이고 있어 **백엔드와 DB 구조를 바꾸지 않아도 됩니다.**
- 처음 시작할 때와 하루 한 번 전체를 대조하면 놓친 글이 있어도 바로잡힙니다.
- 나중에 Kafka를 붙여도 읽는 곳만 바꾸면 됩니다.

구현이 지키는 것:

1. **이벤트는 글 번호를 아는 데만 쓰고 내용은 `posts`에서 다시 읽습니다.** 공개 글이면 덮어쓰고 아니면 ES에서 지웁니다. 같은 이벤트를 두 번 처리하거나 순서가 바뀌어도 마지막 상태로 맞춰집니다. Outbox는 [같은 메시지를 두 번 보낼 수 있어](https://microservices.io/patterns/data/transactional-outbox.html) 이 성질이 필요합니다.
2. `posts.version`으로 순서를 판단하지 않습니다. 삭제할 때는 올라가지 않습니다.
3. `published_at`은 앞으로 만들 Kafka 발행기(BE-EVT-02)가 쓸 값이므로 건드리지 않고, 읽은 위치를 따로 기억합니다.
4. 늦게 커밋된 이벤트를 놓치지 않도록 최근 몇 분은 겹쳐서 다시 읽습니다.
5. `moderation.action_applied`의 `target_id`는 글 번호가 아닐 수 있습니다. `moderation_actions`에서 대상 종류를 확인합니다.
6. **한 번에 하나만** 실행합니다.

### 나중에 Kafka를 쓰면

Kafka가 있어도 Outbox는 필요합니다. FastAPI가 MariaDB와 Kafka에 각각 쓰면 같은 이중 쓰기 문제가 생기기 때문입니다.

```mermaid
flowchart LR
    subgraph 지금
        O1[(event_outbox)] --> S1[sync.py] --> E1[(ES)]
    end
    subgraph Kafka 도입 뒤
        O2[(event_outbox)] --> P2[발행기 BE-EVT-02] --> K[[Kafka]]
        K --> S2[sync.py] --> E2[(ES)]
        K --> A2[통계]
        K --> D2[이상 탐지]
    end
```

- **ES 하나만 보면 더 간단해지지 않습니다.** 발행기와 Kafka가 늘어 살펴볼 곳이 많아집니다.
- **같은 이벤트를 쓰는 곳이 여럿이면 유리합니다.** 통계와 탐지가 DB를 각자 읽지 않고, 놓친 구간을 다시 읽을 수 있습니다.
- 바꿀 때는 `sync.py`의 `read_changes()`와 위치 저장만 Kafka용으로 바꿉니다. 글 번호를 메시지 키로 써야 같은 글의 순서가 유지됩니다. 내용은 그대로 `posts`에서 읽고, 하루 한 번 대조도 유지합니다.

ES는 새 문서를 [기본 1초마다](https://www.elastic.co/docs/reference/elasticsearch/rest-apis/refresh-parameter) 검색에 반영하므로 매번 새로 고침을 요청할 필요는 없습니다.

## 5. 부하 테스트와의 관계

- C는 검색 경로를 바꾸지 않습니다. **동기화 코드가 없어도 ES 검색 속도를 잴 수 있습니다.**
- ES는 MariaDB·FastAPI와 다른 PC에서 돕니다. MariaDB의 일이 다른 PC로 옮겨 가므로, DB만이 아니라 두 PC의 CPU를 함께 봐야 합니다.
- ES 응답이 늘 때 DB를 쓰는 다른 요청도 느려지는지 봅니다(2장의 연결 문제). 8:2 혼합 단계의 피드 응답시간으로 확인합니다.

## 6. 정할 것

- [x] 동기화 방법: C + 하루 한 번 전체 대조
- [ ] 실행할 서버와 색인용 키 관리
- [x] ES 반복 장애 시 10초간 요청을 차단하고 기본적으로 503을 반환합니다. [한도가 있는 첫 쪽 대체 조회](../../infra/elasticsearch/SEARCH_FAILOVER.md)는 기본적으로 꺼 둡니다.
- [ ] ES를 기다리는 동안 DB 연결을 놓을지. 부하 테스트 결과를 보고 정합니다.
