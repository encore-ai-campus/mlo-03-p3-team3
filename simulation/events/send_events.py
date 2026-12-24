"""make_events.py나 make_chat.py가 만든 이벤트를 보내고, 보낸 시각을 기록한다.

    python send_events.py day.jsonl kafka --brokers localhost:9092 --topic tmi.sim.activity.v1
    python send_events.py chat.jsonl kafka --brokers localhost:9092 --topic tmi.sim.chat.changed.v1
    python send_events.py day.jsonl api --host http://localhost:8000 --limit 20000

운영에는 보내지 않는다. 이 PC의 Kafka가 아니면 tmi.sim.으로 시작하는 토픽만, API는 이 PC나
--test-host로 직접 적은 시험 서버만 받는다. 보낸 기록은 <파일>.sent.csv에 남고 check_events.py가 읽는다.
Kafka 로그인은 백엔드와 같은 KAFKA_* 환경 변수로 한다. 비밀번호가 없으면 물어본다.
"""

from __future__ import annotations

import argparse
import http.cookiejar
import json
import os
import sys
import time
import urllib.error
import urllib.request
from collections import Counter, defaultdict, deque
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from getpass import getpass
from itertools import islice
from pathlib import Path
from urllib.parse import urlsplit

TOPIC_PREFIX = "tmi.sim."
LOCAL = {"localhost", "127.0.0.1"}
BATCH = 20
ACCOUNT_GAP = 2.1  # 서버는 회원당 1분에 30번까지 받는다.


def lines(path: Path, limit: int | None):
    with path.open(encoding="utf-8") as f:
        yield from islice(f, limit)


def sent_log(path: Path) -> Path:
    return path.with_suffix(path.suffix + ".sent.csv")


def now_ms() -> int:
    return time.time_ns() // 1_000_000


# ---- Kafka로 바로 ----


def check_topic(topic: str, brokers: str) -> None:
    """서비스와 이름이 같은 토픽은 이 PC의 Kafka에서만 쓴다. 컨슈머는 그 이름만 읽는다."""
    hosts = {address.strip().rsplit(":", 1)[0] for address in brokers.split(",")}
    if not topic.startswith(TOPIC_PREFIX) and not hosts <= LOCAL:
        raise SystemExit(
            f"운영 토픽에는 보내지 않습니다. 토픽은 {TOPIC_PREFIX}으로 시작해야 합니다."
        )


def addresses(metadata) -> str:
    """브로커가 알려 준 진짜 주소. 터널로 이 PC처럼 보이는 공유 Kafka를 걸러 낸다."""
    return ",".join(f"{broker.host}:{broker.port}" for broker in metadata.brokers.values())


def connection(brokers: str) -> dict[str, str]:
    """접속 설정. 변수 이름과 기본값은 백엔드(common/event_log.py)와 같다. 출력하지 않는다."""
    protocol = os.environ.get("KAFKA_SECURITY_PROTOCOL") or "PLAINTEXT"
    username = os.environ.get("KAFKA_USERNAME")
    config = {"bootstrap.servers": brokers, "security.protocol": protocol}
    if protocol.startswith("SASL_"):
        if not username:
            raise SystemExit("Kafka에 로그인하려면 KAFKA_USERNAME이 필요합니다.")
        config |= {
            "sasl.mechanism": os.environ.get("KAFKA_SASL_MECHANISM") or "SCRAM-SHA-512",
            "sasl.username": username,
            "sasl.password": os.environ.get("KAFKA_PASSWORD") or getpass(f"{username} 비밀번호: "),
        }
    elif username:
        raise SystemExit("로그인하려면 KAFKA_SECURITY_PROTOCOL을 SASL_SSL로 지정하세요.")
    if protocol.endswith("SSL") and (ca := os.environ.get("KAFKA_CA_FILE")):
        config["ssl.ca.location"] = ca
    return config


