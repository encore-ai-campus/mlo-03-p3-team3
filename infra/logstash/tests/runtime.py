"""운영 서비스와 분리된 Logstash 실행기."""

import json
import os
import re
import secrets
import subprocess
from contextlib import contextmanager
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
PIPE = BASE / "pipeline"
EXAMPLES = BASE.parents[1] / "contracts/events/examples"
MAPPING = BASE.parent / "elasticsearch/mappings/posts-v2.json"
KINDS = ("created", "updated", "hidden", "restored", "deleted", "captured")
TEST_GROUP = "tmi-ls06-test"
INPUT = """
input { stdin { codec => line { charset => "UTF-8" } } }
filter {
  ruby {
    code => '
      key, raw = event.get("message").split("|", 2)
      event.set("[@metadata][kafka][key]", key) unless key.empty?
      event.set("[@metadata][kafka][partition]", 3)
      event.set("[@metadata][kafka][offset]", 123)
      event.set("message", raw)
    '
  }
}
"""
# 메타데이터 비교를 위한 테스트 전용 복사본. ES 검사에는 사용하지 않는다.
CAPTURE = """
filter {
  if [@metadata][route] == "index" {
    ruby { code => 'event.set("test_meta", event.get("[@metadata]"))' }
  }
}
output {
  if [@metadata][route] == "index" {
    file { path => "${TMI_RESULT_FILE}" codec => json_lines {} }
  }
}
"""


def example(kind):
    return json.loads((EXAMPLES / f"post.{kind}.v2.json").read_text())


def line(data, key=None):
    if key is None:
        key = str(data["aggregate_id"])
    return key + "|" + json.dumps(data, ensure_ascii=False) + "\n"


def source(data):
    fields = ["post_id", "author_id", "status", "created_at"]
    if data["payload"]["status"] == "active":
        fields.extend(["title", "content"])
    return {name: data["payload"][name] for name in fields}


def read_lines(path):
    return [json.loads(row) for row in path.read_text().splitlines()]


def output(index):
    conf = (PIPE / "90-elasticsearch.conf").read_text()
    if not re.fullmatch("tmi-posts-test-ls05-[0-9a-f]{32}", index):
        raise ValueError("테스트 인덱스 이름 오류")
    if conf.count('index => "tmi-posts-v2"') != 1:
        raise ValueError("출력 대상 확인 필요")
    return conf.replace('index => "tmi-posts-v2"', f'index => "{index}"')


def local_input(bootstrap):
    """시험 컨테이너의 루프백 리스너만 사용하고 전용 그룹으로 읽는다."""
    if not re.fullmatch(r"127\.0\.0\.1:[1-9][0-9]{0,4}", bootstrap):
        raise ValueError("루프백 Kafka만 허용")
    conf = (PIPE / "10-kafka.conf").read_text()
    # 운영 입력의 토픽, 코덱, 키 처리와 커밋 옵션을 그대로 검증한다.
    conf = re.sub(
        r'(?m)^    bootstrap_servers => "[^"]+"$',
        f'    bootstrap_servers => "{bootstrap}"',
        conf,
    ).replace('group_id => "tmi-es-posts"', f'group_id => "{TEST_GROUP}"')
    conf = re.sub(r"(?m)^    (?:security_protocol|sasl_\w+|ssl_\w+) => .*\n", "", conf)
    if (
        conf.count("bootstrap_servers") != 1
        or f'bootstrap_servers => "{bootstrap}"' not in conf
        or conf.count("group_id") != 1
        or f'group_id => "{TEST_GROUP}"' not in conf
        or "TMI_KAFKA_" in conf
    ):
        raise RuntimeError("Kafka 시험 입력 확인 필요")
    return conf


