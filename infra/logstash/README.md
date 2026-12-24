# 게시물 검색 색인 파이프라인

[#245](https://github.com/encore-ai-campus/mlo-03-p3-team3/issues/245) · 게시물 변경을 Kafka에서 읽어 Elasticsearch의 `tmi-posts-v2`에 반영한다. SNS는 읽기 별칭 `tmi-posts`로 검색한다. 저장소에는 설정 예제와 테스트만 공개하며 실제 인증정보는 서버에서 관리한다.

```mermaid
flowchart LR
  DB[(MariaDB outbox)] --> P[Publisher #243]
  P --> K["208 Kafka<br/>tmi.posts.changed.v1"]
  K --> I["230 Logstash<br/>SASL_SSL + PLAIN"]
  I --> Q[Persistent Queue]
  Q --> F[post.rb]
  F -->|검증 실패| R[로컬 오류 메타데이터]
  F -->|검증 성공| O[ES Bulk]
  O -->|HTTPS| E[(231 ES tmi-posts-v2)]
  O -->|문서 400 / 404| D[로컬 DLQ]
  O -->|구버전 409| X[제외]
  B[230 Kibana] --> E
  A[FastAPI 게시물 검색] --> V[읽기 별칭 tmi-posts] --> E
  T[계약 예제 + stdin] -. 독립 시험 .-> F
  O -. 시험 대상 교체 .-> S[(격리 HTTPS ES)]
```

실선은 운영 경로다. 격리 시험에서는 합성 이벤트를 stdin 또는 로컬 Kafka에 넣고 별도 ES에 기록한다. [이벤트 명세 §6·8·10~12](../../docs/design/kafka-event-spec.md), [Kafka ACL](../kafka/README.md), [게시물 생산 코드](../../services/sns/backend/tmi_sns/modules/posts/events.py), [검색 쿼리](../elasticsearch/queries/posts-latest.json)를 함께 본다. 단일 게시물의 최신 상태만 보존하며 이력 저장소로 사용하지 않는다.

## LS01 · 설치 확인과 자원

230은 Kibana(HTTPS 5601)와 Logstash를 함께 실행하는 VM이다. 설치 확인은 아래와 같이 한다.

```bash
cat /etc/os-release
uname -r
nproc
free -m
df -hT /var/lib/logstash
apt-cache policy logstash
dpkg-query -W logstash kibana
systemctl show logstash kibana -p ActiveState -p MainPID -p MemoryCurrent
ss -lnt
/usr/share/logstash/jdk/bin/java -version
sudo -u logstash /usr/share/logstash/bin/logstash-plugin list --verbose |
  grep -E 'integration-kafka|output-(elasticsearch|file|stdout) |filter-(json|ruby|mutate) |codec-(json|plain) '
```

검증 기준은 Elastic 9.6.0, 번들 JDK 21.0.13, Kafka integration 12.2.2, Elasticsearch output 12.1.6, plain 3.1.0, JSON 3.1.1, JSON filter 3.2.1, mutate 3.6.0, Ruby 3.1.8, file 4.3.0, stdout 3.1.4다. 재설치나 추가 플러그인이 필요 없었다. 미설치 환경은 서명 검증된 Elastic 9.x APT에서 먼저 `apt-get -s install logstash=1:9.6.0-1`로 다른 패키지 변경 여부를 확인한다.

230은 4 vCPU, 메모리 7893 MiB 중 처음 약 6219 MiB 가용, Kibana 약 1.82 GiB, 루트 여유 4.8 GiB였다. 기존 힙 1 GiB 고정을 유지할 수 있다. 시험은 512 MiB로 실행했다. 운영 설정은 worker 1개, batch 최대 125건, 대기 50ms, PQ 1 GiB, DLQ 256 MiB다. 같은 파일시스템의 Kibana와 로그 증가량을 확인하고 여유 2 GiB 미만이면 운영 전환을 보류한다. 기존 9600 포트 사용 상태와 로그 디렉터리 쓰기 권한도 확인한다. 시험은 API를 끈다.

## LS02 · 인증과 매핑

231의 HTTPS 포트는 9200이다. 공개 CA가 이미 같은 지문이면 재사용한다. 신규 설치 시 231의 `/etc/elasticsearch/certs/http_ca.crt`와 208의 `/etc/kafka/acl/tls/ca.pem`에서 `openssl x509 -in 경로 -outform PEM`의 공개 부분만 호스트키를 확인한 SSH 채널로 전달한다. 송신 측과 230 양쪽의 SHA-256 지문을 비교한다. CA 개인 키와 브로커·노드 키는 이동하지 않는다.

```bash
es_ca=/etc/logstash/certs/elasticsearch-http-ca.crt
kafka_dir=/etc/logstash/certs/tmi-kafka
for cert in "$es_ca" "$kafka_dir/ca.crt"; do
  sudo -u logstash openssl x509 -in "$cert" -noout -fingerprint -sha256 -dates
done
set -o pipefail
sudo -u logstash openssl s_client -connect 192.168.0.231:9200 \
  -CAfile "$es_ca" -verify_ip 192.168.0.231 -verify_return_error </dev/null |
  openssl x509 -noout -ext subjectAltName -dates
sudo -u logstash python3 infra/logstash/scripts/inspect-es.py --cluster-state
```

SAN에 접속 IP가 있어야 한다. 마지막 명령은 보안 터미널에서 ES의 `tmi_logstash` 암호를 묻는다. 계정·역할, 버전, 인덱스별 상태와 유효 권한을 확인한다. 임시 인덱스 이름은 권한 조회에만 쓴다. 401이면 자격증명을, 403이면 해당 API의 권한을 확인한다.

2026-12-24 검증에서 230의 기존 Keystore로 231에 Basic 인증이 성공했다. 실제 Logstash 출력 플러그인으로도 빈 입력을 연결해 버전 9.6.0을 확인했다. 전환 전에는 두 인덱스가 모두 green이고 별칭이 없었다. 전환 후에는 v2에만 읽기 별칭을 연결했다. v1과 v2의 설정과 매핑은 기본값을 포함해 저장소 정의와 일치했다.

| 전용 계정의 권한 범위 | 확인 결과 |
|---|---|
| 클러스터 | `monitor` |
| tmi-posts-v1 | `create`, `delete`, `read` |
| tmi-posts-v2 | `create`, `read` |
| 격리 시험용 이름 | 공유 클러스터에서 인덱스 생성 및 삭제 권한 없음 |

일반 설정·매핑·별칭 API는 `view_index_metadata`가 없어 403을 반환한다. 이 권한이 있으면 옵션 없이 실행한다. `--cluster-state`는 [클러스터 상태 API](https://www.elastic.co/docs/api/doc/elasticsearch/operation/operation-cluster-state)의 `monitor` 권한으로 두 인덱스의 메타데이터만 한 번 조회한다. 내부 표현이 달라질 수 있으므로 반복 모니터링에 사용하지 않는다.

[Bulk API](https://www.elastic.co/docs/api/doc/elasticsearch/operation/operation-bulk)의 `index` 작업은 `create` 권한으로 가능하다. `create_doc`만 부여하면 기존 ID를 교체할 수 없다. 파이프라인은 삭제도 상태 문서로 교체하므로 v2에 물리 삭제 권한을 요구하지 않는다. 위 점검 스크립트는 인덱스에 쓰지 않는다.

저장소 [v1](../elasticsearch/mappings/posts-v1.json)의 `dynamic: strict`를 [v2](../elasticsearch/mappings/posts-v2.json)에서 `false`로 바꿨다. 두 ID는 unsigned_long, status는 keyword, created_at은 date, title과 content는 positions 및 norms 비활성 설정의 text다. tmi_bigram은 lowercase와 고정 2-gram, 빈 token_chars로 공백·기호를 보존한다. 한 글자 단독 매치는 보장하지 않는다. 단일 노드 후보는 primary 1, replica 0, refresh 1s다. `dynamic: false`만으로는 불필요한 필드가 _source에서 빠지지 않으므로 필터에서 새 문서를 만든다. 공유 인덱스 생성·수정 명령은 포함하지 않았다.

## LS03 · Kafka TLS 및 읽기 전용 확인

```bash
sudo -u logstash openssl s_client -connect 192.168.0.208:9093 \
  -CAfile "$kafka_dir/ca.crt" -verify_ip 192.168.0.208 -verify_return_error </dev/null |
  openssl x509 -noout -ext subjectAltName -dates
sudo -u logstash /usr/share/logstash/jdk/bin/keytool -list -storetype PKCS12 \
  -keystore "$kafka_dir/kafka.p12" -storepass:file "$kafka_dir/trust.pass"
```

신규 Truststore를 만드는 경우에만 다음 절차를 사용한다. 기존 디렉터리가 있으면 중단한다. 현재 230에는 이미 구성했다. 공개 CA를 안전하게 전달한 위치를 `CA_SOURCE`로 지정한다.

```bash
sudo bash -s -- "$CA_SOURCE" <<'SETUP'
set -eu
umask 077
d=/etc/logstash/certs/tmi-kafka
test ! -e "$d"
install -d -m 0750 -o root -g logstash "$d"
install -m 0640 -o root -g logstash "$1" "$d/ca.crt"
openssl rand -hex 24 > "$d/trust.pass"
/usr/share/logstash/jdk/bin/keytool -importcert -noprompt -alias tmi-kafka-ca \
  -file "$d/ca.crt" -storetype PKCS12 -keystore "$d/kafka.p12" \
  -storepass:file "$d/trust.pass"
chgrp logstash "$d/trust.pass" "$d/kafka.p12"
chmod 0640 "$d/trust.pass" "$d/kafka.p12"
SETUP
```

`tests/Metadata.java`는 번들 Kafka Admin API만 사용한다. `CLIENT_PROPERTIES`에는 208의 전용 클라이언트 설정에서 `sasl.jaas.config` 항목만 보안 경로로 전달한 0600 임시 파일 경로를 지정한다. 사용자명은 `tmi_logstash`다. 임시 파일은 검증 직후 정리한다. 아래 명령은 logstash 계정으로 실행한다.

```bash
LS_HOME=/usr/share/logstash
jar=$(find "$LS_HOME/vendor" -name 'kafka-clients-*.jar' | head -1)
"$LS_HOME/jdk/bin/java" -cp "$jar:$LS_HOME/logstash-core/lib/jars/slf4j-api-1.7.36.jar" \
  infra/logstash/tests/Metadata.java "$CLIENT_PROPERTIES"
```

예상값은 파티션 0~5, 리더 1, replicas 및 ISR 각 1이다. `offset entries=0`은 커밋 이력이 없다는 뜻이다. 파티션별 위치 0과 구별한다. 클라이언트의 READ ACL로 메타데이터 조회가 가능하다. `kafka-topics.sh --describe`는 구성 조회 권한까지 요구할 수 있다. 운영자에게 보존 기간 604800000ms를 확인하고 ACL은 확장하지 않는다.

## 구성 파일과 비밀 관리

`.env.example`은 비밀값이 없는 설정 목록이다. Logstash가 이 파일을 자동으로 읽지 않으므로 전환 시 서비스 환경에 주입한다.

| 항목 | 의미 |
|---|---|
| TMI_ES_URL, TMI_ES_CA | 231 HTTPS 주소와 공개 CA |
| TMI_KAFKA_TRUSTSTORE | 208 CA를 담은 PKCS12 경로 |
| TMI_FILTER_PATH | 검증한 post.rb 절대 경로 |
| TMI_FAILURE_FILE | logstash 전용 0700 디렉터리의 0600 JSON Lines 파일 |
| TMI_KAFKA_JAAS | Kafka PlainLoginModule의 전체 JAAS 문자열. 끝 구분자 포함 |
| TMI_KAFKA_TRUSTSTORE_PASSWORD | PKCS12 암호 |
| TMI_ES_PASSWORD | ES 쓰기 전용 계정 암호. Kafka 암호와 따로 관리 |

[Logstash Keystore](https://www.elastic.co/docs/reference/logstash/keystore)에 마지막 세 값을 넣는다. 아래는 **별도 신규 설정 디렉터리**에서의 준비 예시다. 서비스 계정의 보안 셸에서 실행한다. `SETTINGS`에 전용 설정 사본을 준비하고 기존 저장소를 덮어쓰지 않는다. 운영 환경도 같은 `LOGSTASH_KEYSTORE_PASS`를 보안 주입해야 한다. 실제 키를 명령행이나 Git에 넣지 않는다.

```bash
set -eu
umask 077
read -rsp 'Keystore password ' LOGSTASH_KEYSTORE_PASS
export LOGSTASH_KEYSTORE_PASS
ks=/usr/share/logstash/bin/logstash-keystore
test -n "$SETTINGS"
if [ ! -e "$SETTINGS/logstash.keystore" ]; then
  "$ks" --path.settings "$SETTINGS" create
fi
"$ks" --path.settings "$SETTINGS" list
"$ks" --path.settings "$SETTINGS" add TMI_ES_PASSWORD
"$ks" --path.settings "$SETTINGS" add TMI_KAFKA_JAAS
"$ks" --path.settings "$SETTINGS" add TMI_KAFKA_TRUSTSTORE_PASSWORD --stdin \
  < /etc/logstash/certs/tmi-kafka/trust.pass
unset LOGSTASH_KEYSTORE_PASS
```

230의 systemd 유닛은 `/etc/sysconfig/logstash`에서 `LOGSTASH_KEYSTORE_PASS`를 받는다. 일반 셸에서 직접 실행한 CLI에는 이 값이 자동으로 전달되지 않는다. 담당자는 기존 서비스와 같은 비밀 주입 경로를 사용해 `logstash-keystore list`로 키 이름만 확인한다. SSH 암호, ES 계정 암호, Keystore 암호는 별도 관리한다.

기존 Keystore의 무결성 오류가 나면 설정 경로와 소유자, 기존 비밀 주입 경로를 확인한다. 자동 재생성·비밀번호 재설정은 하지 않는다. 서비스 준비 시 `logstash.yml.example`, `pipelines.yml.example`, `log4j2.properties.example`의 확장자 `.example`을 제거한 사본을 전용 설정 경로에서 함께 검토한다. Log4j 예시는 예외와 메시지 본문을 숨긴다. 운영 디렉터리와 큐·로그는 전용 소유자와 umask 0077로 제한한다.

### 230 게시글 전용 실행 환경

2026-12-24에 [tmi-logstash-posts.service](../systemd/tmi-logstash-posts.service)를 설치해 실행하고 부팅 시 자동 시작을 활성화했다. 기본 `logstash.service`와 원본 Keystore는 유지했다.

| 경로 | 구성 |
|---|---|
| `/etc/logstash/tmi-posts/` | 파이프라인 설정 3개와 `post.rb`. 디렉터리 0750, 설정 파일 0640, 소유자 root:logstash |
| `/etc/logstash/tmi-posts/settings/` | 전용 Logstash·파이프라인·로그 설정, JVM 옵션 사본, 경로 4개를 담은 `posts.env` |
| `settings/logstash.keystore` | 기존 ES URL·암호를 복사하고 Kafka JAAS·Truststore 암호를 추가한 별도 파일. logstash 소유, 0600 |
| `/var/lib/logstash-posts/`, `/var/log/logstash-posts/` | 데이터·PQ·DLQ·거부·로그 디렉터리 0700. 거부 파일 `rejected/events.jsonl`은 0600 |

인증정보를 교체할 때는 게시글 전용 사본도 따로 갱신한다. Keystore를 여는 암호의 주입 경로는 두 서비스가 공유한다. 설정 검사만 실행해도 초기 큐 파일이 생긴다. 이벤트 수는 서비스가 멈춘 상태에서 `pqcheck`의 `elementCount`로 확인한다.

```bash
systemctl show tmi-logstash-posts -p LoadState -p ActiveState -p UnitFileState -p MainPID
sudo systemd-analyze verify /etc/systemd/system/tmi-logstash-posts.service
sudo -u logstash /usr/share/logstash/bin/pqcheck /var/lib/logstash-posts/queue/tmi-posts
```

## LS04 · 공통 변환과 오류 처리

`pipeline/10-kafka.conf`는 `tmi.posts.changed.v1`만 구독하도록 설계했다. 토픽 이름의 v1과 본문의 schema_version 2는 별개다. 그룹은 `tmi-es-posts`, 클라이언트는 `tmi-logstash-posts`, 스레드는 1개다. SASL_SSL과 PLAIN을 사용하고 HTTPS 방식으로 인증서 호스트명을 검증한다. `decorate_events=basic`에서 제공하는 문자열 키와 post_id가 일치해야 한다.

[JSON codec](https://www.elastic.co/docs/reference/logstash/plugins/plugins-codecs-json)은 최상위 배열을 나눌 수 있다. plain으로 메시지 경계를 유지하고 `20-filter.conf`에서 [Ruby 필터](https://www.elastic.co/docs/reference/logstash/plugins/plugins-filters-ruby) `post.rb`를 호출한다. 예외 내용과 원본이 로그에 섞이지 않도록 파싱 오류를 내부 코드로 바꾼다. 계약 외 필드, 이벤트와 상태 불일치, 유효하지 않은 UUID·양의 정수·UTC 밀리초 시각, 키 누락을 거부한다. 날짜는 [기존 직렬화](../../services/sns/backend/tmi_sns/common/schemas.py)와 동일한 `YYYY-MM-DDTHH:mm:ss.SSSZ`로 제한한다.

| event_type | 상태 | 최종 _source |
|---|---|---|
| post.created | active | 공통 4개 + title, content |
| post.updated | active | 공통 4개 + title, content |
| post.hidden | hidden | 공통 4개 |
| post.restored | active | 공통 4개 + title, content |
| post.deleted | deleted | 공통 4개 |
| post.captured | active, hidden, deleted | 상태별 위와 동일 |

공통 필드는 payload의 `post_id`, `author_id`, `status`, `created_at`이다. 비공개 입력에서 title·content는 null, tags는 빈 배열이어야 한다. 위반 시 원문을 남기지 않고 격리한다. 이때 이전 공개 문서가 남을 수 있으므로 숨김·삭제 누락을 우선 조사하고 검색 API의 DB 재검증을 유지한다.

| 원본 | 출력 위치 |
|---|---|
| aggregate_id | `[@metadata][id]` → ES _id |
| event_seq | `[@metadata][seq]` → 외부 버전 |
| event_id | `[@metadata][event_id]`. _source에서 제외 |
| payload의 나머지 필드, Kafka 메타데이터, 원본 message, 시스템 필드 | _source에서 제외 |

검증에 성공한 새 이벤트에만 `route=index`를 지정한다. `route=reject`이면 실패 시각, 고정 토픽명, 확인 가능한 파티션·오프셋, 유형, 코드만 파일로 남긴다. 원본을 가진 미분류 이벤트는 어느 출력에도 보내지 않는다. 거부 파일은 7일 이내 회전·삭제하고 권한을 정기 점검한다. 거부 파일의 회전 및 보존 설정은 별도로 점검한다.

## LS05 · 출력, 순서 및 복구

`90-elasticsearch.conf`는 HTTPS 전체 검증, index 동작과 `external_gte`를 사용한다. 데이터 스트림, 템플릿 관리, ILM은 끄고 물리 인덱스 `tmi-posts-v2`를 지정한다. [외부 버전](https://www.elastic.co/docs/api/doc/elasticsearch/operation/operation-index)은 이 파이프라인에서 1~9223372036854775807로 제한한다. 더 작은 번호는 409가 되고, 같은 번호는 다시 쓸 수 있다. 같은 seq가 다른 내용을 가리키면 덮어쓸 수 있으므로 Publisher가 동일 이벤트의 불변성을 보장해야 한다. 숨김·삭제도 index로 문서를 통째로 교체해 원문은 빼고 버전은 보존한다.

[Kafka input](https://www.elastic.co/docs/reference/logstash/plugins/plugins-inputs-kafka)의 `enable_auto_commit=false`에서는 레코드를 Logstash 메모리 큐나 PQ에 넣은 뒤 오프셋을 커밋한다. ES 저장 확인보다 빠르다. `earliest`는 유효한 커밋 위치가 없을 때만 적용된다. [PQ](https://www.elastic.co/docs/reference/logstash/persistent-queues)는 입력 원문을 담고 재시작 시 미확인 항목을 재처리한다. 체크포인트를 쓰기마다 남기는 설정은 디스크 비용을 높인다. 단일 VM 디스크 유실에는 별도 재적재 계획이 필요하다.

[Elasticsearch output](https://www.elastic.co/docs/reference/logstash/plugins/plugins-outputs-elasticsearch)은 연결·Bulk 요청 자체의 실패와 문서별 실패를 구분한다. 개별 400·404는 [DLQ](https://www.elastic.co/docs/reference/logstash/dead-letter-queues), 409는 경고 후 제외된다. DLQ에는 검증된 공개 본문과 오류 원인이 들어갈 수 있다. 운영 DLQ는 디렉터리 권한 0700, 최대 크기 256 MiB, 보존 기간 2일을 사용한다. 기간 만료와 용량 초과 전에 조치한다. 로그에 원문을 남기는 debug, rubydebug, 구성 덤프를 금지한다.

## 재현 순서

저장소 루트에서 실행한다. Python 3.12+, Logstash 9.6.0, OpenSSL이 필요하다. 기본 `LS_HOME`은 `/usr/share/logstash`다. 시험은 계정이 읽을 수 있는 저장소 사본에서 비특권 사용자로 실행한다. 테스트 경로·로그·PQ·DLQ는 매번 임시 생성한다. LS01~LS05 시험 입력은 한 줄에 문자열 키, 구분 문자 `|`, JSON 한 건이다. LS06 격리 시험은 로컬 Kafka를 사용한다.

```bash
infra/logstash/scripts/check-config.sh
infra/logstash/scripts/test-pipeline.sh filter
infra/logstash/scripts/test-pipeline.sh failures
```

- `PASS check`는 설정 예제와 플러그인 옵션, sprintf 필드 참조의 문법 통과를 뜻한다.
- `PASS examples=6 valid=9 rejected=45`는 [계약 예제](../../contracts/events/examples)와 경계값을 실제 Logstash에 통과시킨 결과다. 잘못된 배열, 키·ID·버전·시간·상태, 비공개 본문, 추가 필드를 포함한다.
- `PASS failures`는 루프백 모의 HTTPS 서버의 401, 문서별 400·404·409, 미수신 포트 및 응답 지연을 확인한 결과다. 테스트에서만 제한 시간을 2초로 줄인다. PQ 80 MiB로 시험 프로세스만 종료하고 같은 큐로 재시작해 입력 없이 10482가 복구되는지 본다. 공유 ES와 서비스는 중단하지 않는다.

### 실제 ES를 이용하는 격리 시험

Docker와 htpasswd가 있는 개발용 호스트에서 실행한다. 스크립트는 127.0.0.1의 임의 포트, 하루짜리 로컬 TLS 인증서와 무작위 전용 암호, `tmi-posts-test-ls05-*`에만 인덱스 권한이 있는 파일 사용자로 ES 9.6.0을 실행한다. 자격증명과 개인 키가 있는 임시 폴더를 공유하지 않는다.

```bash
infra/logstash/scripts/start-test-es.sh
# 출력한 ES_TEST_DIR 경로만 사용한다.
export ES_TEST_DIR=/tmp/tmi-es.XXXXXXXX
infra/logstash/scripts/test-pipeline.sh integration
```

시험 도구는 루프백 HTTPS, 전용 역할, 조회·쓰기·생성·삭제 권한을 확인한다. 각 시험마다 UUID 기반 이름으로 생성하고, 종료 시 UUID와 별칭을 다시 확인한 뒤 이번에 만든 인덱스 하나만 정확한 이름으로 지운다. 강제 중단한 경우에도 공유 ES에 정리 요청을 보내지 않는다.

| 입력 | 기대 결과 |
|---|---|
| 50605, 10481~10485 | 각 단계 _id와 버전 일치, 공개 6필드·비공개 4필드, 한 문서 |
| 삭제 뒤 10482, 10481, 10484 | 각 409, 삭제 문서와 ES 내부 seq_no 유지 |
| 10485 두 번 | 동일 문서, 동일 버전과 내용 |
| 별도 인덱스의 captured 10486 | 공개 상태. 삭제 시험과 독립 |
| 동시각 글과 다른 시각 글 | 최신순, 동시각 post_id 내림차순. 한글·영문 대소문자·기호와 phrase 조건 확인 |
| 잘못된 입력 45건 | 추가 색인 없이 거부 코드 일치 |
| 시험용 title 타입 long | 실제 ES 문서 오류 400과 DLQ의 document_parsing_exception 확인 |

### LS06 · 발행기와 로컬 Kafka 연동

위의 격리 ES가 실행 중인 **같은 개발 호스트**에서 정리 전에 실행한다. `ES_TEST_DIR`은 방금 출력된 디렉터리로 지정하고, Logstash를 별도 폴더에 풀었다면 그 경로를 `LS_HOME`으로 지정한다. [교차 서비스 테스트 환경](../../tests/backend/requirements.txt)의 기존 의존성을 사용한다.

```bash
docker pull apache/kafka:3.9.1
tests/backend/.venv/bin/python -B infra/logstash/tests/run.py isolated
```

[격리 시험](tests/isolated.py)은 메모리 SQLite에 합성 Outbox 행을 넣고 [발행기](../../data-pipelines/ingestion/kafka/publisher.py)의 `connect()`와 `publish_batch()`를 실행한다. 새 Kafka 컨테이너의 루프백 포트에서 6개 파티션과 전용 그룹 `tmi-ls06-test`를 쓴다. 시험용 입력 사본에서 접속 주소와 그룹을 바꾸고 로컬 Kafka에만 PLAINTEXT를 쓴다. ES는 HTTPS와 전용 역할, 임시 인덱스를 사용한다. 시험이 끝나면 생성한 Kafka 컨테이너와 임시 인덱스가 정리된다.

- 잘못된 키 1건이 격리된 뒤 측정을 시작한다. 작성·수정·숨김·복구·삭제마다 Outbox 커밋 직후부터 ES 검색과 문서 검증까지 5초 이내인지 확인한다.
- 별도 글의 `post.captured`를 넣고 삭제한 글의 원문이 비어 있는지, 새 글만 검색되는지, Kafka 그룹이 거부 1건을 포함해 7건을 커밋했는지 확인한다.
- 운영 MariaDB, 발행기 상시 실행·잠금, Kafka SASL_SSL과 ACL, 실제 SNS 검색 API의 지연은 운영 연동 시 따로 확인한다.

### 격리 ES 정리

230과 개발 호스트를 분리하면 검증된 SSH의 원격 루프백 포워딩으로만 연결한다. 230의 시험 계정 전용 0700 디렉터리에 `files/http.crt`, `password`만 안전하게 전달하고 `url`은 `https://127.0.0.1:할당포트`로 지정한다. 개인 키는 개발 호스트에 둔다. 시험 종료 시 포워딩과 전송한 시험용 사본을 정리한다.

개발 호스트에서 컨테이너 이름을 먼저 대조하고 아래처럼 해당 인스턴스만 제거한다. 정상 정리 후 `docker ps -a`에서 해당 이름이 사라져야 한다.

```bash
(
  set -eu
  cd "$ES_TEST_DIR"
  name=$(cat container)
  [[ "$name" =~ ^tmi-ls05-[0-9a-f]{16}$ ]]
  docker rm -fv "$name"
  rm -- files/http.crt files/http.key files/roles.yml files/users files/users_roles password url container
  rmdir files
)
rmdir "$ES_TEST_DIR"
```

## Kibana Dev Tools와 운영 확인

공유 231에서는 인가된 담당자가 읽기만 수행한다. 시험 인덱스는 별도 클러스터에만 존재하며 자동으로 정리된다. 읽기 별칭의 연결 대상과 문서 수를 확인하고, 공개 게시물의 ID·버전·정렬값을 조회한다.

```http
GET /_cluster/health
GET /tmi-posts-v1,tmi-posts-v2/_settings
GET /tmi-posts-v1,tmi-posts-v2/_mapping
GET /tmi-posts-v1,tmi-posts-v2/_alias
GET /tmi-posts/_count
GET /tmi-posts/_search
{
  "size": 10,
  "_source": false,
  "version": true,
  "sort": [{"created_at": "desc"}, {"post_id": "desc"}],
  "query": {"bool": {
    "filter": [{"term": {"status": "active"}}],
    "should": [
      {"match_phrase": {"title": {"query": "바다", "slop": 0}}},
      {"match_phrase": {"content": {"query": "바다", "slop": 0}}}
    ],
    "minimum_should_match": 1
  }}
}
```

### 장애 확인과 롤백

```bash
systemctl is-active tmi-logstash-posts logstash kibana
df -h /var/lib
sudo du -sh /var/lib/logstash-posts/{queue,dlq,rejected}
curl --fail --silent http://127.0.0.1:9600/_node/stats/pipelines/tmi-posts |
  python3 -c 'import json,sys; p=json.load(sys.stdin)["pipelines"]["tmi-posts"]; print(p["events"], p["queue"]["events_count"], [(o["id"], o.get("documents", {})) for o in p["plugins"]["outputs"]])'
```

실행 중인 전용 서비스의 통계 API는 로컬 9600 포트에서만 접근한다. 파이프라인 처리 건수와 ES 색인 성공 건수는 다를 수 있다. `posts_output`의 `documents`와 ES 버전 충돌 수, DLQ와 거부 파일을 함께 본다.

1. 입력 정체 시 Kafka 인증, 인증서 만료, 그룹 권한, 보존 기간과 남은 디스크를 확인한다. 큐가 차면 입력에 역압력이 걸린다. 장애가 7일을 넘기면 보존 범위와 #247 스냅샷을 대조한다.
2. ES 401·403이면 전용 계정과 권한을 담당자에게 확인한다. 연결 오류는 TLS와 인증을 복구한 뒤 기존 PQ를 그대로 사용한다. 409는 구버전 여부를 먼저 확인하고 최신 문서를 강제로 덮어쓰지 않는다.
3. 검증 거부는 토픽·파티션·오프셋과 코드로 원인을 추적한다. 매핑 오류는 수정 후 승인된 격리 환경에서 DLQ를 검토한다. 공개 상태와 최신 seq를 확인한 건만 별도 절차로 재처리한다. 운영 오프셋을 임의로 되돌리지 않는다.
4. 롤백 시 이전 설정과 PQ·DLQ를 보존한다. 운영 전환 뒤에는 승인된 변경 창에서 게시물 파이프라인만 중지하고 이전 버전과 호환되는 설정으로 복귀한다. 이전 인덱스로 검색을 돌리려면 먼저 변경분과 공개 상태를 대조하고 해당 인덱스의 읽기 권한을 확인한다. 두 SNS 서버의 환경 설정과 별칭 전환은 함께 계획한다.

### LS06 운영 연동 결과

2026-12-24 한국 시간 기준으로 확인했다. 아래 수치는 해당 시점의 기록이다.

| 대상 | 확인 결과 |
|---|---|
| Kafka | 게시물 토픽은 파티션 6개, 보존 7일이다. `tmi-es-posts`가 SASL_SSL로 구독한다. |
| Logstash | 전용 유닛은 active, enabled다. 15시 36분에 입력 18건, ES 성공 16건, 재시도 대상이 아닌 실패 2건, 큐 대기와 필터 거부 각 0건을 확인했다. ES에서 실패 2건은 버전 충돌로 집계됐다. |
| Elasticsearch | `tmi-posts`는 `tmi-posts-v2` 한 곳에 연결했고 `is_write_index=false`로 설정했다. 쓰기는 물리 인덱스로 보낸다. |
| SNS | 두 서버 모두 `SEARCH_BACKEND=elasticsearch`, `ELASTICSEARCH_POST_INDEX=tmi-posts`와 별칭 읽기 전용 키를 사용한다. 각 서버와 HAProxy 경유 검색에서 v2에만 있던 게시물을 확인했다. |

**최초 적재와 대조**

MariaDB 읽기 전용 스냅샷을 v2에 직접 적재한 뒤 변경 이벤트를 소비했다. 적재할 때 게시물별 마지막 변경 이벤트의 Outbox ID를 외부 버전으로 사용했고 이력이 없는 초기 행은 1로 시작했다. Outbox 보존 기간 이후의 재구축에는 이 기준을 그대로 적용하지 않는다. [#247](https://github.com/encore-ai-campus/mlo-03-p3-team3/issues/247)의 `*.captured` 발행과 MongoDB 최초 적재는 별도 작업이다.

15시 34분에 MariaDB와 v2에서 각각 35,787건(공개 35,781건, 삭제 6건)을 대조했다. ID 누락·중복, 색인 필드 및 외부 버전 불일치가 없었다. 삭제 문서에는 제목과 본문이 없었다. 기존 Python 동기화 프로그램과 Logstash가 같은 인덱스에 동시에 쓰지 않도록 한다.

**시험 범위와 후속 점검**

- 격리 환경에서 [발행기](../../data-pipelines/ingestion/kafka/README.md)의 Outbox 발행부터 ES 조회까지 작성·수정·숨김·복구·삭제를 각각 한 번씩 측정했다. 모두 5초 이내였고 삭제 후 구버전 재전송으로 문서가 되살아나지 않았다.
- 운영 Outbox에서 관측한 게시물 변경은 작성·수정·삭제였다. 운영에서 숨김·복구 및 API 요청부터 검색 반영까지의 지연은 따로 측정해야 한다.
- [#252](https://github.com/encore-ai-campus/mlo-03-p3-team3/issues/252)에서 미발행 수, 소비 지연, 큐 증가량, 실패 경보와 일일 자동 대조·복구를 다룬다. Kafka 격리 토픽만 집계하면 로컬 거부 파일과 ES DLQ를 놓친다.