def check_ready(producer, topic: str, timeout: float = 10) -> None:
    """접속, 로그인, 토픽을 보내기 전에 확인한다. 자세한 원인은 라이브러리가 화면에 적는다."""
    from confluent_kafka import KafkaException

    try:
        metadata = producer.list_topics(topic, timeout=timeout)
        check_topic(topic, addresses(metadata))
        error = metadata.topics[topic].error
    except KafkaException as e:
        error = e.args[0]
    if error:
        raise SystemExit(f"Kafka에 보낼 수 없습니다: {error.name()} {error.str()}")


def is_chat(kind: str) -> bool:
    return kind.startswith("message.")


def key_of(event: dict) -> str:
    """순서를 지킬 단위. 채팅은 대화방, 행동은 회원이다(명세 §4)."""
    return str(event["payload"]["room_id" if is_chat(event["event_type"]) else "user_id"])


def p95(values: list[int]) -> int:
    return sorted(values)[int((len(values) - 1) * 0.95)] if values else 0


def to_kafka(source, producer, topic: str, record, rate: int | None = None) -> Counter:
    """check_ready를 먼저 부른다. 전송이 확인된 것만 record로 남긴다.

    p95는 보내기 시작해 확인받을 때까지다.
    """
    result: Counter = Counter()
    took: list[int] = []
    began = time.perf_counter()

    def delivered(event_id: str, kind: str, at: int):
        def done(error, _message) -> None:
            result[f"실패({error.name()})" if error else "보냄"] += 1
            if not error:
                took.append(now_ms() - at)
                record(event_id, kind, at)

        return done

    for n, line in enumerate(source):
        if rate and n % max(1, rate // 50) == 0:
            # 쉬는 동안에도 확인 응답을 읽어야 걸린 시간이 부풀지 않는다.
            while (wait := n / rate - (time.perf_counter() - began)) > 0:
                producer.poll(wait)
        event = json.loads(line)
        kind = event["event_type"]
        message = {
            "key": key_of(event),
            "value": line.strip().encode(),
            "headers": {"event_type": kind, "schema_version": str(event["schema_version"])},
            "on_delivery": delivered(event["event_id"], kind, now_ms()),
        }
        while True:
            try:
                producer.produce(topic, **message)
                break
            except BufferError:
                producer.poll(0.1)  # 대기열이 비기를 기다린다. 시험이므로 버리지 않는다.
        producer.poll(0)
    if left := producer.flush(60):
        result["확인 못 함"] = left
    result["p95 ms"] = p95(took)
    return result


# ---- 수집 API로 ----


def check_host(host: str, test_host: str | None) -> None:
    name = urlsplit(host).hostname
    if name not in LOCAL | {test_host}:
        raise SystemExit(f"{name}은 시험 서버로 적지 않은 주소입니다. 운영에는 보내지 않습니다.")


def batches(source):
    """세션이 같은 이벤트끼리 20건씩 묶는다. 좋아요는 서버가 확정하는 이벤트라 뺀다."""
    waiting: dict[str, list[dict]] = defaultdict(list)
    for line in source:
        event = json.loads(line)
        session = event.get("session_id")
        if session is None:
            continue
        waiting[session].append(event)
        if len(waiting[session]) == BATCH:
            yield waiting.pop(session)
    yield from waiting.values()


def api_body(batch: list[dict], now: datetime) -> dict:
    """화면이 보내는 모양으로 바꾼다. 서버가 하루 넘은 것은 거절하므로 시각을 지금으로 옮긴다."""
    times = [datetime.fromisoformat(event["occurred_at"]) for event in batch]
    shift = now - max(times)
    return {
        "session_id": batch[0]["session_id"],
        "sent_at": now.isoformat(),
        "device": batch[0]["device"],
        "events": [
            {
                "event_id": event["event_id"],
                "event_type": event["event_type"],
                "occurred_at": (at + shift).isoformat(),
                "payload": {k: v for k, v in event["payload"].items() if k != "user_id"},
            }
            for event, at in zip(batch, times, strict=True)
        ],
    }


class Account:
    """로그인한 회원 하나. 횟수 제한에 걸리지 않게 스스로 간격을 둔다."""

    def __init__(self, host: str, email: str | None, password: str | None) -> None:
        self.host, self.ready = host, 0.0
        jar = urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar())
        self.opener = urllib.request.build_opener(jar)
        if email:
            self.post("/api/auth/login", {"email": email, "password": password})

    def post(self, path: str, body: dict) -> dict:
        request = urllib.request.Request(
            self.host + path, json.dumps(body).encode(), {"Content-Type": "application/json"}
        )
        with self.opener.open(request, timeout=30) as response:
            return json.loads(response.read())

    def send(self, batch: list[dict]) -> tuple[int, dict | None]:
        time.sleep(max(0, self.ready - time.monotonic()))
        self.ready = time.monotonic() + ACCOUNT_GAP
        at = now_ms()
        try:
            return at, self.post("/api/events", api_body(batch, datetime.now(UTC)))
        except (urllib.error.URLError, TimeoutError):
            return at, None