@contextmanager
def logstash(
    root,
    *,
    check=False,
    index=None,
    url=None,
    ca=None,
    password=None,
    persisted=False,
    simulate=False,
    bootstrap=None,
):
    home = Path(os.getenv("LS_HOME", "/usr/share/logstash"))
    settings = root / "settings"
    settings.mkdir(exist_ok=True)
    (settings / "logstash.yml").write_text(
        f"path.data: {root}/data\npath.logs: {root}/logs\n"
        f"path.queue: {root}/queue\npath.dead_letter_queue: {root}/dlq\n"
        "api.enabled: false\npipeline.workers: 1\npipeline.ordered: true\n"
        "pipeline.batch.size: 125\npipeline.batch.delay: 50\n"
        "dead_letter_queue.enable: true\ndead_letter_queue.flush_interval: 1000\n"
        + (
            "queue.type: persisted\nqueue.max_bytes: 80mb\nqueue.checkpoint.writes: 1\n"
            if persisted
            else ""
        )
    )
    (settings / "log4j2.properties").write_text(
        "rootLogger.level = warn\nappender.console.type = Console\n"
        "appender.console.name = stdout\nrootLogger.appenderRef.stdout.ref = stdout\n"
    )
    config = root / "test.conf"
    if check:
        conf = "\n".join(file.read_text() for file in sorted(PIPE.glob("*.conf")))
        assert not any(c in conf for c in "\u200b\ufeff")
        for field in (
            'document_id => "%{[@metadata][id]}"',
            'version => "%{[@metadata][seq]}"',
        ):
            assert conf.count(field) == 1
        # 설정 예제도 실제 파서로 읽되 운영 경로 및 API 포트는 사용하지 않는다.
        sample = (BASE / "logstash.yml.example").read_text()
        sample = sample.replace("/var/lib/logstash-posts", str(root / "data"))
        sample = sample.replace("/var/log/logstash-posts", str(root / "logs"))
        sample = sample.replace("api.enabled: true", "api.enabled: false")
        (settings / "logstash.yml").write_text(sample)
        pipelines = (BASE / "pipelines.yml.example").read_text()
        (settings / "pipelines.yml").write_text(
            pipelines.replace("/etc/logstash/tmi-posts/*.conf", str(config))
        )
        (settings / "log4j2.properties").write_text(
            (BASE / "log4j2.properties.example").read_text()
        )
    else:
        conf = (
            (local_input(bootstrap) if bootstrap is not None else INPUT)
            + (PIPE / "20-filter.conf").read_text()
            + (output(index) if index else CAPTURE)
        )
        if (
            conf.count("kafka {") != int(bootstrap is not None)
            or '"tmi-posts-v2"' in conf
        ):
            raise RuntimeError("운영 연결 금지")
    if simulate:
        # 모의 장애 시험에서만 연결 시간 및 재시도 대기를 단축한다.
        conf = conf.replace(
            "elasticsearch {", "elasticsearch { timeout => 2 resurrect_delay => 1 "
        )
    config.write_text(conf)
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(root),
        "LANG": "C.UTF-8",
        "LS_JAVA_OPTS": "-Xms512m -Xmx512m -XX:ActiveProcessorCount=2",
        "TMI_FILTER_PATH": str(PIPE / "post.rb"),
        "TMI_FAILURE_FILE": str(root / "failed.jsonl"),
        "TMI_RESULT_FILE": str(root / "results.jsonl"),
        "TMI_KAFKA_JAAS": "syntax-only",
        "TMI_KAFKA_TRUSTSTORE": str(config),
        "TMI_KAFKA_TRUSTSTORE_PASSWORD": secrets.token_hex(),
        "TMI_ES_CA": str(ca or config),
        "TMI_ES_URL": url or "https://127.0.0.1:1",
        "TMI_ES_PASSWORD": password or secrets.token_hex(),
    }
    cmd = [home / "bin/logstash", "--path.settings", settings]
    if check:
        cmd.append("--config.test_and_exit")
    else:
        cmd.extend(["-f", config])
    with (root / "console").open("ab") as log:
        proc = subprocess.Popen(
            cmd, stdin=subprocess.PIPE, stdout=log, stderr=log, env=env, text=True
        )
        try:
            yield proc
            if not proc.stdin.closed:
                proc.stdin.close()
            # Kafka 입력은 stdin이 닫혀도 계속 대기한다.
            if bootstrap is not None:
                if proc.poll() is not None:
                    raise RuntimeError("Kafka 시험 중 Logstash가 종료됨")
                proc.terminate()
            if proc.wait(timeout=100) and not (
                (simulate and proc.returncode == -9)
                or (bootstrap is not None and proc.returncode in (-15, 143))
            ):
                raise RuntimeError("Logstash 실행 실패")
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=12)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
