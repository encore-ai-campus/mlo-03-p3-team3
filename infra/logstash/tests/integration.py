"""루프백 전용 HTTPS ES에 임시 인덱스를 만들어 실제 Logstash 출력을 비교한다."""

import base64
import http.client
import json
import os
import re
import ssl
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

from filter import invalid
from runtime import KINDS, MAPPING, example, line, logstash, read_lines, source


class Elasticsearch:
    def __init__(self):
        folder = Path(os.environ["ES_TEST_DIR"])
        self.url = (folder / "url").read_text().strip()
        if not re.fullmatch(r"https://127\.0\.0\.1:[0-9]{1,5}", self.url):
            raise ValueError("격리된 루프백 ES만 허용")
        self.ca = folder / "files/http.crt"
        self.password = (folder / "password").read_text().strip()
        self.context = ssl.create_default_context(cafile=self.ca)
        token = base64.b64encode(f"tmi_logstash:{self.password}".encode()).decode()
        self.headers = {
            "Authorization": f"Basic {token}",
            "Content-Type": "application/json",
        }
        auth = self.request("GET", "_security/_authenticate")
        assert auth["username"] == "tmi_logstash" and auth["roles"] == ["ls05"]

    def request(self, method, path, body=None, missing_ok=False):
        conn = http.client.HTTPSConnection(
            "127.0.0.1", int(self.url.split(":")[-1]), context=self.context, timeout=8
        )
        try:
            conn.request(
                method,
                "/" + path,
                json.dumps(body) if body is not None else None,
                self.headers,
            )
            response = conn.getresponse()
            if response.status == 404 and missing_ok:
                return None
            if response.status != 200:
                raise RuntimeError(f"{method} {path} HTTP {response.status}")
            return json.load(response)
        finally:
            conn.close()

    @contextmanager
    def temporary_index(self, broken=False):
        index = "tmi-posts-test-ls05-" + uuid.uuid4().hex
        rights = [
            "read",
            "write",
            "create_index",
            "view_index_metadata",
            "delete_index",
        ]
        allowed = self.request(
            "POST",
            "_security/user/_has_privileges",
            {
                "cluster": ["monitor"],
                "index": [{"names": [index], "privileges": rights}],
            },
        )
        assert allowed["has_all_requested"]
        mapping = json.loads(MAPPING.read_text())
        if broken:
            mapping["mappings"]["properties"]["title"] = {"type": "long"}
        assert self.request("GET", index, missing_ok=True) is None
        created = self.request("PUT", index, mapping)
        assert created["acknowledged"] and created["index"] == index
        print("created", index, flush=True)
        info = self.request("GET", index)[index]
        identity = info["settings"]["index"]["uuid"]
        try:
            assert not info["aliases"]
            yield index
        finally:
            current = self.request("GET", index)[index]
            if current["settings"]["index"]["uuid"] != identity or current["aliases"]:
                raise RuntimeError("대상이 바뀌어 정리 중단")
            assert self.request("DELETE", index)["acknowledged"]
            assert self.request("GET", index, missing_ok=True) is None
            print("removed", index, flush=True)


def wait_until(test, timeout=45):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = test()
        if result:
            return result
        time.sleep(0.3)
    raise TimeoutError(test.__name__)


def send(proc, data):
    proc.stdin.write(line(data))
    proc.stdin.flush()


def search(es, index, field=None, phrase=None, active=True):
    filters = [{"term": {"status": "active"}}] if active else []
    if field:
        filters.append({"match_phrase": {field: {"query": phrase, "slop": 0}}})
    body = {
        "_source": False,
        "version": True,
        "track_total_hits": True,
        "query": {"bool": {"filter": filters}},
        "sort": [{"created_at": "desc"}, {"post_id": "desc"}],
    }
    hits = es.request("POST", index + "/_search", body)["hits"]
    assert hits["total"]["value"] == len(hits["hits"])
    return [(item["_id"], item["_version"]) for item in hits["hits"]]