def to_api(source, accounts: list[Account], record) -> Counter:
    result: Counter = Counter()
    took: list[int] = []
    free = deque(accounts)

    def work(batch: list[dict]) -> None:
        account = free.popleft()
        try:
            at, answer = account.send(batch)
            took.append(now_ms() - at)
        finally:
            free.append(account)
        if answer is None:
            result["실패"] += len(batch)
            return
        result["보냄"] += answer["accepted"]
        result["거절"] += answer["rejected"]
        # 어느 것이 거절됐는지는 알 수 없어, 모두 받은 묶음만 대조한다.
        if not answer["rejected"]:
            for event in batch:
                record(event["event_id"], event["event_type"], at)

    with ThreadPoolExecutor(len(accounts)) as pool:
        list(pool.map(work, batches(source)))
    result["요청"] = len(took)
    result["p95 ms"] = p95(took)
    return result


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="가상 행동 이벤트 보내기")
    ap.add_argument("file", type=Path)
    ap.add_argument("--limit", type=int, help="앞에서부터 N건만")
    to = ap.add_subparsers(dest="to", required=True)
    kafka = to.add_parser("kafka")
    kafka.add_argument("--brokers", required=True)
    kafka.add_argument("--topic", default=TOPIC_PREFIX + "activity.v1")
    kafka.add_argument("--rate", type=int, help="초당 최대 건수. 없으면 최대한 빠르게")
    api = to.add_parser("api")
    api.add_argument("--host", required=True)
    api.add_argument("--test-host", help="이 PC가 아닌 시험 서버의 이름. 운영 서버를 적지 않는다")
    api.add_argument(
        "--accounts", type=Path, help="시험 회원의 이메일 목록. 없으면 비회원으로 보낸다"
    )
    args = ap.parse_args()

    if args.to == "kafka":
        from confluent_kafka import Producer

        check_topic(args.topic, args.brokers)
        producer = Producer(
            connection(args.brokers)
            | {
                "enable.idempotence": True,
                "partitioner": "murmur2_random",
                "compression.type": "lz4",
                "linger.ms": 50,
            }
        )
        check_ready(producer, args.topic)

    began = time.perf_counter()
    source = lines(args.file, args.limit)
    with sent_log(args.file).open("w", encoding="utf-8", newline="\n") as log:

        def record(event_id: str, kind: str, at: int) -> None:
            log.write(f"{event_id},{kind},{at}\n")

        if args.to == "kafka":
            result = to_kafka(source, producer, args.topic, record, args.rate)
        else:
            check_host(args.host, args.test_host)
            emails = args.accounts.read_text(encoding="utf-8").split() if args.accounts else [None]
            password = os.environ["LOAD_PASSWORD"] if args.accounts else None
            result = to_api(source, [Account(args.host, e, password) for e in emails], record)
    seconds = time.perf_counter() - began
    print(", ".join(f"{name} {count:,}" for name, count in result.items()), f"({seconds:.0f}초)")


if __name__ == "__main__":
    main()
