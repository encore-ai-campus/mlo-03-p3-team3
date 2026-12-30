# 한국어 게시물 검색 분석기 비교

[#460](https://github.com/encore-ai-campus/mlo-03-p3-team3/issues/460) · [합성 글과 실행 코드](../../tests/backend/tests/search/test_analyzers.py) · [검색 API 계약](api-spec-user.md#get-apisearch)

**결론은 현행 2-gram 유지다.** 조합 방식은 관련 문서 12건을 모두 후보로 찾았지만 DB의 현재 문구 확인을 통과한 문서는 2-gram과 같은 7건이다.

## 비교 방법

세 방식 모두 같은 합성 공개 글 12건을 색인한다. [현재 v2](../../infra/elasticsearch/mappings/posts-v2.json)의 샤드 1개, 복제본 0개, 최신순 정렬과 제목·본문별 `match_phrase` 조건을 유지한다.

- **2-gram**은 v2 매핑 그대로 두 글자씩 이동하며 공백과 기호를 보존한다.
- **Nori**는 제목과 본문에 `nori_tokenizer`의 `decompound_mode=discard`를 사용한다. `nori_part_of_speech`와 `lowercase`를 순서대로 적용한다.
- **조합**은 두 필드에 각각 `.ko` 하위 필드를 만든다. 기존 필드와 형태소 필드 중 한 곳에서 일치하면 후보로 삼는다.

[실제 검색 서비스](../../services/sns/backend/tmi_sns/modules/search/service.py)의 `posts` 최신순 첫 쪽을 호출한다. [ES 후보 조회](../../services/sns/backend/tmi_sns/modules/search/es_repository.py) 단계에서 차단한 작성자의 91번을 제외한다. ES에 여전히 공개 상태로 남아 있는 92번(숨김), 93번(삭제), 94번(제목 수정)은 현재 DB 상태와 문구를 확인한 뒤 제외해야 한다. 6번의 제목 ‘고양’과 본문 ‘양이 많다’를 이어 ‘고양이’로 찾을 수 없다.

| 유형 | 질의 | 원하는 글 번호 | 현행 연속 부분 일치 계약 |
| --- | --- | --- | --- |
| 복합어 | 자전거 도로 / 자전거도로 | 각각 1, 2 | 각각 2 / 1 |
| 띄어쓰기 | 주말 나들이 / 공원산책 | 1, 8 / 7 | 1 / 없음 |
| 조사 | 도서관에서 / 도서관 | 각각 3 | 없음 / 3 |
| 부분 일치 | 거도 / 고양이 | 1 / 5 | 1 / 5 |
| 영문 혼용 | TMI 카페 | 4 | 4 |
| 무관한 질의 | 빙하 | 없음 | 없음 |
| 한 글자 | 고 | 5, 6 | 5, 6 (SQL만 사용) |

## 격리 실측 결과

2026-12-30, `develop`의 `b32ae3e`를 기준으로 ES 8.17.10과 같은 버전의 Nori, OpenJDK 21, Python 3.12, 테스트용 SQLite로 실행한 뒤 격리한 MariaDB 10.11.18(`utf8mb4_unicode_ci`)에서 같은 실험을 반복했다. 두 번 모두 30개 질의·방식 조합에서 후보와 응답 ID가 일치했다. 한 글자를 제외한 10개 질의에서 원하는 (질의, 글 번호) 쌍은 12개다. 정밀도는 찾은 쌍 중 정답의 비율, 재현율은 정답 12쌍 중 찾은 비율이다. 무결과 수에는 ‘빙하’처럼 정답이 없는 질의도 포함한다.

| 방식 | 후보 정밀도 | 후보 재현율 | 후보 무결과 | 응답 정밀도 | 응답 재현율 | 응답 무결과 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 2-gram | 7/10 | 7/12 | 30% | 7/7 | 7/12 | 30% |
| Nori | 11/14 | 11/12 | 20% | 6/6 | 6/12 | 40% |
| 조합 | 12/15 | 12/12 | 10% | 7/7 | 7/12 | 30% |

| DB | 방식 | ES 요청 p95 | 검색 서비스 p95 | 기본 샤드 크기 | 12건 적재와 새로 고침 |
| --- | --- | ---: | ---: | ---: | ---: |
| SQLite | 2-gram | 175.08ms | 284.29ms | 7,794B | 407.62ms |
| SQLite | Nori | 76.44ms | 98.14ms | 7,490B | 109.51ms |
| SQLite | 조합 | 103.22ms | 122.32ms | 8,585B | 409.84ms |
| MariaDB | 2-gram | 84.50ms | 220.75ms | 7,794B | 137.86ms |
| MariaDB | Nori | 63.52ms | 113.30ms | 7,490B | 134.34ms |
| MariaDB | 조합 | 55.67ms | 221.48ms | 8,585B | 97.39ms |

질의별 예열 1회를 제외하고 방식별 실행 순서를 바꿔 가며 10회씩 순차 실행했다. ES 요청 시간은 HTTP 왕복, 서비스 시간은 DB 재검사와 결과 조립을 포함한 `service.search` 호출 시간이다. 각각 100개 측정값을 정렬한 95번째 값이다. 적재는 인덱스 생성 이후 `_bulk?refresh=true` 1회를 측정했다. 시험 노드 기동 직후의 초기화와 같은 호스트의 다른 검사 때문에 지연 편차가 크다. 이 수치로 운영 API 성능이나 처리량을 판단할 수 없다.

운영과 같은 ES 9.6.0은 이 실험 환경에 `/proc/self/coredump_filter`가 없어 시작되지 않았다. 별도로 9.6.0용 `analysis-nori`에 포함된 Lucene Nori 10.5.2와 같은 버전의 Lucene Core·Analysis Common으로 두 방식의 메모리 색인을 만들었다. 같은 합성 글에 제목·본문별 구문 검색과 작성자 제외를 적용한 결과, 10개 질의 모두 2-gram과 Nori 각각의 후보 ID가 위 ES 실측과 일치했다. 9.6.0 서버의 지연과 크기는 측정하지 않았다.

## 재현

운영망과 분리한 개인용 Linux 환경에서 새로 푼 ES 8.17.10(실측) 또는 9.6.0(재검증용)과 같은 버전의 `analysis-nori` 플러그인을 사용한다. 다음 설정은 인증을 끄므로 격리된 일회용 노드에만 적용한다. 기동 후 종료할 때는 해당 터미널에서 Ctrl+C를 누른다.

```bash
# 새로 푼 Elasticsearch 디렉터리에서 실행
bin/elasticsearch-plugin install --batch analysis-nori
ES_JAVA_OPTS="-Xms512m -Xmx512m -XX:ActiveProcessorCount=2" \
  bin/elasticsearch -Ecluster.name=tmi-lab-460 -Enetwork.host=127.0.0.1 \
  -Ehttp.port=19260 -Etransport.port=19360 -Ediscovery.type=single-node \
  -Expack.security.enabled=false -Expack.security.autoconfiguration.enabled=false \
  -Eingest.geoip.downloader.enabled=false -Expack.ml.enabled=false -Expack.watcher.enabled=false
```

다른 터미널의 저장소 루트에서 [백엔드 시험 환경](../development-guide.md#로컬-개발)을 활성화한다.

```bash
TMI_LAB_460=1 python -m pytest -s tests/backend/tests/search/test_analyzers.py
```

기본 CI는 로컬 SQL 기대값, 한 글자 분기, 매핑 보존과 접근 제한을 확인한다. 실측은 위 변수를 설정해야 실행된다. 도구는 환경에 설정한 운영 ES 주소와 키를 읽어 연결하지 않는다. 고정 루프백 주소, 전용 클러스터명, 단일 노드, Nori 설치, `tmi-posts` 부재를 확인한다. 실행마다 난수로 구분한 시험 인덱스 세 개만 만들고 종료 시 자신이 생성한 인덱스 이름으로 정리한다.

위 명령은 저장소의 일회용 SQLite를 사용한다. MariaDB 대조에는 별도 빈 인스턴스에 [설치 SQL](../../database/schema/install.sql)을 적용하고 시험 회원 2명을 등록한 뒤 1번 회원이 2번 회원을 차단하게 했다. 같은 코드의 `seed_documents(db, viewer, other)`로 합성 글을 적재하고 해당 세션, 1번 회원, 반환된 문서 묶음을 `sample`로 사용해 SQL 기대값과 실측 검사를 반복했다.

## 전환 판단과 복구

조합 방식은 합성 글에서 기본 샤드 크기가 약 10% 늘었고 MariaDB 검증 뒤 무결과율이 30%로 같았다. ‘도서관에서’로 3번을 찾거나 ‘공원산책’으로 7번을 찾는 후보가 늘어도 DB가 해당 문구를 연속해서 찾지 못하므로 응답에는 남지 않는다. 이 확인을 제거하면 수정 전 문구로 현재 글을 노출할 수 있다. Nori 단독 검색은 ‘거도’처럼 형태소 중간에 걸친 부분 일치를 놓친다.

다시 검토할 때는 아래 조건을 순서대로 확인한다.

1. 현재 버전의 글에서 형태소 일치를 재검사할 방법과 API의 일치 기준을 먼저 정한다. 기존 부분 일치와 한 글자 경로를 보존하고 차단·숨김·삭제·수정 전 글 노출이 0건이어야 한다.
2. 실제 운영 버전과 같은 격리 노드에서 같은 표본과 별도 검증 표본을 비교한다. 최종 응답의 정밀도를 유지하면서 재현율이 오르고 무결과율이 낮아져야 한다. [SR-P1](search-performance-requirements.md)의 단건 API p95 500ms, 기존·신규 색인을 함께 보관할 디스크 여유, 재색인 중 변경분 추격 시간을 확인한다.
3. 채택을 결정하면 새 물리 인덱스에 전체를 적재하고 변경분을 반영한다. 현재 글과의 ID·버전·상태 대조 후 읽기 별칭과 쿼리 버전을 맞춰 전환한다. 누락·노출 회귀나 지연이 있으면 v2의 변경분을 동기화하고 기존 쿼리와 읽기 별칭으로 되돌린 뒤 같은 표본을 다시 확인한다. 이번 실험은 별칭과 운영 설정을 변경하지 않는다.