def validate(es, index, data):
    key = str(data["aggregate_id"])
    seq = data["event_seq"]
    expected = [(key, seq)]
    wait_until(lambda: search(es, index, active=False) == expected)
    doc = es.request("GET", index + "/_doc/" + key)
    assert (doc["_id"], doc["_version"], doc["_source"]) == (key, seq, source(data))
    visible = data["payload"]["status"] == "active"
    for field, text in (("title", "겨울"), ("content", "다녀")):
        assert search(es, index, field, text) == (expected if visible else [])
    assert search(es, index) == (expected if visible else [])
    print("PASS", key, seq, doc["_source"]["status"], len(doc["_source"]), flush=True)
    return doc["_seq_no"]


def lifecycle(es, index, root, proc):
    for kind in KINDS[:5]:
        data = example(kind)
        send(proc, data)
        before = validate(es, index, data)

    for kind in ("updated", "created", "restored"):
        older = example(kind)
        send(proc, older)
        # 409 응답과 최신 삭제 상태를 모두 확인한다.
        wait_until(
            lambda older=older: (
                f"current version [10485] is higher than the one provided [{older['event_seq']}]"
                in (root / "console").read_text()
            )
        )
        assert validate(es, index, data) == before
        print("PASS 409", older["event_seq"], flush=True)

    for _ in range(2):
        send(proc, data)
        wait_until(
            lambda before=before: (
                es.request("GET", index + "/_doc/50605")["_seq_no"] > before
            )
        )
        before = validate(es, index, data)
    print("PASS duplicate x2", flush=True)


def captured(es, index, proc):
    data = example("captured")
    send(proc, data)
    validate(es, index, data)
    for key in (50606, 50607, 50608):
        post = example("created")
        post["aggregate_id"] = post["payload"]["post_id"] = key
        post["payload"].update(title="한글 TmI C++ 123", content="특수 #바다_% 🚀")
        if key == 50606:
            post["payload"]["created_at"] = "2026-12-23T02:00:00.001Z"
        send(proc, post)
    order = [(str(key), 10481) for key in (50606, 50608, 50607)]
    wait_until(lambda: len(search(es, index)) == 4)
    assert search(es, index) == order + [("50605", 10486)]
    for field, term in (
        ("title", "한글"),
        ("title", "tMI"),
        ("title", "++"),
        ("content", "#바다_%"),
        ("content", " 🚀"),
    ):
        assert search(es, index, field, term) == order, term
    assert search(es, index, "title", "한글 C++") == []
    print("PASS captured, match_phrase, sort and ties", flush=True)


def verify(root):
    es = Elasticsearch()
    print("ES", es.request("GET", "")["version"]["number"], flush=True)
    for name in ("lifecycle", "captured", "mapping"):
        folder = root / name
        folder.mkdir()
        with es.temporary_index(broken=name == "mapping") as index:
            with logstash(
                folder, index=index, url=es.url, ca=es.ca, password=es.password
            ) as proc:
                if name == "lifecycle":
                    lifecycle(es, index, folder, proc)
                elif name == "captured":
                    captured(es, index, proc)
                    proc.stdin.writelines(row for row, _ in invalid())
                else:
                    send(proc, example("created"))
                    proc.stdin.write('50605|[{"secret":"NEVER_LOG"}]\n')
            if name == "captured":
                assert len(search(es, index, active=False)) == 4
                rejects = read_lines(folder / "failed.jsonl")
                assert [row["code"] for row in rejects] == [
                    code for _, code in invalid()
                ]
                assert es.request("GET", index + "/_doc/50605")["_version"] == 10486
                assert "NEVER_LOG" not in (folder / "console").read_text()
                print("PASS all invalid inputs isolated", flush=True)
            if name == "mapping":
                assert not search(es, index, active=False)
                assert read_lines(folder / "failed.jsonl")[0]["code"] == "object"
                segments = list((folder / "dlq").rglob("*.log"))
                dlq = b"".join(p.read_bytes() for p in segments)
                assert b"400" in dlq and b"document_parsing_exception" in dlq
                print("PASS mapping 400 DLQ + invalid input isolated", flush=True)
