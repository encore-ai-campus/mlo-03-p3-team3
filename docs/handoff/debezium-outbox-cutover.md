# 운영 런북: Debezium 전체 Outbox 발행 전환 (OutboxWire 1.1.0)

2026-12-29 · 대상: TMI DevOps · 관련 [이슈 #385](https://github.com/encore-ai-campus/mlo-03-p3-team3/issues/385)·[PR #390](https://github.com/encore-ai-campus/mlo-03-p3-team3/pull/390) · 설계: [infra/debezium/README.md](../../infra/debezium/README.md)

## 적용 범위

상태 변경 이벤트의 발행 주체를 전환할 때 Python 발행기와 Debezium이 같은 행을 두 번 보내지 않도록 경계 `B`를 정합니다. 행동 이벤트는 FastAPI에서 직접 발행합니다.

- **절차**에는 [변수 준비](#cutover-inputs), [사전 준비](#1-사전-준비서비스-영향-없음), [경계 계산](#5-커넥터가-따라잡았는지-확인하고-경계-b-정하기), [전환 후 검증](#9-전환-후-유형별-검증), [실패 단계별 복구](#10-되돌리기)가 포함됩니다. 쓰기를 차단하는 절차를 기준으로 설명합니다.
- **2026년 12월 29일 기록**에는 [전환 전 조사](#cutover-before)와 [실제 실행 결과](#14-실행-기록-2026-12-29)가 있습니다. 조사 때 발행 대상은 14건이었고 실제 Python 발행은 24건이었습니다. 당시에는 쓰기 차단 없이 전환했습니다.

다시 전환할 때는 대상 릴리스와 승인된 작업 범위를 먼저 확인하세요. 당시 서버 주소, 경계 번호, 미발행 건수, 백업 경로를 그대로 사용하지 마세요. 담당 서버와 발행 대상이 조사 결과와 다르면 명령의 입력값과 검증 대상을 다시 대조한 뒤 진행하세요.

## 0. 결정과 현재 상태

**결정(소유자 승인)**

- DB 상태 변경 이벤트(글·댓글·채팅·좋아요·북마크·팔로우·계정·차단·신고·관리 조치)는 Outbox → Debezium이 보냅니다.
- 행동 이벤트(조회·노출·동영상·검색·광고 노출/숨김/클릭)는 **FastAPI 직접 발행을 유지**합니다. 두 슬롯 모두 `ACTIVITY_OUTBOX_ENABLED=0`을 바꾸지 않습니다.
- 밀린 행은 A안: 새 Python 발행기를 `OUTBOX_CDC_MIN_ID=64144`, `OUTBOX_CDC_ALL_MIN_ID=B`로 켜서 한 번 보내고, 커넥터에 `all.minimum.id=B`를 넣습니다.
- `published_at`과 보관 정리: 같은 설정의 Python 발행기를 계속 켜 두어 **확인·정리 전용**으로 씁니다. B 이후 행은 보내지 않습니다.
- (2026-12-30) MongoDB 적재는 Python 컨슈머를 유지하고 Kafka Sink로 바꾸지 않습니다([ADR 0001](../adr/0001-keep-python-mongodb-consumers.md)).

<a id="cutover-inputs"></a>

### 전환에 사용할 변수

대상 환경의 값으로 바꿔 사용하세요.

```sh
export CONNECT_URL=http://127.0.0.1:8083          # Connect REST(내부 접속)
export CONNECT_UNIT=kafka-connect.service          # Connect systemd 유닛 이름
export PLUGIN_DIR=<plugin.path 안의 debezium-connector-mariadb 디렉터리>
export KAFKA_HOME=<Kafka 3.9.2 설치 경로>
export BOOTSTRAP=192.168.0.208:9093
export CDC_MIN=64144
export RELEASE_TAG=<이 변경이 들어간 main 릴리스 태그>
mysql_admin() { mariadb --defaults-extra-file=/root/.tmi-admin.cnf -N tmi "$@"; }  # 관리자 접속 설정 파일
```

- 출력에 이벤트 본문(payload)을 남기는 명령은 쓰지 않습니다. 아래 SQL과 Kafka 명령은 건수·헤더·키만 봅니다.
- 예상 소요: 사전 준비 30분, 쓰기 차단 창 10–15분.

## 1. 사전 준비(서비스 영향 없음)

### 1.1 릴리스 배포 확인

main 병합 후 Jenkins가 백엔드(active slot)와 data-pipelines 코드를 설치합니다. 발행기 서비스는 멈춘 상태로 남습니다(설치 스크립트는 켜져 있던 서비스만 다시 켭니다).

```sh
# 발행기 서버(.205): 새 코드인지, 아직 꺼져 있는지
grep -c OUTBOX_CDC_ALL_MIN_ID /opt/tmi/releases/current/services/sns/backend/tmi_sns/core/config.py   # 1 이상
grep -c CDC_ALL_TOPICS /opt/tmi/releases/current/data-pipelines/ingestion/kafka/publisher.py          # 1 이상
systemctl is-active tmi-outbox-publisher        # inactive
```

두 백엔드 슬롯의 환경 파일에서 행동 이벤트가 직접 발행인지 확인합니다. 값이 없거나 0이어야 합니다.

```sh
grep -H '^ACTIVITY_OUTBOX_ENABLED' <각 슬롯의 SNS 백엔드 환경 파일>   # 없음 또는 =0
```

### 1.2 토픽과 커넥터 상태 기록

```sh
"$KAFKA_HOME/bin/kafka-topics.sh" --bootstrap-server "$BOOTSTRAP" --describe \
  --topic tmi.posts.changed.v1
"$KAFKA_HOME/bin/kafka-topics.sh" --bootstrap-server "$BOOTSTRAP" --describe \
  --topic tmi.ops.recorded.v1
# 기대값: 6파티션 / 3파티션, ReplicationFactor 1, retention.ms=604800000

mkdir -p ~/cutover && cd ~/cutover
curl -fsS "$CONNECT_URL/connectors/tmi-outbox-cdc/config"  > config.before.json
curl -fsS "$CONNECT_URL/connectors/tmi-outbox-cdc/status"  > status.before.json
curl -fsS "$CONNECT_URL/connectors/tmi-outbox-cdc/offsets" > offsets.before.json
jq -r '.["transforms.outbox.minimum.id"], .["transforms.outbox.all.minimum.id"] // "없음"' config.before.json
# 기대값: 64144(또는 파일 참조), 없음
```

### 1.3 Outbox 잔량 기록

SQL 주석의 39건은 [전환 전 조사](#cutover-before)에서 확인한 미발행 행 수입니다. 실제 전환에서는 유형별 건수와 ID 범위를 다시 기록하세요.

```sql
-- 유형별 미발행(1.0절의 39건과 같은지)
SELECT event_type, schema_version, COUNT(*), MIN(id), MAX(id)
FROM event_outbox WHERE published_at IS NULL
GROUP BY event_type, schema_version ORDER BY MIN(id);
-- 64144 전의 미발행. 0이 아니면 발행기가 이 행도 보낸다. 진행 전에 소유자에게 알린다.
SELECT COUNT(*) FROM event_outbox WHERE id < 64144 AND published_at IS NULL;
```

### 1.4 JAR 1.1.0 준비

릴리스 태그에서 빌드하고 SHA-256을 대조합니다.

```sh
git clone --branch "$RELEASE_TAG" --depth 1 https://github.com/encore-ai-campus/mlo-03-p3-team3.git tmi-src
docker run --rm -v "$PWD/tmi-src/infra/debezium":/src -w /src maven:3.9-eclipse-temurin-17 \
  mvn -B -ntp clean package
sha256sum tmi-src/infra/debezium/target/outbox-wire-1.1.0.jar
# 63f79772dad9711d6ca6d9a660082198da22ee9bedd4139b2ebe508d76395755
(cd tmi-src/infra/debezium/target && sha256sum outbox-wire-1.1.0.jar > outbox-wire-1.1.0.jar.sha256)
```

JAR과 `.sha256` 파일을 Connect 호스트의 설치 대기 디렉터리로 옮기고 `sha256sum -c outbox-wire-1.1.0.jar.sha256`이 `OK`인지 확인합니다.

## 2. JAR 1.1.0 설치와 Connect 재시작(쓰기 차단 없음)

커넥터 설정은 바꾸지 않습니다. `all.minimum.id`가 없으므로 1.1.0도 1.0.0과 같은 범위만 보냅니다.

```sh
sudo cp -a "$PLUGIN_DIR" ~/cutover/plugin-backup
sudo mv "$PLUGIN_DIR/outbox-wire-1.0.0.jar" ~/cutover/          # plugin.path 밖으로
sudo install -m 0644 -o root -g root outbox-wire-1.1.0.jar "$PLUGIN_DIR/"
find "$(dirname "$PLUGIN_DIR")" -name 'outbox-wire-*.jar'       # 1.1.0 하나만
sudo systemctl restart "$CONNECT_UNIT"
```

확인:

```sh
curl -fsS "$CONNECT_URL/connector-plugins?connectorsOnly=false" | jq -r '.[].class' | grep -x tmi.OutboxWire
curl -fsS "$CONNECT_URL/connectors/tmi-outbox-cdc/status" | jq -r '.connector.state, .tasks[].state'
# RUNNING RUNNING. FAILED면 10.1로 되돌린다.
journalctl -u "$CONNECT_UNIT" --since -5min | grep -E 'ERROR|OutboxWire' | head
```

이후 몇 분 동안 댓글·채팅·좋아요가 평소처럼 들어오는지 토픽 끝 위치로 봅니다.

```sh
"$KAFKA_HOME/bin/kafka-get-offsets.sh" --bootstrap-server "$BOOTSTRAP" \
  --topic 'tmi\.(comments|chat|activity)\.(changed|recorded)\.v1'
```

## 3. 쓰기 차단 창 시작(HAProxy 503)

`/api`의 POST·PUT·PATCH·DELETE와 WebSocket 업그레이드만 503(`Retry-After: 120`)으로 막습니다. 화면과 GET API는 열어 둡니다. 운영 결정에 따라 행동 이벤트는 Outbox를 쓰지 않으므로 검색·피드 GET은 Outbox에 쓰지 않습니다. 창 동안 로그인·글쓰기·댓글·채팅·행동 수집(`POST /api/events`)이 503을 받습니다. 행동 수집은 화면이 모아 두었다가 다시 보냅니다.

`/etc/haproxy/haproxy.cfg`를 백업하고 `frontend webserver`의 `acl is_api` 두 줄 **바로 아래**, 첫 `use_backend` 앞에 넣습니다.

```haproxy
    # TMI CDC 전환 창(런북 3단계). 8단계에서 지운다.
    acl tmi_cutover_write method POST PUT PATCH DELETE
    acl tmi_cutover_ws hdr(upgrade) -i websocket
    http-request return status 503 content-type application/json hdr Retry-After 120 string "{\"detail\":\"maintenance\"}" if is_api tmi_cutover_write || is_api tmi_cutover_ws
```

```sh
sudo cp -a /etc/haproxy/haproxy.cfg ~/cutover/haproxy.cfg.before
sudo haproxy -c -f /etc/haproxy/haproxy.cfg
# reload는 이미 열린 채팅 WebSocket을 이전 프로세스에 남긴다. 창에서는 restart로 모두 끊는다.
sudo systemctl restart haproxy
curl -s -o /dev/null -w '%{http_code}\n' -X POST "https://<SNS 도메인>/api/posts"   # 503
curl -s -o /dev/null -w '%{http_code}\n' "https://<SNS 도메인>/api/health"           # 200
```

규칙 문법과 동작(POST·PATCH·DELETE·WebSocket 503, GET 200, `Retry-After: 120`)은 HAProxy 2.8에서 확인했습니다.

## 4. 쓰기가 멈췄는지 확인

```sql
SELECT MAX(id) FROM event_outbox;                     -- 60초 간격으로 두 번 같아야 한다
SELECT COUNT(*) FROM information_schema.INNODB_TRX;   -- 0(관리 세션 제외)
```

## 5. 커넥터가 따라잡았는지 확인하고 경계 B 정하기

```sql
SHOW MASTER STATUS;   -- File, Position 기록
```

```sh
sleep 20   # heartbeat(10초)와 오프셋 기록(offset.flush.interval.ms)을 기다린다
curl -fsS "$CONNECT_URL/connectors/tmi-outbox-cdc/offsets" | jq '.offsets[].offset | {file, pos}'
# file이 같고 pos가 위 Position 이상이면 따라잡은 것이다. 아니면 기다린다.
```

```sql
SELECT AUTO_INCREMENT FROM information_schema.TABLES
WHERE TABLE_SCHEMA = 'tmi' AND TABLE_NAME = 'event_outbox';   -- 이 값이 B
```

`export B=<값>`. B는 `MAX(id)+1` 이상이어야 합니다(AUTO_INCREMENT는 롤백된 번호를 건너뛸 수 있습니다).

## 6. 커넥터 설정에 `all.minimum.id=B` 추가

B는 비밀이 아니므로 값을 직접 넣습니다. 기존 키(파일 참조 포함)는 그대로 둡니다.

```sh
jq --arg b "$B" '. + {"transforms.outbox.all.minimum.id": $b}' ~/cutover/config.before.json \
  > ~/cutover/config.after.json
diff <(jq -S . ~/cutover/config.before.json) <(jq -S . ~/cutover/config.after.json)   # 한 줄만 추가
curl --fail-with-body -sS -X PUT -H 'Content-Type: application/json' \
  --data-binary @"$HOME/cutover/config.after.json" "$CONNECT_URL/connectors/tmi-outbox-cdc/config"
curl -fsS "$CONNECT_URL/connectors/tmi-outbox-cdc/status" | jq -r '.connector.state, .tasks[].state'   # RUNNING
curl -fsS "$CONNECT_URL/connectors/tmi-outbox-cdc/config" | jq -r '.["transforms.outbox.all.minimum.id"]'  # B
```

`config.before.json`이 1.2 이후 바뀌지 않았는지(누가 설정을 고치지 않았는지) PUT 전에 `GET .../config`로 다시 비교합니다. 설정 PUT은 태스크를 다시 시작합니다. 쓰기가 막혀 있어 새 행은 없습니다. 마지막 오프셋 뒤의 이전 행이 다시 나갈 수는 있습니다(같은 `event_id`·`event_seq`, 받는 쪽이 거릅니다).

## 7. 확인 전용 Python 발행기 시작(밀린 14건 발행 포함)

`/etc/tmi/outbox-publisher.env`(`root:tmi-ingest`, `640`)에서 아래 두 값만 바꿉니다. `DATABASE_URL`, `KAFKA_*`는 그대로 둡니다.

```dotenv
OUTBOX_CDC_MIN_ID=64144
OUTBOX_CDC_ALL_MIN_ID=<B>
```

이 설정에서 발행기는:

- `id < B`이고 지정 유형이 아닌 미발행 행(14건)만 번호순으로 보냅니다. 기준값을 만드는 코드 자체라 바이트가 같습니다.
- `id >= 64144`의 지정 유형(25건)과 `id >= B`의 모든 행은 보내지 않습니다.
- 확인 그룹 `tmi-outbox-cdc-ack`로 다섯 토픽의 헤더만 읽어 Debezium이 보낸 행의 `published_at`을 기록합니다. 처음에는 7일치 행동 토픽을 처음부터 훑습니다(헤더만 읽고, 직접 발행한 행동 레코드는 `outbox_id`가 없어 무시합니다).
- 보낸 지 7일(채팅 1일) 지난 행을 지웁니다. 보내지 않은 행은 지우지 않습니다.

```sh
sudo systemctl start tmi-outbox-publisher
journalctl -u tmi-outbox-publisher -f    # "발행을 시작합니다." → "14건을 보냄"(1분 단위 합계)
```

완료 확인(SQL):

```sql
-- 보낼 행: 0이 될 때까지 기다린다
SELECT event_type, COUNT(*) FROM event_outbox
WHERE id >= 64144 AND id < <B> AND published_at IS NULL
  AND event_type NOT IN ('comment.created','comment.updated','comment.deleted','comment.hidden',
    'comment.restored','message.created','message.updated','message.deleted','like.added',
    'like.removed','bookmark.added','bookmark.removed','follow.created','follow.removed')
GROUP BY event_type;
-- 확인할 행: 확인 소비자가 행동 토픽을 다 훑으면 0이 된다(수 분 걸릴 수 있다)
SELECT COUNT(*) FROM event_outbox WHERE id >= 64144 AND id < <B> AND published_at IS NULL;
-- 기록된 이유
SELECT last_error, COUNT(*) FROM event_outbox WHERE id >= 64144 GROUP BY last_error;
```

바이트 검사(발행기 서버, 발행기와 같은 환경 변수, 읽기 전용):

```sh
cd /opt/tmi/releases/current
set -a; . /etc/tmi/outbox-publisher.env; set +a
/opt/tmi/.venv/bin/python -B infra/debezium/verify_wire.py --since-id 64144 --per-type 5
# 유형마다 "OK <토픽>" 줄, 마지막 "실패 0건". 14건은 Python이, 25건은 Debezium이 보낸 레코드다.
```

첫 번째 SQL이 0이 아니고 `last_error`에 `TOPIC_AUTHORIZATION_FAILED` 등이 있으면 쓰기 차단을 유지한 채 원인을 고칩니다. 고칠 수 없으면 10.2로 되돌립니다.

## 8. 쓰기 재개

```sh
sudo cp ~/cutover/haproxy.cfg.before /etc/haproxy/haproxy.cfg
sudo haproxy -c -f /etc/haproxy/haproxy.cfg && sudo systemctl reload haproxy
curl -s -o /dev/null -w '%{http_code}\n' -X POST "https://<SNS 도메인>/api/posts"   # 401 또는 422(503 아님)
```

## 9. 전환 후 유형별 검증

쓰기 재개 후 30분 안에(자연 트래픽, 필요하면 시험 계정으로 글 작성·수정·삭제, 신고, 차단 1건씩).

**① 바이트 검사(B 이후 Debezium 출력)**

```sh
/opt/tmi/.venv/bin/python -B infra/debezium/verify_wire.py --since-id "$B" --per-type 3
```

| 유형 | 토픽 | 키 | 기대 |
| --- | --- | --- | --- |
| `post.created`/`updated`/`deleted`/`hidden`/`restored` v2 | `tmi.posts.changed.v1` | `post_id` | OK |
| `account.*`, `block.*`, `report.created`, `moderation.*` | `tmi.ops.recorded.v1` | `aggregate_id` | OK |
| `comment.*` v2 | `tmi.comments.changed.v1` | `post_id` | OK |
| `message.*` v1 | `tmi.chat.changed.v1` | `room_id` | OK |
| `like.*`, `bookmark.*` / `follow.*` | `tmi.activity.recorded.v1` | `user_id` / `follower_id` | OK |
| `post.*`·`comment.*` v1 | - | - | OK 보내지 않음 |

**② 건수 대조(B 이후, 유형별)**

```sql
SELECT event_type, COUNT(*) FROM event_outbox WHERE id >= <B> GROUP BY event_type;
```

```sh
for topic in tmi.posts.changed.v1 tmi.ops.recorded.v1; do
  timeout 60 "$KAFKA_HOME/bin/kafka-console-consumer.sh" --bootstrap-server "$BOOTSTRAP" \
    --topic "$topic" --from-beginning --property print.headers=true --property print.value=false \
    --property print.key=false --timeout-ms 20000 2>/dev/null \
  | awk -v b="$B" -F'[:,]' '{t="";id=0; for(i=1;i<NF;i++){if($i=="event_type")t=$(i+1); if($i=="outbox_id")id=$(i+1)} if(id>=b) n[t]++} END{for(t in n) print t, n[t]}'
done
```

posts·ops 토픽 건수의 합이 같은 유형의 SQL 건수와 같아야 합니다(나머지 유형은 ①과 기존 토픽에서 확인).

**③ 행동 이벤트는 여전히 직접 발행**

```sh
timeout 30 "$KAFKA_HOME/bin/kafka-console-consumer.sh" --bootstrap-server "$BOOTSTRAP" \
  --topic tmi.activity.recorded.v1 --property print.headers=true --property print.value=false \
  --timeout-ms 20000 2>/dev/null | grep -E 'event_type:(post\.(viewed|exposed)|video\.watched|search\.completed|ad\.)' \
  | grep -vc outbox_id    # 0보다 크다(직접 발행 레코드에는 outbox_id 헤더가 없다)
```

```sql
SELECT COUNT(*) FROM event_outbox WHERE id >= <B> AND JSON_EXISTS(payload, '$.activity_event');  -- 0
```

**④ 받는 쪽과 확인 루프**

```sh
for g in tmi-es-posts tmi-mongo-comments tmi-mongo-chat tmi-mongo-activity tmi-outbox-cdc-ack; do
  "$KAFKA_HOME/bin/kafka-consumer-groups.sh" --bootstrap-server "$BOOTSTRAP" --describe --group "$g" \
  | awk -v g="$g" 'NR>1 && $6 ~ /^[0-9]+$/ {lag+=$6} END{print g, "LAG", lag+0}'
done
```

```sql
-- 확인 지연. 1분 지난 미확인 행이 0에 가까워야 한다
SELECT COUNT(*) FROM event_outbox
WHERE published_at IS NULL AND occurred_at < UTC_TIMESTAMP(3) - INTERVAL 1 MINUTE;
```

Logstash가 새 글을 색인하는지 Elasticsearch 검색 화면에서 B 이후 작성한 시험 글로 확인합니다.

## 10. 되돌리기

2026-12-29 전환 기준으로 발행기는 **.204에서만** 돕니다(.205 발행기는 disabled). 아래 `tmi-outbox-publisher` 명령은 .204에서 실행합니다. Connect 백업은 .208의 `/root/tmi-cutover-20261229/`에 있습니다(아래 `~/cutover/`).

### 10.1 2단계에서 실패(JAR 로드 실패, 태스크 FAILED)

```sh
sudo rm "$PLUGIN_DIR/outbox-wire-1.1.0.jar"
sudo mv ~/cutover/outbox-wire-1.0.0.jar "$PLUGIN_DIR/"
sudo systemctl restart "$CONNECT_UNIT"
curl -fsS "$CONNECT_URL/connectors/tmi-outbox-cdc/status" | jq -r '.tasks[].state'   # RUNNING
```

설정과 오프셋은 바꾸지 않았으므로 이전 상태와 같습니다.

### 10.2 6–7단계에서 실패(쓰기 차단 중)

```sh
# .204
sudo systemctl stop tmi-outbox-publisher
# .208
curl --fail-with-body -sS -X PUT -H 'Content-Type: application/json' \
  --data-binary @"$HOME/cutover/config.before.json" "$CONNECT_URL/connectors/tmi-outbox-cdc/config"
```

8단계로 쓰기를 엽니다. 글·운영 이벤트는 전환 전처럼 발행되지 않는 상태로 돌아갑니다. 이미 보낸 밀린 행은 `published_at`이 기록돼 다시 보내지 않습니다.

### 10.3 쓰기 재개 후 되돌리기

1. 3단계로 쓰기를 다시 막고 4단계로 멈춘 것을 확인합니다.
2. `curl -X PUT "$CONNECT_URL/connectors/tmi-outbox-cdc/stop"`으로 커넥터를 멈추고 다섯 토픽의 끝 위치를 기록합니다.
3. `tmi-outbox-cdc-ack` LAG이 0이 될 때까지 기다립니다(9.④). 0이 되기 전에 넘어가면 Debezium이 보낸 행을 Python이 다시 보냅니다.
4. .204 발행기 환경을 `OUTBOX_CDC_ALL_MIN_ID=0`으로 바꾸고 .204에서 `systemctl restart tmi-outbox-publisher`. .205 발행기는 켜지 않습니다. B 이후 미발행 글·운영 행을 Python이 보냅니다.
5. `config.before.json`으로 PUT한 뒤 `curl -X PUT "$CONNECT_URL/connectors/tmi-outbox-cdc/resume"`. 지정 유형은 계속 Debezium이 보냅니다.
6. 8단계로 쓰기를 엽니다.

Connect 오프셋과 스키마 이력은 지우거나 초기화하지 않습니다.

### 10.4 .204 MongoDB 소비자 되돌리기

.204에 추가한 소비자만 끕니다. .205 소비자는 그대로 두므로 그룹마다 멤버 1개로 돌아갑니다.

```sh
# .204
sudo systemctl disable --now tmi-mongo@activity tmi-mongo@chat tmi-mongo@comments
```

## 11. 전환 후 관찰(첫 7일)

- 커넥터 태스크 상태, 확인 그룹 LAG, 9.④의 미확인 행 수.
- `SELECT COUNT(*), MIN(occurred_at) FROM event_outbox;` 7일 뒤부터 행 수가 일정하게 유지되는지(보관 정리 동작).
- .206 binlog와 디스크 여유(현재 3.6G). 행동 이벤트가 Outbox에 없으므로 binlog 증가는 상태 변경 이벤트만큼입니다.

## 12. 나중 단계: SASL_SSL과 authorizer를 다시 켤 때의 ACL

2026년 12월 29일 전환 당시에는 authorizer가 꺼져 있어 적용하지 않았습니다. 켜기 전에 아래 권한이 있어야 전환 결과가 유지됩니다(`infra/kafka/apply-acls.sh`와 함께 정리합니다).

| 주체 | 리소스 | 권한 |
| --- | --- | --- |
| Kafka Connect(`tmi-outbox-cdc` 워커) | `tmi.posts.changed.v1`, `tmi.ops.recorded.v1`, 기존 `tmi.comments.changed.v1`·`tmi.chat.changed.v1`·`tmi.activity.recorded.v1` | WRITE, DESCRIBE |
| Kafka Connect | `__debezium-heartbeat.tmi-outbox-cdc`, `tmi-outbox-cdc.schema-history`, Connect 내부 토픽, Connect 그룹 | heartbeat WRITE·DESCRIBE, 나머지 READ·WRITE·DESCRIBE |
| `tmi_publisher`(발행기) | 다섯 서비스 토픽 | WRITE(기존), READ·DESCRIBE(확인 소비자) |
| `tmi_publisher` | 그룹 `tmi-outbox-cdc-ack` | READ |
| `tmi_logstash` | `tmi.posts.changed.v1`, 그룹 `tmi-es-posts` | READ(기존) |
| Spark 작업 주체 | `tmi.posts.changed.v1`, `tmi.ops.recorded.v1` 등 구독 토픽 | READ(기존 작업 기준) |

```sh
# 확인용(관리자 설정 파일 사용)
"$KAFKA_HOME/bin/kafka-acls.sh" --bootstrap-server <SASL 리스너> --command-config <관리자 설정> \
  --list --topic tmi.posts.changed.v1 --resource-pattern-type match
"$KAFKA_HOME/bin/kafka-acls.sh" --bootstrap-server <SASL 리스너> --command-config <관리자 설정> \
  --list --topic tmi.ops.recorded.v1 --resource-pattern-type match
```

## 13. 기록할 것

전환 후 이 문서 아래나 이슈 #385에 남긴다: 작업 시각(UTC), B 값, 1.3과 7단계의 SQL 결과, `verify_wire.py` 두 번의 출력 요약(건수·실패 수), 9.② 건수 대조, 되돌리기 여부.

## 14. 실행 기록 (2026-12-29)

<a id="cutover-before"></a>

### 전환 전 조사

**운영 사전 점검(2026-12-29 06:53Z, 읽기 전용 확인 결과)**

| 항목 | 값 |
| --- | --- |
| 커넥터 | `tmi-outbox-cdc` RUNNING, OutboxWire 1.0.0, `minimum.id=64144` |
| 토픽 | `tmi.posts.changed.v1` 6파티션, `tmi.ops.recorded.v1` 3파티션, 둘 다 RF 1, 보존 7일 |
| Kafka 인가 | authorizer 꺼짐(PLAINTEXT 9093). 당시 ACL 단계 없음 → [12절](#12-나중-단계-sasl_ssl과-authorizer를-다시-켤-때의-acl) |
| 미발행 행 `id >= 64144` | 39건(64144–64182). **보낼 14건**: post.updated 5, post.created 4, post.deleted 3, report.created 1, block.created 1. **확인만 할 25건**: Debezium이 이미 보낸 지정 유형(`published_at`만 NULL) |
| 디스크 | .206(MariaDB) binlog 보존 7일, 여유 3.6G/9.8G. .208 여유 9.9G |

25건이 다시 발행되지 않는다는 것은 `tests/backend/tests/events/test_publisher.py::test_cdc_rows_already_delivered_are_confirmed_not_resent`로 확인했습니다. 지정 유형은 `OUTBOX_CDC_MIN_ID` 이상이면 조회 대상에서 빠지고, 확인 소비자가 `outbox_id`·`outbox_event_id` 헤더로 `published_at`만 기록합니다.

### 실제 전환과 검증

검증된 운영 상태(TMI DevOps 확인) 기준입니다. 3단계 HAProxy 쓰기 차단 창은 쓰지 않았습니다.

| 시각(UTC) | 단계 | 결과 |
| --- | --- | --- |
| 07:26–07:29 | 2. JAR 1.1.0 | .208에 OutboxWire 1.1.0 설치(SHA-256 `63f79772dad9711d6ca6d9a660082198da22ee9bedd4139b2ebe508d76395755`). Connect 재시작 07:27:42 |
| 07:26–07:29 | 5–6. 경계 B | **쓰기 차단 없이** `minimum.id=64144`, `all.minimum.id=64267`(B) 적용. B는 적용 시점 MAX(id)+1보다 컸다 |
| 07:28:44 | 7. 발행기 | **.204에서만** 발행기 enable, 환경 `OUTBOX_CDC_MIN_ID=64144`, `OUTBOX_CDC_ALL_MIN_ID=64267` |
| 07:28:44 이후 | 7. 밀린 행 | 밀린 24건을 한 번씩 발행(account.created 10, post.updated 5, post.created 4, post.deleted 3, block.created 1, report.created 1). 이후로는 확인·정리만 한다 |
| 07:37 | 7. .205 발행기 | .205 발행기는 disabled 유지. 환경에 같은 두 키를 추가(백업 `/etc/tmi/outbox-publisher.env.before-cdc-all-20261229`). `GET_LOCK`이 두 발행기의 동시 발송을 막는다 |
| 07:42:59 | 7. 확인 | 확인 소비자가 따라잡음. `published_at` NULL 0건 |
| 07:51:22 | 소비자 | MongoDB 소비자 `tmi-mongo@activity`·`tmi-mongo@chat`·`tmi-mongo@comments`를 .205에 더해 .204에서도 enable. 그룹마다 멤버 2개 |
| 07:59–08:01 | 슬롯 전환 | .205(v0.25.0, Jenkins #82)로 슬롯 전환 확인 |
| 08:06–08:08 | 경계 검증 | 시험 계정으로 만든 id 64267–64272(post.created·post.updated·post.deleted, report.created, block.created·block.removed)를 Debezium이 한 번씩 보냈고 바이트가 같습니다. Python은 보내지 않았다 |

- 64144–64246 범위에서 빈 구간과 중복 발행은 없었습니다.
- 행동 이벤트는 FastAPI 직접 발행을 유지합니다(`ACTIVITY_OUTBOX_ENABLED` 미설정).
- .208 백업: `/root/tmi-cutover-20261229/`(`config.before.json`, `offsets.before.json`, `plugin-backup/`, `outbox-wire-1.0.0.jar`). 10절의 `~/cutover/`는 이 경로로 읽습니다.

**3단계 503 창을 쓰지 않은 이유.** B를 현재 다음 id보다 크게 잡으면 B 전의 모든 비지정 유형은 Python이 보내고, B부터는 커넥터가 보냅니다. 커넥터 설정은 id가 B에 닿기 전에만 바꾸면 되므로 쓰기 차단 없이 같은 소유 경계가 됩니다. 대신 B 전에 생긴 글 이벤트는 Python이, B 이후는 Debezium이 보내므로 경계 근처에서 같은 글의 이벤트 순서가 뒤바뀔 수 있습니다. Logstash는 `event_seq` 기준 `external_gte`로 막습니다.

**검사 스크립트 수정.** Python 발행기는 `outbox_id` 헤더를 붙이지 않아, 처음 실행에서 Python이 보낸 레코드를 찾지 못했습니다. 헤더가 없는 레코드는 값의 `event_seq`로 찾도록 고쳤습니다.
