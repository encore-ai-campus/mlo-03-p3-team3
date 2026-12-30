# 회원·태그 검색 후보 색인 (#412, #413)

기본값은 `SEARCH_DIRECTORY_ENABLED=0`이다. 게시물 검색이 ES를 사용하고 별도 스위치도 켜진 경우에만 `GET /api/search`의 `users`, `tags`, `all`에서 [회원·태그 전용 매핑](mappings/directory-v1.json)을 조회한다. 게시물의 매핑과 색인 작업은 그대로 둔다.

## 일치와 노출 기준

| 문서 ID | ES 후보 | MariaDB 최종 확인 |
| --- | --- | --- |
| `user:<users.id>` | `kind=user`. 닉네임은 공백과 기호를 포함하는 소문자 2-gram과 `match_phrase`, 핸들은 소문자 키워드 접두 일치 | 현재 닉네임 부분 일치 또는 핸들 접두 일치, 탈퇴·양방향 차단 제외, 가입 시각·ID 내림차순 |
| `tag:<hashtags.id>` | `kind=tag`. 정규화된 `name`을 키워드로 저장해 접두 일치 | 반려 제외, 조회자가 볼 수 있는 공개 글만 집계, 글 수 내림차순·이름 오름차순 |

두 글자씩 겹치게 잘라 ‘길고양이’의 ‘고양’도 찾는다. 한 글자는 2-gram이 생기지 않아 SQL로 찾는다. 회원 검색어에 ASCII 인쇄 문자·완성형 한글 외 문자가 있으면 SQL을 쓴다. 닉네임에 그런 문자가 있으면 `check_collation=true`로 후보에 포함해 `utf8mb4_unicode_ci`의 악센트 등가 비교를 DB에 맡긴다. 태그는 `utf8mb4_bin`이며 `#` 제거 등 기존 정규화를 유지한다.

반려·승인, 숨김·삭제·복구, 차단에 따른 태그 수와 순위는 DB에서 매 요청에 반영한다. `pending`도 기존과 같이 공개 글이 있을 때만 나온다. ES는 문서 ID만 반환한다. 후보가 500건을 넘거나 중복·부분 응답·시간 초과 등이 있으면 해당 영역에 한해 기존 SQL을 쓴다. 제한된 일부 후보로 건수나 순서를 정하지 않는다. 통합 영역별 5건, 첫 쪽 100건 상한과 `counts_capped`, 회원 커서, 태그 상위 목록은 동일하다.

## 적재와 반영

[색인 도구](../../data-pipelines/ingestion/elasticsearch/directory_index.py)는 단일 물리 인덱스만 대상으로 한다. SNS 백엔드 의존성과 DB 읽기 권한, ES 쓰기 권한, 두 토픽의 Kafka 소비 권한이 필요하다. `DATABASE_URL`은 최신 커밋을 읽는 DB를 가리켜야 한다. ES·Kafka 연결 설정은 [SNS 환경 예시](../../services/sns/backend/.env.example)를 따른다.

1. 기존 발행기와 Debezium 전체 유형 라우팅 경계를 확인한다. #413 계약을 소비자가 수용하면 닉네임 발행을 켠다. 구버전 API가 남아 있는 동안에는 적재를 시작하지 않는다.
2. 새 번호로 인덱스를 만들고 이 번호 전용 소비자를 먼저 실행한다. 다른 터미널에서 같은 번호로 최초 적재한다. 재사용한 그룹의 기존 오프셋으로 새 인덱스를 시작하지 않는다.

```sh
python data-pipelines/ingestion/elasticsearch/directory_index.py create --index tmi-directory-v1
python data-pipelines/ingestion/elasticsearch/directory_index.py consume --index tmi-directory-v1
# 별도 터미널
python data-pipelines/ingestion/elasticsearch/directory_index.py backfill --index tmi-directory-v1
```

