"""Kafka 로그인 설정 (docs/design/kafka-event-spec.md §4, infra/kafka/README.md)."""

import pytest

from tmi_sns.common import event_log
from tmi_sns.common.event_log import KafkaSink, client_config
from tmi_sns.core.config import load_settings

LOGIN = {
    "KAFKA_BOOTSTRAP_SERVERS": "kafka-1:9092,kafka-2:9092,kafka-3:9092",
    "KAFKA_SECURITY_PROTOCOL": "SASL_SSL",
    "KAFKA_USERNAME": "tmi_activity_api",
    "KAFKA_PASSWORD": "example-only",
}


@pytest.fixture
def load(monkeypatch):
    def with_env(**env):
        for name in (*LOGIN, "KAFKA_SASL_MECHANISM", "KAFKA_CA_FILE"):
            monkeypatch.delenv(name, raising=False)
        for name, value in env.items():
            monkeypatch.setenv(name, value)
        return load_settings()

    return with_env


def test_address_only_connects_without_login(load):
    config = client_config(load(KAFKA_BOOTSTRAP_SERVERS="kafka-1:9092"))
    assert config == {"bootstrap.servers": "kafka-1:9092", "security.protocol": "PLAINTEXT"}


def test_login_over_tls(load, tmp_path):
    ca = str(tmp_path / "ca.pem")
    settings = load(**LOGIN, KAFKA_CA_FILE=ca)
    assert client_config(settings) == {
        "bootstrap.servers": LOGIN["KAFKA_BOOTSTRAP_SERVERS"],
        "security.protocol": "SASL_SSL",
        "sasl.mechanism": "SCRAM-SHA-512",
        "sasl.username": "tmi_activity_api",
        "sasl.password": "example-only",
        "ssl.ca.location": ca,
    }
    assert "example-only" not in repr(settings)


@pytest.mark.parametrize("protocol", ["SASL_PLAINTEXT", "SASL_SSL"])
@pytest.mark.parametrize("mechanism", ["PLAIN", "SCRAM-SHA-256", "SCRAM-SHA-512"])
def test_library_accepts_every_login_method(load, protocol, mechanism):
    """설치한 라이브러리가 지원하지 않는 방식이면 여기서 오류가 난다."""
    env = LOGIN | {
        "KAFKA_BOOTSTRAP_SERVERS": "127.0.0.1:1",
        "KAFKA_SECURITY_PROTOCOL": protocol,
        "KAFKA_SASL_MECHANISM": mechanism,
    }
    KafkaSink(client_config(load(**env)))


@pytest.mark.parametrize(
    "changes",
    [
        {"KAFKA_SECURITY_PROTOCOL": "TLS"},
        {"KAFKA_SASL_MECHANISM": "GSSAPI"},
        {"KAFKA_USERNAME": ""},
        {"KAFKA_PASSWORD": ""},
        {"KAFKA_SECURITY_PROTOCOL": "PLAINTEXT"},
        {"KAFKA_SECURITY_PROTOCOL": ""},
    ],
)
def test_wrong_settings_stop_the_server(load, changes):
    with pytest.raises(RuntimeError) as caught:
        load(**LOGIN | changes)
    assert "example-only" not in str(caught.value)


def test_reason_is_logged_when_sending_fails(caplog):
    sink = KafkaSink({"bootstrap.servers": "127.0.0.1:1", "message.timeout.ms": 100})
    sink.send({"event_type": "post.viewed", "schema_version": 1, "payload": {}}, 1)
    sink.close()
    assert sink.lost == 1
    assert "지금까지 1건, 마지막 이유 _MSG_TIMED_OUT" in caplog.text


def test_first_failure_is_reported_right_after_boot(monkeypatch, caplog):
    """켠 지 얼마 안 된 서버에서도 첫 실패는 바로 알리고, 그 뒤로는 1분에 한 번만 알린다."""
    sink = KafkaSink({"bootstrap.servers": "127.0.0.1:1"})
    for uptime in (5, 6, 64, 66):
        monkeypatch.setattr(event_log.time, "monotonic", lambda uptime=uptime: uptime)
        sink._count_lost("시험")
    assert [r.args[0] for r in caplog.records if "보내지 못함" in r.msg] == [1, 4]
