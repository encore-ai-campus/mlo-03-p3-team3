# 가상 행동 이벤트

실제 이용자가 적은 동안 집계, 추천, 부하를 시험할 데이터를 만든다. [페르소나](../personas/PERSONAS_FROM_DATA.md)가 하루 동안 글을 보고 지나치는 행동을 [사용자 행동 이벤트 명세](../../docs/design/behavior-events.md)의 형식으로 만든다.

**운영에는 보내지 않는다.** Kafka는 `tmi.sim.`으로 시작하는 토픽만, API는 이 PC나 직접 적은 시험 서버만 받는다. 이 PC에 띄운 Kafka에서는 서비스와 같은 이름의 토픽도 쓸 수 있다. 브로커가 알려 준 주소까지 확인하므로 터널로 연결한 공유 Kafka에는 보내지 않는다.

## 순서

페르소나 파일이 없으면 [먼저 만든다](../README.md#페르소나-만들기). `make_events.py`와 API로 보내기는 추가 설치가 필요 없다. Kafka와 MongoDB는 `pip install -r requirements.txt`를 실행한다.

```bash
cd simulation/events

# 1. 만들기: 하루 이용자 5천 명, 약 66만 건 (약 15초, 350MB)
python make_events.py --csv personas_v2_10000.csv --users 5000 --date 2026-12-22 --out day.jsonl

# 2-1. Kafka로 바로 보내기: 대량 적재
python send_events.py day.jsonl kafka --brokers localhost:9092 --topic tmi.sim.activity.v1

# 2-2. 수집 API로 보내기: 부하 시험
LOAD_PASSWORD=… python send_events.py --limit 20000 day.jsonl api --host http://localhost:8000 --accounts accounts.txt

# 3. 대조: 유실, 중복, 도착까지 걸린 시간
python check_events.py day.jsonl kafka --brokers localhost:9092 --topic tmi.sim.activity.v1
MONGO_URL=mongodb://localhost:27017 python check_events.py day.jsonl mongo --db tmi
```

만든 파일은 커밋하지 않는다. 같은 설정이면 항상 같은 파일이 나온다.

### 로그인이 필요한 Kafka

백엔드와 같은 환경 변수를 쓴다. 비밀번호는 실행하면 물어보므로 명령에 적지 않는다. 보내기 전에 접속, 로그인, 토픽을 확인하고 안 되면 멈춘다.

```bash
export KAFKA_SECURITY_PROTOCOL=SASL_SSL KAFKA_SASL_MECHANISM=PLAIN
export KAFKA_USERNAME=tmi_activity_api KAFKA_CA_FILE=ca.pem
python send_events.py --limit 100 day.jsonl kafka --brokers <주소>:9093
```

`tmi_activity_api`는 쓰기 권한만 있어 `check_events.py kafka`로 읽을 수 없다. 도착한 건수는 Kafbat에서 보거나, 읽기 권한이 있는 계정으로 대조한다. CA 파일과 비밀번호는 커밋하지 않는다.

## 채팅

페르소나 없이 `make_chat.py`로 만든다. 메시지 보내기·수정·전송 취소가 들어 있고 형식은 [Kafka 이벤트 명세 §6.3](../../docs/design/kafka-event-spec.md)과 같다. 본문은 정해 둔 문장을 섞은 것이며 실제 대화가 아니다.

```bash
# 1. 만들기: 대화방 3천 개, 메시지 10만 건 (약 2초, 45MB)
python make_chat.py --messages 100000 --rooms 3000 --date 2026-12-22 --out chat.jsonl

# 2. 보내기: 초당 500건
python send_events.py chat.jsonl kafka --brokers localhost:9092 --topic tmi.sim.chat.changed.v1 --rate 500

# 3. 대조
python check_events.py chat.jsonl kafka --brokers localhost:9092 --topic tmi.sim.chat.changed.v1
MONGO_URL=mongodb://localhost:27017 python check_events.py chat.jsonl mongo --db tmi
```

- **이 PC에 띄운 Kafka에서 쓴다.** 공유 Kafka에는 채팅 시험용 토픽이 없다(#290). 공유 Kafka의 서비스 토픽 `tmi.chat.changed.v1`에는 보낼 수 없게 막아 두었다. 가짜 채팅이 실제 데이터와 섞이기 때문이다.
- 공유 Kafka에서 시험하려면 시험용 토픽과 권한을 먼저 요청한다. [로그인](#로그인이-필요한-kafka)이 필요하고, 읽을 때는 `--group`에 읽기 권한이 있는 그룹을 적는다.
- 메시지 키는 대화방 번호다. Kafka 대조는 유실·중복과 함께 대화방 안에서 순서가 뒤바뀐 수를 보여 준다.
- 보낸 뒤 나오는 p95는 보내기 시작해 Kafka가 받았다고 답할 때까지다. 모아 보내려고 기다리는 50ms가 들어 있다. 처음 연결할 때 약 0.5초가 더 걸리므로 **1분 이상 보낸 결과만 쓴다.** `--rate` 없이 한꺼번에 보내면 대기열에서 기다린 시간까지 들어간다.
- MongoDB 대조는 메시지마다 마지막 상태만 본다. 빠짐, 옛 상태, 내용 다름, 전송을 취소했는데 본문이 남은 수가 나온다. 문서 모양은 [컨슈머](../../data-pipelines/ingestion/mongodb/CHAT.md)를 따른다.
- 번호는 날짜마다 다르다. **다시 시험할 때는 `--date`를 바꾼다.** 같은 날짜로 다시 보내면 이전 시험과 번호가 겹친다.
- 대화방 크기, 붐비는 시간, 수정·취소 비율은 실제 데이터가 쌓이기 전의 가정값이다.

## 컨슈머까지 이어서 시험

[MongoDB 컨슈머](../../data-pipelines/ingestion/mongodb/README.md)는 서비스 토픽(`tmi.activity.recorded.v1`, `tmi.chat.changed.v1`)만 읽고 `tmi` DB에 저장한다. 그래서 **이 PC에 띄운 Kafka와 MongoDB에서만** 한다.

1. 토픽과 컬렉션 색인을 준비하고 컨슈머를 켠다. 방법은 컨슈머 설명서에 있다.
2. 위의 보내기 명령에서 `--topic`을 서비스 토픽 이름으로 바꾸고 `--rate 100`을 붙인다.
3. `check_events.py … mongo --db tmi`로 대조한다.

2026-12-23에 라이브러리의 가짜 브로커와 MongoDB 8.0으로 확인한 결과다. 실제 Kafka의 값은 다를 수 있다.

| 시험 | 결과 |
|---|---|
| 행동과 채팅을 각각 초당 100건씩 45초 | 유실·중복·순서 뒤바뀜 0건. 행동은 저장까지 p50 1.0초, p95 2.0초 |
| 행동 14,500건을 한꺼번에(4,500건은 이미 저장된 것) | 약 22초, 초당 약 670건. 중복 저장 0건 |

## 시험용 토픽

토픽 자동 생성을 끄므로 먼저 만든다. 채팅은 이름만 `tmi.sim.chat.changed.v1`로 바꾼다. `LogAppendTime`이어야 도착까지 걸린 시간을 잴 수 있다. 기본값이면 표에 `-`로 나온다.

```bash
kafka-topics.sh --bootstrap-server localhost:9092 --create --topic tmi.sim.activity.v1 \
  --partitions 6 --replication-factor 1 \
  --config message.timestamp.type=LogAppendTime --config retention.ms=86400000
```

MongoDB는 컨슈머가 저장한 시각을 `stored_at`에 남기면 걸린 시간도 나온다.

## 실제 데이터와 구분

| 값 | 가상 데이터 |
|---|---|
| `user_id`, `post_id`, 채팅의 모든 번호 | 9,000,000,001부터. API로 보내면 `user_id`는 로그인한 시험 회원 |
| `session_id` | `feed0257`로 시작 |

집계할 때 `session_id`가 `feed0257`로 시작하는 것을 빼면 실제 통계와 섞이지 않는다. 단, 광고 성과를 뺀 집계는 가입한 회원으로 보낸 것을 실제 회원처럼 센다. 좋아요는 세션이 없으므로 `user_id`로 거른다.

## 만드는 규칙

활동 요일과 시간은 페르소나를 따른다. 보는 습관은 `make_events.py`의 `HABITS`에 있고, **실제 데이터가 쌓이기 전의 가정값**이다. 5천 명으로 만든 결과다.

| 유형 | 지나침 | 체류 시간(중앙값) | 동영상 완주율 | 좋아요/사람 |
|---|---:|---:|---:|---:|
| 저장·후기형 | 13% | 7.5초 | 45% | 3.8 |
| 주말 몰아쓰기형 | 23% | 3.9초 | 39% | 4.2 |
| 반려동물 일지형 | 24% | 3.1초 | 51% | 14.9 |
| 일상 공유형 | 28% | 2.4초 | 30% | 8.4 |
| 사진 기록형 | 29% | 2.0초 | 30% | 7.7 |
| 댓글 대화형 | 31% | 1.9초 | 20% | 7.6 |

- 글마다 끌리는 정도가 달라, 어떤 글은 모두가 오래 본다. 앞쪽 글일수록 많이 보인다.
- 좋아요(`like.added`)는 서버가 확정하는 이벤트라 Kafka로 보낼 때만 들어간다.
- 광고, 검색, 건너뛰기와 다시 보기는 만들지 않는다.

## 알아 둘 점

- 서버가 회원당 1분에 30번까지 받으므로, API로는 회원 한 명이 초당 약 9건을 보낸다. 더 큰 부하는 시험 회원을 늘린다.
- API로 보낸 이벤트의 시각은 지금으로 옮긴다. 서버가 하루 넘은 이벤트를 거절하기 때문이다.
- API로 보낸 묶음에 거절된 것이 있으면 어느 것인지 알 수 없어, 그 묶음은 대조하지 않는다.
