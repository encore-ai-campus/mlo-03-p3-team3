# TMI 게시물 검색 인덱스 v2와 읽기 별칭

## 검색 경로 확인

2026년 12월 24일부터 게시물 검색은 읽기 별칭 `tmi-posts`를 통해 [`tmi-posts-v2`](mappings/posts-v2.json)를 조회합니다. [Logstash](../logstash/README.md)는 Kafka의 `tmi.posts.changed.v1`을 읽어 물리 인덱스 `tmi-posts-v2`에 변경을 반영합니다.

1. SNS의 [검색 설정](../../services/sns/backend/tmi_sns/core/config.py)에서 `SEARCH_BACKEND=elasticsearch`와 `ELASTICSEARCH_POST_INDEX=tmi-posts`를 함께 확인하세요. 기본 백엔드는 MariaDB이며, 인덱스 설정의 기본값은 `tmi-posts-v1`입니다.
2. [색인 설정과 매핑](../logstash/README.md#ls02--인증과-매핑)에서 읽기 별칭의 대상과 [Logstash 출력](../logstash/pipeline/90-elasticsearch.conf)의 물리 인덱스가 일치하는지 확인하세요. v2는 `dynamic: false`를 사용합니다.
3. [게시물별 색인 진단](../monitoring/SEARCH_PIPELINE.md#index)에 따라 같은 글의 변경 순번과 검색 문서의 `_version`을 비교하세요. 숨김·삭제 이벤트는 원문을 제외한 상태 문서로 교체해 순번을 보존합니다. [재처리 전 확인 사항](../logstash/README.md#ls05--출력-순서-및-복구)에서 같은 순번의 덮어쓰기와 이전 순번의 충돌을 구분하세요.

## v2 일회성 읽기 전용 대조 (#144)

[대조 명령](../../data-pipelines/ingestion/elasticsearch/compare_posts.py)은 MariaDB의 읽기 전용 일관 스냅샷과 ES의 시점 고정 검색(PIT)을 차례로 엽니다. 두 저장소에 공통 트랜잭션이 없으므로 같은 기준 시점의 복제본이나 변경이 없고 색인 반영이 끝난 구간에서 실행합니다. 동시 변경 중의 결과를 같은 시점의 증거로 사용하지 않습니다.

SNS 백엔드 의존성을 설치하고 `DATABASE_URL`에는 `posts`와 `event_outbox` 조회 계정을, `ELASTICSEARCH_URL`·`ELASTICSEARCH_CA_CERT`·`ELASTICSEARCH_API_KEY`에는 물리 인덱스 `tmi-posts-v2`의 `read`·`view_index_metadata` 전용 설정을 사용합니다. 별칭만 읽을 수 있는 API 키로는 실행할 수 없습니다.

```sh
python data-pipelines/ingestion/elasticsearch/compare_posts.py
```

- `db`와 `es`는 상태별 건수입니다. 광고 반응용 `ad`는 ES에 없어야 합니다. [Logstash](../logstash/pipeline/post.rb) 기준으로 공개 글 6필드, 숨김·삭제 글 4필드와 외부 버전을 대조합니다. `errors`에는 상태별 누락(`missing_*`), 초과, 중복, ID 오류, 내용·버전 차이와 비공개 글의 제목·본문 필드 잔존(`private_text`)을 집계합니다. 같은 문서가 여러 항목에 해당할 수 있습니다. 생략된 건수는 0입니다.
- `queries`는 고양이, 커피, 서울, 테스트 순서입니다. 각 검색어로 비로그인 공개 글을 조회한 SQL과 ES 후보 수, 양쪽 중 한쪽에만 있는 ID 수(`difference`)를 기록합니다. API나 검색 이벤트 발행을 호출하지 않습니다.
- 외부 버전은 6종 게시물 변경 이벤트(v2)의 마지막 `event_outbox.id`입니다. 이력이 없으면 초기 버전 1인지 보존 기간이 지난 것인지 판단할 수 없어 `unknown_versions`에 셉니다.
- 종료 코드 0은 대조 완료·일치, 1은 불일치, 2는 미완료입니다. 버전 근거 부족, 4개 검색어 모두 DB 결과 없음, 매핑 오류, 시간 초과, 샤드 실패, 페이지 누락이나 PIT 오류는 미완료입니다. 전체 ID와 비교 메타데이터는 메모리에 두고 원문은 500건씩 읽습니다. PIT 해제 외에 데이터 삭제, 색인, 새로 고침, 별칭 변경, 자동 복구를 하지 않습니다.

<a id="tmi-게시물-검색-인덱스-v1"></a>

## 이전 구성 참고 자료

아래는 `tmi-posts-v1`의 일괄 색인, Python 동기화와 로컬 재현 절차입니다. v2에서는 Logstash가 변경분을 반영합니다. **v1 동기화 프로그램을 v2와 함께 실행하지 마세요.**

[#144](https://github.com/encore-ai-campus/mlo-03-p3-team3/issues/144) · [대량 색인 스크립트](../../data-pipelines/ingestion/elasticsearch/backfill.py) · [검색 코드](../../services/sns/backend/tmi_sns/modules/search/es_repository.py)

[인덱스 생성 본문](mappings/posts-v1.json) · [최신순 요청 예시](queries/posts-latest.json) · [합성 게시물 8건](examples/posts.ndjson)

검색어는 **제목 또는 본문 중 한 필드 안에서 연속으로** 일치해야 합니다. `고양이`로 `길고양이`와 `고양이카페`를 찾습니다. 별도로 입력한 태그, 댓글, 작성자 이름은 게시물 검색 대상에서 제외합니다. 본문에 직접 쓴 `#고양이`는 본문에 포함됩니다.

기본값은 MariaDB입니다. `SEARCH_BACKEND=elasticsearch`로 [검색 서비스](../../services/sns/backend/tmi_sns/modules/search/service.py)를 시작하면 [기존 API](../../docs/design/api-spec-user.md#get-apisearch)의 `scope=posts`와 `scope=all`에서 게시물 후보를 ES로 찾습니다. 사용자·태그 검색과 [태그별 글 조회](../../services/sns/frontend/src/views/feed/FeedView.vue)는 기존 경로를 유지합니다.

### 기존 게시물 색인 후 검색 켜기

이미 실행 중인 MariaDB와 Elasticsearch가 필요합니다. 아래는 저장소 루트에서 개인용 Elasticsearch에 접속하는 PowerShell 예시입니다. [백엔드 환경 변수 예시](../../services/sns/backend/.env.example)에 맞춰 원본 DB의 `DATABASE_URL`을 프로세스 환경에 먼저 설정합니다. Python이 환경 파일을 자동으로 읽지 않습니다.

```powershell
python -m pip install -r services/sns/backend/requirements.txt
$env:ELASTICSEARCH_URL = 'http://127.0.0.1:9200'
$env:ELASTICSEARCH_POST_INDEX = 'tmi-posts-v1'
python data-pipelines/ingestion/elasticsearch/backfill.py --create-index
if ($LASTEXITCODE) { throw '색인 실패' }
$env:SEARCH_BACKEND = 'elasticsearch'
cd services/sns/backend
python -m pip install -r requirements.txt
python -m uvicorn main:app --port 8000
```

브라우저에서 [고양이 검색](http://127.0.0.1:8000/api/search?scope=posts&q=%EA%B3%A0%EC%96%91%EC%9D%B4)을 열거나 실제 글에 들어 있는 단어로 바꿔 확인합니다. MariaDB로 되돌리려면 `SEARCH_BACKEND=mariadb`로 API를 다시 시작합니다.

- **최초 실행** 시 `--create-index`가 매핑을 포함해 새 인덱스를 만듭니다. 기존 인덱스에서는 이 옵션을 뺍니다. `--index`로 쓰기 대상을 지정할 수 있습니다. 생략하면 `ELASTICSEARCH_POST_INDEX`를 사용하며 기본값은 `tmi-posts-v1`입니다. 쓰기는 물리 인덱스 하나만 허용합니다.
- **재개**할 때 마지막 성공 ID가 12000이라면 `python data-pipelines/ingestion/elasticsearch/backfill.py --after-id 12000`을 실행합니다. 시작 시점의 최대 ID까지 공개 글을 ID 오름차순으로 읽습니다. 기본 500건씩 처리하며 `--batch-size`는 1~1000입니다. 일시적인 오류는 최대 두 번 재시도합니다. 개별 실패가 확인되면 실패한 문서만 다시 보냅니다. 성공한 묶음마다 마지막 ID를 출력하고 종료 전에 새로 고침을 요청합니다.
- **이 스크립트는 변경분을 이어서 반영하지 않습니다.** 계속 반영하려면 아래 [변경분 동기화](#변경분-동기화)를 실행합니다. 동기화가 켜져 있을 때는 이 스크립트를 함께 실행하지 않습니다. 읽어 둔 옛 내용으로 방금 고친 글을 덮어쓸 수 있습니다. 전체를 다시 실행하면 같은 ID의 공개 문서는 덮어씁니다. `--after-id`는 이전 ID의 수정이나 복원을 반영하지 않습니다. 숨김·삭제된 글은 API에서 걸러지지만 기존 색인에 원문이 남습니다. 원문이 남지 않아야 하면 새 인덱스에 전체를 적재하고 검증 후 읽기 대상을 전환해 이전 인덱스를 별도로 정리합니다. 스크립트는 삭제와 별칭 전환을 실행하지 않습니다.
- **인증**이 필요하면 HTTPS 주소와 `ELASTICSEARCH_API_KEY`에 인코딩된 키 값만 설정합니다. 사설 CA는 `ELASTICSEARCH_CA_CERT`에 인증서 파일 경로를 넣습니다. API에는 읽기 권한을, 적재 작업에는 매핑 조회·색인·새로 고침 및 필요 시 생성 권한을 따로 줍니다. API 요청 타임아웃은 `ELASTICSEARCH_TIMEOUT_SECONDS`로 설정하며 기본 2초입니다. 적재 작업은 30초를 사용합니다.
- **로컬 Compose**는 ES를 따로 실행하지 않습니다. 호스트에서 적재한 뒤 `infra/local/.env`에 백엔드 컨테이너가 접근할 수 있는 ES 주소와 인덱스, 검색 설정을 넣고 백엔드 컨테이너를 다시 만듭니다. Docker Desktop에서 호스트의 ES를 가리킬 때는 컨테이너 내부의 `127.0.0.1` 대신 `host.docker.internal`로 연결 가능한지 확인합니다.

### 변경분 동기화

[sync.py](../../data-pipelines/ingestion/elasticsearch/sync.py)는 `event_outbox`를 3초마다 읽어 바뀐 글만 ES에 반영합니다. 고른 이유와 다른 방법은 [검색 구조 문서](../../docs/design/search-architecture.md)에 있습니다.

```bash
python data-pipelines/ingestion/elasticsearch/sync.py --state state.json          # 계속 실행
python data-pipelines/ingestion/elasticsearch/sync.py --state state.json --once   # 한 번만 반영
```

- **처음 시작할 때와 하루에 한 번** 전체를 대조해 빠진 글을 넣고, 공개가 아닌데 남은 문서를 지웁니다. 인덱스는 `backfill.py --create-index`로 먼저 만들어 둡니다.
- **DB 권한**은 `posts`, `event_outbox`, `moderation_actions`의 `SELECT`만 있으면 됩니다. DB에는 쓰지 않습니다.
- **ES 키**는 인덱스에 `read`, `write`, `view_index_metadata`가 있는 색인용 키를 씁니다. 백엔드의 읽기 전용 키와 따로 둡니다.
- **하나만 실행됩니다.** 두 번째로 켠 쪽은 바로 끝납니다. DB 연결이 끊기면 스스로 끝나므로 [systemd 예시](../systemd/tmi-search-sync.service)처럼 자동으로 다시 시작하게 둡니다.
- **ES가 멈추면** 위치를 옮기지 않고 최대 60초 간격으로 다시 시도합니다. 멈춘 동안의 변경도 복구 뒤 반영됩니다.
- **동작 확인:** 상태 파일의 수정 시각이 1~2분 넘게 그대로면 멈춘 것입니다(전체 대조 중에는 끝날 때 갱신됩니다). ES가 거부한 글은 번호만 오류 로그에 남기고 건너뜁니다.

```mermaid
flowchart LR
    A["FastAPI 검색어 정규화"] -->|1자| B["기존 MariaDB 검색"]
    A -->|2~50자| C["ES 제목·본문 검색"]
    C --> D["MariaDB에서 후보 ID 일괄 검증"]
    B --> E["기존 정렬·응답·이벤트 처리"]
    D --> E
```

### 1. 인덱스와 문서

단일 노드 실험에서는 물리 인덱스 `tmi-posts-v1` 하나에 기본 샤드 1개, 복제본 0개를 둡니다. 노드 장애 시 대체본이 없습니다. `refresh_interval=1s`는 검색 반영 주기이고 이벤트 전달 지연까지 보장하지 않습니다. 실제 클러스터 규모와 복구 요구에 맞춰 운영 설정을 결정합니다.

[설치 SQL](../../database/schema/install.sql#L92)과 [Post 모델](../../services/sns/backend/tmi_sns/modules/posts/models.py#L22)을 기준으로 게시물 한 건을 문서 한 건으로 만듭니다. `_id`는 `posts.id`의 10진수 문자열입니다. 아래 여섯 필드를 모두 채우고 스칼라 값으로 보냅니다. `dynamic: strict`는 미정의 필드를 거절합니다. 누락, null, 잘못된 상태, ID 불일치는 색인하는 쪽에서 확인합니다.

| 필드 | 매핑 | 용도 |
| --- | --- | --- |
| `title` | `text` | 제목 부분 일치 |
| `content` | `text` | 본문 부분 일치 |
| `post_id` | `unsigned_long` | 원본 `id`와 동일한 숫자, 작성 시각 동점 정렬 |
| `author_id` | `unsigned_long` | 양방향 차단 필터 |
| `status` | `keyword` | `active`만 통과 |
| `created_at` | `date` | UTC 밀리초, 최신순 정렬 |

ID는 MariaDB의 `BIGINT UNSIGNED` 범위를 따릅니다. [기존 인기순 커서](../../services/sns/backend/tmi_sns/core/pagination.py)는 ID를 `2^63` 미만으로 제한하므로 이 범위를 넘기는 데이터는 연동 전에 호환성을 확인합니다.

### 2. 분석기 선택

[2-gram·Nori 격리 비교](../../docs/design/search-analyzers.md)에서 형태소 후보와 DB 재검사 뒤의 응답을 비교하고 v2를 유지한 근거를 확인하세요.

`tmi_bigram`은 색인과 검색에서 같은 분석기를 씁니다. 내장 [ngram 토크나이저](https://www.elastic.co/docs/reference/text-analysis/analysis-ngram-tokenizer)가 두 글자씩 한 칸 이동하고, `lowercase` 필터가 영문 대소문자를 정리합니다. `token_chars: []`로 공백, 기호, 이모지도 보존합니다. 형태소 분석과 관련도 정렬은 이번 범위에서 제외합니다. 별도 플러그인은 필요 없습니다.

| 입력 | 분석 결과 | 확인할 동작 |
| --- | --- | --- |
| `길고양이` | `길고`, `고양`, `양이` | 중간 단어도 검색 가능 |
| `카페` | `카페` | 두 글자 검색 가능 |
| `TMI` | `tm`, `mi` | `tmi`와 일치 |
| `100%` | `10`, `00`, `0%` | %를 문자로 처리 |
| `고` | 없음 | ES 호출 전에 SQL로 분기 |

- API에서 기존 `normalize_query()`로 NFKC 변환, 공백 정리, 소문자화 후 길이를 판단합니다. 빈 값과 50자 초과는 기존 422를 유지합니다. 한 글자는 SQL을 사용하므로 해당 요청의 DB 비용은 남습니다.
- 게시물은 DB에 저장된 제목·본문 그대로 색인합니다. 검색어용 길이 제한과 공백 축약을 글에 적용하지 않습니다. SQL용 이스케이프나 양쪽 `%`도 ES에 보내지 않습니다.
- 제목과 본문을 나누어 [match_phrase](https://www.elastic.co/docs/reference/query-languages/query-dsl/query-dsl-match-query-phrase)를 적용합니다. `slop: 0`과 위치 정보(`positions`)로 토큰 순서와 연속성을 검사합니다. `고양 사진과 양이`처럼 떨어진 두 토큰이나 제목 `고양`과 본문 `양이`가 합쳐져 매칭되는 일을 막습니다.
- `filter`에서 두 조건 중 하나 이상을 요구합니다. 최신순과 기존 인기순 모두 ES 점수를 쓰지 않으므로 `norms`를 끕니다.
- MariaDB `utf8mb4_unicode_ci`와 ES 소문자화의 문자 비교 규칙은 다릅니다. 전각 문자, 악센트, 조합형 한글, 연속 공백, 줄바꿈은 동일 데이터로 SQL과 결과 ID를 대조한 후 전환합니다.

### 3. FastAPI 연동 규칙

[예시 쿼리](queries/posts-latest.json)의 `고양이` 두 곳과 차단 ID `[15, 28]`은 아래 합성 데이터 전용입니다. 실제 요청은 JSON 객체로 구성하고 두 필드에 같은 정규화 검색어를 넣습니다. 차단 목록은 서버가 [blocked_user_ids()](../../services/sns/backend/tmi_sns/modules/social/service.py)로 구하고 비어 있으면 `must_not`을 생략합니다.

1. 일괄 적재 시 `active` 문서만 색인합니다. 이후 변경은 [변경분 동기화](#변경분-동기화)가 반영합니다.
2. ES는 `_source: false`로 원문 전송을 생략합니다. `hits.hits[]._id`를 정수로 바꾸고 [게시물 공개 조건](../../services/sns/backend/tmi_sns/modules/posts/service.py#L146)과 기존 제목·본문 조건을 **후보 ID에 한정해** MariaDB에서 일괄 재확인합니다. ES 순서를 복원합니다. 색인 지연 중 차단·숨김·삭제된 글이나 수정 전 검색어가 목록과 건수에 남지 않게 합니다. 새 글의 색인 누락은 별도 대조 및 재색인이 필요합니다.
3. 제외된 후보가 있으면 마지막으로 검사한 후보의 `sort` 값으로 다음 묶음을 가져옵니다. 최대 5회 조회 후에도 페이지나 건수를 확정할 수 없거나 시간 초과·샤드 실패가 발생하면 503을 반환합니다. 이때 무결과로 기록하지 않습니다.
4. 현재 응답 형식과 검색 이벤트를 유지합니다. 첫 쪽의 성공한 검색에만 `search.completed`를 한 번 기록합니다. SQL 대조 요청과 내부 보충 조회는 이벤트를 남기지 않습니다.

| 요청 | 처리 방식 |
| --- | --- |
| 전체 검색 | 게시물은 최신순 검증 결과 중 최대 5개를 `sections.posts`에 넣습니다. |
| 최신순 첫 쪽 | 최대 101건까지 확인합니다. 100건은 정확히 100, 101건부터 `counts.posts=100`과 `counts_capped=["posts"]`를 반환합니다. `track_total_hits: false`로 전체 건수 계산을 생략합니다. |
| 최신순 다음 쪽 | `limit + 1`건까지 확인합니다. 건수는 `null`입니다. 정렬은 작성일 내림차순, 같은 시각이면 ID 내림차순입니다. |
| 인기순 | 최신 일치 글을 최대 200개 확보합니다. 반응·팔로우·태그 등 기존 점수 계산은 FastAPI에 유지합니다. 이후 쪽은 기존 ID 목록 커서를 사용합니다. |

최신순 외부 커서는 **사용자에게 실제 반환한 마지막 글**을 기준으로 만듭니다. 예를 들어 101건을 확인하고 20건을 보여 줬다면 20번째 글의 시각과 ID를 인코딩합니다. 다음 요청에서 UTC 밀리초와 정수 ID로 복원해 [search_after](https://www.elastic.co/docs/reference/elasticsearch/rest-apis/paginate-search-results)에 넣습니다. 101번째 후보를 쓰면 81건이 누락됩니다.

### 4. 로컬에서 재현하기

아래는 HTTP로 접근하는 격리된 개인용 단일 노드에서 저장소 루트 기준으로 실행하는 PowerShell 예시입니다. 새 테스트 인덱스에 합성 데이터만 넣습니다. 운영 별칭과 연결하지 않습니다.

```powershell
$es = 'http://127.0.0.1:9200'
$index = 'tmi-posts-check-' + [guid]::NewGuid().ToString('N')
$base = "$es/$index"
$headers = @('-H', 'Content-Type: application/json')
curl.exe -fsS -X PUT $base @headers --data-binary '@infra/elasticsearch/mappings/posts-v1.json'
if ($LASTEXITCODE) { throw '인덱스 생성 실패' }

$body = @{ field = 'title'; text = '길고양이' } | ConvertTo-Json
$response = Invoke-WebRequest -UseBasicParsing -Method Post -Uri "$base/_analyze" -ContentType 'application/json' -Body ([Text.Encoding]::UTF8.GetBytes($body))
$tokens = [Text.Encoding]::UTF8.GetString($response.RawContentStream.ToArray()) | ConvertFrom-Json
if (($tokens.tokens.token -join ',') -ne '길고,고양,양이') { throw '분석 토큰 불일치' }
$tokens.tokens.token

$bulk = curl.exe -fsS "$base/_bulk?refresh=wait_for" -H 'Content-Type: application/x-ndjson' --data-binary '@infra/elasticsearch/examples/posts.ndjson' | ConvertFrom-Json
if ($LASTEXITCODE -or $bulk.errors -or $bulk.items.Count -ne 8) { throw '합성 데이터 색인 실패' }

$result = curl.exe -fsS "$base/_search" @headers --data-binary '@infra/elasticsearch/queries/posts-latest.json' | ConvertFrom-Json
if ($LASTEXITCODE -or ($result.hits.hits._id -join ',') -ne '102,101,108') { throw '검색 결과 불일치' }
$result.hits.hits | Select-Object _id, sort
```

예상 토큰은 `길고 → 고양 → 양이`입니다. ID는 `102 → 101 → 108` 순입니다. 102는 본문, 101과 108은 제목에 일치합니다. 103은 토큰이 떨어져 있고 104는 필드가 나뉘어 있습니다. 105는 차단된 작성자입니다. 106과 107은 상태 필터를 시험하기 위해 의도적으로 넣은 숨김·삭제 문서입니다.

| 예시 요청을 바꿔 볼 조건 | 예상 ID 순서 |
| --- | --- |
| 양쪽 검색어를 `카페`로 변경 | 102, 108 |
| 양쪽 검색어를 `100%`로 변경 | 101 |
| 양쪽 검색어를 `tmi 카페`로 변경 | 102 |
| 양쪽 검색어를 `서울_맛집`으로 변경 | 108 |
| 차단 조건 생략, 검색어 `고양이` | 105, 102, 101, 108 |
| 원래 요청에 `"search_after": [1797933600123, 102]` 추가 | 101, 108 |

### 5. 전환 전 확인

인덱스 생성 JSON은 별칭을 자동 등록하지 않습니다. 실제 데이터 적재와 변경분 반영, 공개 상태·건수·순서 대조가 끝나면 읽기 별칭 `tmi-posts`를 검증된 인덱스 하나에 연결합니다. 분석기를 바꿀 때는 새 버전으로 재색인한 후 [별칭을 한 번에 교체](https://www.elastic.co/docs/manage-data/data-store/aliases)합니다. 이전 인덱스에 변경분이 반영되지 않았다면 롤백 전에 동기화합니다.

[검색 성능 계획](../../docs/design/search-performance-plan.md)의 동일한 검색어·데이터로 SQL과 ES를 비교합니다. API 전체 p95, MariaDB CPU, 색인 크기, 색인 지연, 결과 ID 차이를 함께 봅니다. 일반 검색이 빨라져도 한 글자 검색과 후보 검증에 드는 DB 비용은 따로 측정합니다.
