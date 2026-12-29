"""공유 ES 전용 계정과 인덱스 설정을 읽는다. 문서 본문이나 인증값은 출력하지 않는다."""

import argparse
import base64
import getpass
import http.client
import json
import ssl
import sys
import uuid

HOST = "192.168.0.231"
CA = "/etc/logstash/certs/elasticsearch-http-ca.crt"
USER = "tmi_logstash"
NAMES = ("tmi-posts-v1", "tmi-posts-v2")


def cluster_metadata(query):
    """클러스터 monitor 권한이 있을 때 두 인덱스만 일회성으로 진단한다."""
    fields = (
        "mappings",
        "aliases",
        "settings.index.analysis",
        "settings.index.number_of_shards",
        "settings.index.number_of_replicas",
        "settings.index.refresh_interval",
    )
    mask = ",".join(f"metadata.indices.*.{field}" for field in fields)
    state = query(f"/_cluster/state/metadata/{','.join(NAMES)}?filter_path={mask}")
    return (state or {}).get("metadata", {}).get("indices", {})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--cluster-state",
        action="store_true",
        help="monitor 권한으로 두 인덱스의 상태 메타데이터만 1회 조회",
    )
    args = parser.parse_args()
    if not sys.stdin.isatty():
        sys.exit("비밀번호는 보안 터미널에서만 입력하세요.")
    inspect_es(getpass.getpass("ES tmi_logstash 암호 "), args.cluster_state)


def inspect_es(password, use_cluster_state):
    context = ssl.create_default_context(cafile=CA)
    token = base64.b64encode(f"{USER}:{password}".encode()).decode()
    headers = {"Authorization": f"Basic {token}", "Content-Type": "application/json"}

    def query(path, body=None):
        conn = http.client.HTTPSConnection(HOST, 9200, context=context, timeout=8)
        try:
            conn.request(
                "GET" if body is None else "POST",
                path,
                None if body is None else json.dumps(body),
                headers,
            )
            response = conn.getresponse()
            if response.status != 200:
                print("BLOCKED", path, response.status)
                return None
            return json.load(response)
        finally:
            conn.close()

    auth = query("/_security/_authenticate")
    if (
        not auth
        or auth["username"] != USER
        or not auth.get("enabled")
        or "superuser" in auth["roles"]
    ):
        sys.exit("전용 계정 확인 실패")
    print("authenticated", USER, auth["roles"])
    info = query("/")
    health = query("/_cluster/health")
    if info:
        print("version", info["version"]["number"])
    if health:
        print("health", health["status"], "nodes", health["number_of_nodes"])
    posts = query(f"/_cluster/health/{','.join(NAMES)}?level=indices")
    if posts:
        for name, status in posts.get("indices", {}).items():
            print(name, status["status"], "unassigned", status["unassigned_shards"])
    rights = query(
        "/_security/user/_has_privileges",
        {
            "cluster": ["monitor"],
            "index": [
                {
                    "names": [*NAMES, "tmi-posts-test-ls05-" + uuid.uuid4().hex],
                    "privileges": [
                        "view_index_metadata",
                        "read",
                        "create",
                        "create_doc",
                        "index",
                        "write",
                        "delete",
                        "create_index",
                        "delete_index",
                    ],
                }
            ],
        },
    )
    if rights:
        print("privileges", rights["cluster"], rights["index"])
    complete = bool(info and health and rights and posts)
    state = None
    if use_cluster_state:
        if not rights or not rights["cluster"].get("monitor"):
            sys.exit("클러스터 monitor 권한 확인 필요")
        state = cluster_metadata(query)
    for name in NAMES:
        index = state if state is not None else query("/" + name)
        if not index or name not in index:
            complete = False
            continue
        item = index[name]
        if not {"aliases", "settings", "mappings"} <= item.keys():
            complete = False
            continue
        settings = item["settings"]["index"]
        print(name, "aliases", list(item["aliases"]))
        print(
            {
                k: settings.get(k)
                for k in (
                    "number_of_shards",
                    "number_of_replicas",
                    "refresh_interval",
                    "analysis",
                )
            }
        )
        mappings = item["mappings"].get("_doc", item["mappings"])
        if "properties" not in mappings:
            complete = False
            continue
        print(
            "dynamic",
            mappings.get("dynamic", True),
            "properties",
            mappings["properties"],
        )
    if not complete:
        sys.exit("조회 권한 또는 인덱스 확인 필요")


if __name__ == "__main__":
    main()
