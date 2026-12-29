#!/usr/bin/env bash
# 로컬 시험용 HTTPS ES를 생성한다. 공유 서버에서 실행하지 않는다.
set -euo pipefail
umask 077
dir=$(mktemp -d "${TMPDIR:-/tmp}/tmi-es.XXXXXXXX")
cd "$dir"
name="tmi-ls05-$(openssl rand -hex 8)"
container_id=
cleanup_failed_start() {
  if [[ -n "$container_id" ]]; then
    docker rm -fv "$container_id" >/dev/null
  fi
  rm -f -- files/http.crt files/http.key files/roles.yml files/users files/users_roles password url container
  rmdir files "$dir"
}
mkdir files
trap cleanup_failed_start EXIT
openssl rand -hex 24 > password
htpasswd -niB tmi_logstash < password > files/users
echo 'ls05:tmi_logstash' > files/users_roles
cat > files/roles.yml <<'YAML'
ls05:
  cluster: [monitor]
  indices:
    - names: ['tmi-posts-test-ls05-*']
      privileges: [read, write, create_index, delete_index, view_index_metadata]
YAML
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj '/CN=localhost' \
  -addext 'subjectAltName=IP:127.0.0.1,DNS:localhost' \
  -keyout files/http.key -out files/http.crt 2>/dev/null
# 격리 경로 안의 합성 시험 설정만 컨테이너의 elasticsearch UID에 전달한다.
container_id=$(docker create --name "$name" --memory 1600m --cpus 2 -p 127.0.0.1::9200 \
  -e discovery.type=single-node -e xpack.security.enabled=true \
  -e xpack.security.autoconfiguration.enabled=false \
  -e xpack.security.http.ssl.enabled=true \
  -e xpack.security.http.ssl.certificate=http.crt \
  -e xpack.security.http.ssl.key=http.key \
  -e action.auto_create_index=false \
  -e 'ES_JAVA_OPTS=-Xms512m -Xmx512m -XX:ActiveProcessorCount=2' \
  docker.elastic.co/elasticsearch/elasticsearch:9.6.0)
echo "$name" > container
# docker cp 기본 소유자(root), 컨테이너는 GID 0을 사용한다.
chmod 640 files/*
for file in files/*; do
  docker cp "$file" "$name:/usr/share/elasticsearch/config/"
done
docker start "$name" >/dev/null
port=$(docker port "$name" 9200/tcp | cut -d: -f2)
echo "https://127.0.0.1:$port" > url
echo "ES_TEST_DIR=$dir"
for attempt in {1..80}; do
  if [[ $(curl --cacert files/http.crt -so /dev/null -w '%{http_code}' "https://127.0.0.1:$port/" || true) = 401 ]]; then
    trap - EXIT
    echo "PASS HTTPS $name"
    exit 0
  fi
  sleep 1
done
echo "FAIL ES startup $name" >&2
exit 1
