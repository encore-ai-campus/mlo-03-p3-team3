#!/usr/bin/env bash
# 두 프록시의 설정 예제를 합성 값으로 검사한다. 운영 환경 파일은 읽지 않는다.
set -euo pipefail
cd "$(dirname "$0")"
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT

export SNS_HOST=www.example.test ADMIN_HOST=admin.example.test ADS_HOST=ads.example.test
export NGINX_1=192.0.2.1 NGINX_2=192.0.2.2 FASTAPI_1=192.0.2.3 FASTAPI_2=192.0.2.4
export TLS_PEM_PATH=/check/test.pem STATS_BIND=127.0.0.1
export NGINX_USER=nginx LEGACY_API_HOST=192.0.2.5

# 치환할 변수를 제한해 Nginx의 $uri, $host 등을 보존한다.
render() {
    local vars
    vars=$(sed -n 's/^\([A-Z0-9_]*\)=$/$\1/p' "$1")
    envsubst "$vars" < "$2" > "$3"
    if grep -q '\${[A-Z_]' "$3"; then
        echo "치환하지 못한 변수가 있습니다. $2" >&2
        exit 1
    fi
}

openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj "/CN=$SNS_HOST" \
    -keyout "$work/key" -out "$work/cert" 2>"$work/openssl.log" || {
    cat "$work/openssl.log" >&2
    exit 1
}
cat "$work/cert" "$work/key" > "$work/test.pem"
render .env.example haproxy.cfg.example "$work/haproxy.cfg"
docker run --rm --network none --user "$(id -u):$(id -g)" \
    -v "$work:/check:ro" --entrypoint haproxy haproxy:2.8-alpine -c -f /check/haproxy.cfg

cd ../nginx
mkdir "$work"/{conf.d,sites-enabled,snippets}
render .env.example nginx.conf.example "$work/nginx.conf"
cp snippets/tmi-media.conf.example "$work/snippets/tmi-media.conf"
for file in sites-available/tmi-*.conf.example; do
    name=${file##*/}
    render .env.example "$file" "$work/sites-enabled/${name%.example}"
done
for node in 1 2; do
    render .env.example "sites-available/default-$node.example" "$work/sites-enabled/default"
    echo "Nginx 기본 사이트 $node 검사"
    docker run --rm -i --network none \
        -e SNS_HOST -e ADMIN_HOST -e ADS_HOST \
        -v "$work/nginx.conf:/etc/nginx/nginx.conf:ro" \
        -v "$work/conf.d:/etc/nginx/conf.d:ro" \
        -v "$work/sites-enabled:/etc/nginx/sites-enabled:ro" \
        -v "$work/snippets:/etc/nginx/snippets:ro" \
        --entrypoint sh nginx:1.24 -eu <<'CHECK'
nginx -t
for site in html tmi-admin tmi-advertiser; do
    mkdir -p "/var/www/$site"
    echo "$site" > "/var/www/$site/index.html"
done
nginx
trap 'nginx -s quit' EXIT
request() {
    curl --noproxy '*' -fsS --max-time 3 -H "Host: $1" "http://127.0.0.1:$2$3"
}
for port in 8080 8081 8082; do
    case "$port" in
        8080) host=$SNS_HOST; root=html ;;
        8081) host=$ADMIN_HOST; root=tmi-admin ;;
        8082) host=$ADS_HOST; root=tmi-advertiser ;;
    esac
    test "$(request "$host" 80 /)" = "$root"
    test "$(request "$host" "$port" /nested/route)" = "$root"
    status=$(curl --noproxy '*' -sS --max-time 3 -o /dev/null -w '%{http_code}' \
        -H 'Host: unknown.example.test' "http://127.0.0.1:$port/")
    test "$status" = 404
    echo "$port $root OK"
done
CHECK
done
