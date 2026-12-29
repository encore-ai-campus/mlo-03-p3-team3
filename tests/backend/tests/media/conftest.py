import io
import os
import secrets
import socket
import subprocess
import time
from importlib import import_module
from urllib.request import ProxyHandler, build_opener

import pytest
from botocore.exceptions import ClientError
from fastapi.testclient import TestClient

from tmi_sns.core.s3 import S3
from tmi_sns.main import app, create_app


class Memory:
    def __init__(self):
        self.files = {}
        self.calls = []
        self.bodies = []

    def put_object(self, Key, Body, ContentType, IfNoneMatch, **kw):
        assert IfNoneMatch == "*"
        self.calls.append(("PUT", Key))
        if Key in self.files:
            raise ClientError(
                {
                    "Error": {"Code": "PreconditionFailed"},
                    "ResponseMetadata": {"HTTPStatusCode": 412},
                },
                "PutObject",
            )
        self.files[Key] = (Body if isinstance(Body, bytes) else Body.read(), ContentType)

    def head_object(self, Key, **kw):
        self.calls.append(("HEAD", Key))
        if Key not in self.files:
            raise ClientError({"Error": {"Code": "404"}}, "HeadObject")
        return {"ContentLength": len(self.files[Key][0])}

    def get_object(self, Key, Range=None, **kw):
        self.calls.append(("GET", Key, Range))
        if Key not in self.files:
            raise ClientError({"Error": {"Code": "NoSuchKey"}}, "GetObject")
        data, mime = self.files[Key]
        result = {"ContentType": mime}
        if Range:
            result["ContentRange"] = f"bytes {Range[6:]}/{len(data)}"
            start, end = map(int, Range[6:].split("-"))
            data = data[start : end + 1]
        body = io.BytesIO(data)
        self.bodies.append(body)
        return dict(result, Body=body, ContentLength=len(data))

    def delete_object(self, Key, **kw):
        self.calls.append(("DELETE", Key))
        self.files.pop(Key, None)


@pytest.fixture
def memory(monkeypatch):
    client = Memory()
    monkeypatch.setattr(S3, "client", lambda self: client)
    return client


@pytest.fixture
def backend(monkeypatch, engine):
    def setup(cfg):
        for name in ("sns", "advertiser", "admin"):
            conf = import_module(f"tmi_{name}.core.config").settings
            monkeypatch.setattr(conf, "storage_backend", "s3")
            monkeypatch.setattr(conf, "s3", cfg)
        instance = create_app()
        instance.dependency_overrides.update(app.dependency_overrides)
        return instance

    return setup


@pytest.fixture
def public(backend, memory):
    cfg = S3("http://127.0.0.1:1", "mock-test", "us-east-1", "", "")
    with TestClient(backend(cfg)) as api:
        yield api


@pytest.fixture
def minio(tmp_path, monkeypatch):
    """명시한 로컬 실행 파일만 사용. 외부 endpoint·버킷·자격 증명은 사용하지 않는다."""
    binary = os.getenv("TMI_TEST_MINIO_BIN")
    if not binary:
        pytest.skip("격리 MinIO 실행 파일 미지정")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        address = f"127.0.0.1:{sock.getsockname()[1]}"
    access, secret = secrets.token_hex(12), secrets.token_hex(24)
    cfg = S3("http://" + address, "test-" + secrets.token_hex(10), "us-east-1", access, secret)
    for key, value in {
        "S3_ACCESS_KEY_ID": access,
        "S3_SECRET_ACCESS_KEY": secret,
        "S3_REGION": cfg.region,
    }.items():
        monkeypatch.setenv(key, value)
    monkeypatch.delenv("S3_CA_BUNDLE", raising=False)
    env = dict(
        HOME=str(tmp_path),
        MINIO_BROWSER="off",
        MINIO_UPDATE="off",
        MINIO_ROOT_USER=access,
        MINIO_ROOT_PASSWORD=secret,
    )
    with subprocess.Popen(
        [binary, "server", "--address", address, str(tmp_path / "data")],
        env=env,
        cwd=tmp_path,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    ) as proc:
        try:
            for _ in range(150):
                assert proc.poll() is None
                try:
                    with build_opener(ProxyHandler({})).open(
                        cfg.endpoint + "/minio/health/ready", timeout=1
                    ):
                        break
                except OSError:
                    time.sleep(0.1)
            else:
                pytest.fail("격리 MinIO 기동 실패")
            cfg.client().create_bucket(Bucket=cfg.bucket)
            yield cfg
        finally:
            proc.terminate()
            try:
                proc.wait(10)
            except subprocess.TimeoutExpired:
                proc.kill()