3. `tmi.ops.recorded.v1`의 `account.created`, `account.nickname_changed`, `account.withdrawn`은 회원 번호로 최신 상태를 읽는다. `tmi.posts.changed.v1`의 게시물 v2 이벤트는 태그 이름으로 DB에서 ID를 찾아 추가한다. 태그 이름은 고정이며 글에서 빠져도 다른 글이 쓸 수 있다.
4. 최초 적재는 없는 문서만 만든다(버전 1). 변경은 외부 버전 `event_seq + 1`만 사용한다. 더 높은 버전만 쓰며 초기 적재·중복·역순의 버전 충돌은 성공으로 처리한다. 탈퇴 문서는 `kind=withdrawn`만 남겨 과거 이벤트로 복원되지 않게 한다.
5. 소비자는 물리 인덱스 이름과 같은 그룹으로 보관 중인 첫 이벤트부터 읽는다. 색인 성공 후 오프셋을 기록한다. 실패하면 중지하며 원인을 해결한 후 같은 명령으로 재시작한다. 일부 문서만 반영된 경우에도 같은 메시지를 다시 처리한다.

## 전환과 복구

소비 지연이 사라지고 ES 새로 고침이 끝나면 같은 DB·검색어·조회자로 ID, 건수, 순서, 커서, 응답 시간을 비교한다. 가입·탈퇴·닉네임 변경·차단과 태그 생성·반려·숨김·복구도 대조한다. 검증한 물리 인덱스 하나에만 `tmi-directory` 읽기 별칭을 연결한다. 교체 시에는 이전 연결 해제와 새 연결을 한 번의 별칭 변경 요청으로 처리한다. 색인 도구는 별칭을 바꾸지 않는다.

승인된 전환 시 `SEARCH_BACKEND=elasticsearch` 환경에서 `SEARCH_DIRECTORY_ENABLED=1`로 API를 재기동한다. 반영 전 새 이름이나 새 태그는 일시적으로 빠질 수 있다. DB 최종 검증은 이미 탈퇴한 회원과 과거 닉네임 노출을 막는다. 소비 중단·지연, 결과 차이, 지연 시간 증가 시 즉시 `SEARCH_DIRECTORY_ENABLED=0`으로 복구한다. 발행도 끌 때는 조회를 먼저 복구한다. 발행 공백이나 토픽 보존 기간을 넘은 누락이 있으면 새 번호로 다시 적재한다.

## 격리 대조 결과

로컬 MariaDB 10.11.18과 Elasticsearch 8.17.10, 합성 회원 8명·태그 6개·글 3개를 사용했다. 같은 세션에서 `service.search`를 순차 호출했다. 한 차례 예열 뒤 DB 우선과 ES 우선 순서를 번갈아 세 차례 측정했다. HTTP·백그라운드 이벤트 기록은 시간에 포함하지 않았다.

| 범위 | 결과·건수·상한·커서 일치 | DB p50 / p95 (ms) | ES 경유 p50 / p95 (ms) |
| --- | --- | ---: | ---: |
| 회원 | 11/11 | 4.84 / 16.48 | 20.95 / 46.82 |
| 태그 | 7/7 | 1.86 / 7.05 | 16.18 / 34.72 |

- 회원 검색어는 `한`, `길고양`, `고양이`, `MEMBER2`, `tester1`, `빵%`, `_날`, `CafE`, `🔥녹`, `추운 겨울`, `없는말`이었다. 태그 검색어는 `커`, `커피`, `#커피`, `커피케`, `특%`, `abc_`, `없는말`이었다.
- #413과 함께 프로필 변경 후 Outbox 발행기 메시지를 소비 함수에 전달했다. 변경 전 읽은 행을 변경 이벤트 뒤에 적재해도 새 이름이 남았다. 연속 변경, 중복·역순 재생, 탈퇴 후 과거 이벤트 재생에서도 전체·회원 탭이 일치했다. 실제 Kafka·Debezium과 배포 대상 ES 버전은 별도 검증이 필요하다.
- 이 작은 표본에서는 ES 경유가 느렸다. 기본값을 유지하고 실제 전환 전에 대상 환경의 대표 데이터로 다시 판단한다.
