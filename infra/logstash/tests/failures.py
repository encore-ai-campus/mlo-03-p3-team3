"""격리 HTTPS 모의 서버와 실제 Logstash로 HTTP 오류 및 디스크 큐 복구를 검증한다."""

import base64
import gzip
import json
import secrets
import socket
import ssl
import subprocess
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from integration import send, wait_until
from runtime import example, logstash, source


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def respond(self, status, body):
        raw = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("X-Elastic-Product", "Elasticsearch")
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        if self.command != "HEAD":
            try:
                self.wfile.write(raw)
            except OSError:
                pass

    def handle_request(self):
        if self.headers.get("Authorization") != self.server.auth:
            self.server.denied.set()
            self.respond(401, {"error": "unauthorized"})
            return
        if "_bulk" not in self.path:
            self.respond(
                200,
                {
                    "license": {"status": "active", "type": "basic"},
                    "version": {"number": "9.6.0", "build_flavor": "default"},
                    "tagline": "You Know, for Search",
                },
            )
            return
        raw = self.rfile.read(int(self.headers["Content-Length"]))
        if self.headers.get("Content-Encoding") == "gzip":
            raw = gzip.decompress(raw)
        rows = [json.loads(row) for row in raw.splitlines()]
        items = []
        for action, doc in zip(rows[::2], rows[1::2], strict=True):
            meta = action["index"]
            self.server.requests.append((meta, doc))
            if self.server.block:
                self.server.release.wait(timeout=60)
                return
            status = self.server.statuses.get(doc["post_id"], 201)
            result = {"status": status, "_id": meta["_id"], "_index": meta["_index"]}
            if status != 201:
                result["error"] = {
                    "type": "test_exception",
                    "reason": f"fixture_{status}",
                }
            items.append({"index": result})
        self.respond(
            200,
            {"errors": any(i["index"]["status"] > 299 for i in items), "items": items},
        )

    do_GET = do_HEAD = do_POST = do_PUT = handle_request


def verify(root):
    cert, key = root / "cert.pem", root / "test.key"
    subprocess.run(
        [
            "openssl",
            "req",
            "-newkey",
            "rsa:2048",
            "-x509",
            "-days",
            "1",
            "-nodes",
            "-subj",
            "/CN=localhost",
            "-addext",
            "subjectAltName=IP:127.0.0.1",
            "-keyout",
            key,
            "-out",
            cert,
        ],
        check=True,
        stderr=subprocess.DEVNULL,
    )
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(cert, key)
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        server.socket = tls.wrap_socket(server.socket, server_side=True)
        server.requests = []
        server.statuses = {}
        server.block = False
        server.release = threading.Event()
        server.denied = threading.Event()
        password = secrets.token_hex()
        server.auth = (
            "Basic " + base64.b64encode(f"tmi_logstash:{password}".encode()).decode()
        )
        threading.Thread(target=server.serve_forever, daemon=True).start()
        options = {
            "url": f"https://127.0.0.1:{server.server_port}",
            "ca": cert,
            "password": password,
            "index": "tmi-posts-test-ls05-" + uuid.uuid4().hex,
            "simulate": True,
        }
        try:
            errors(root, server, options)
            recovery(root, server, options)
        finally:
            server.release.set()
            server.shutdown()


def errors(root, server, options):
    for name in ("refused", "unauthorized", "bulk"):
        folder = root / name
        folder.mkdir()
        params = options.copy()
        with socket.socket() as unused:
            if name == "refused":
                unused.bind(("127.0.0.1", 0))
                params["url"] = f"https://127.0.0.1:{unused.getsockname()[1]}"
            if name == "unauthorized":
                params["password"] = secrets.token_hex()
            with logstash(folder, **params) as proc:
                if name == "bulk":
                    for status in (400, 404, 409):
                        data = example("created")
                        data["aggregate_id"] = data["payload"]["post_id"] = status
                        server.statuses[status] = status
                        send(proc, data)
                else:
                    # 수신하지 않는 포트는 Linux에서 거절되고 macOS에서는 연결 시도가
                    # 만료될 수 있다. 연결 후의 응답 지연과 구별한다.
                    messages = (
                        ("code: 401",)
                        if name == "unauthorized"
                        else (
                            "connection refused",
                            "operation timed out (connect failed)",
                        )
                    )
                    wait_until(
                        lambda expected=messages, directory=folder: any(
                            text in (directory / "console").read_text().lower()
                            for text in expected
                        )
                    )
                    if name == "unauthorized":
                        assert server.denied.is_set()
                    assert not server.requests
                    if proc.poll() is None:
                        proc.kill()
                        assert proc.wait(timeout=10) == -9
            if name != "bulk":
                print("PASS mock", name, flush=True)
    assert len(server.requests) == 3
    dlq = b"".join(path.read_bytes() for path in (folder / "dlq").rglob("*.log"))
    assert b"fixture_400" in dlq and b"fixture_404" in dlq and b"fixture_409" not in dlq
    assert "fixture_409" in (folder / "console").read_text()
    print("PASS DLQ 400 + 404, conflict 409 dropped", flush=True)


def recovery(root, server, options):
    folder = root / "restart"
    folder.mkdir()
    server.block = True
    server.requests.clear()
    data = example("updated")
    with logstash(folder, persisted=True, **options) as proc:
        send(proc, data)
        wait_until(lambda: len(server.requests) >= 2)
        assert "timed out" in (folder / "console").read_text().lower()
        assert any((folder / "queue").rglob("page.*"))
        proc.kill()
        assert proc.wait(timeout=10) == -9
    # 첫 실행의 응답을 보내지 않는다. 같은 전용 큐로 두 번째 실행에는 입력이 없다.
    server.release.set()
    server.block = False
    server.requests.clear()
    with logstash(folder, persisted=True, **options):
        wait_until(lambda: server.requests)
    assert len(server.requests) == 1
    meta, doc = server.requests[0]
    assert doc == source(data) and meta["_id"] == "50605"
    assert int(meta["version"]) == 10482 and meta["version_type"] == "external_gte"
    print(
        "PASS timeout, retry, PQ replay after forced test process restart", flush=True
    )
