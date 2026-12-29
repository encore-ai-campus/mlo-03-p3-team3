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

sed 's/#S3# //' "$work/haproxy.cfg" > "$work/haproxy-s3.cfg"
docker run --rm --network none --user "$(id -u):$(id -g)" \
    -v "$work:/check:ro" --entrypoint haproxy haproxy:2.8-alpine -c -f /check/haproxy-s3.cfg

# 외부 네트워크가 없는 한 네임스페이스에서 실제 HTTPS 분기와 헤더 제거를 확인한다.
# 합성 upstream은 SNS(8000)에서만 이미지와 동영상을 제공한다.
(
    sed -e 's/192\.0\.2\.4:/127.0.0.1:/g' -e 's/192\.0\.2\.3:/127.0.0.2:/g' \
        "$work/haproxy-s3.cfg" > "$work/isolated.cfg"
    cat > "$work/upstream.conf" <<'UPSTREAM'
server {
    listen 127.0.0.1:8000;
    location = /api/health { return 200 "ok"; }
    location /media/ {
        if ($http_cookie) { return 403; }
        if ($http_authorization) { return 403; }
        if ($http_proxy_authorization) { return 403; }
        root /tmp;
        types { image/webp webp; video/mp4 mp4; }
    }
}
UPSTREAM
    upstream=$(docker run --rm -d --network none \
        -v "$work/upstream.conf:/etc/nginx/conf.d/default.conf:ro" \
        --entrypoint sh nginx:1.24 -ec 'mkdir /tmp/media
            printf RIFFtest > /tmp/media/a.webp
            printf 12345678 > /tmp/media/a.mp4
            exec nginx -g "daemon off;"')
    trap 'docker stop "$upstream" >/dev/null' EXIT
    proxy=$(docker run --rm -d --network "container:$upstream" \
        -v "$work:/check:ro" --entrypoint haproxy haproxy:2.8-alpine -db -f /check/isolated.cfg)
    trap 'docker stop "$proxy" "$upstream" >/dev/null' EXIT
    docker exec -i -e SNS_HOST -e ADMIN_HOST -e ADS_HOST "$upstream" sh -eu <<'HTTP'
request() {
    curl --noproxy '*' -ks --max-time 3 --retry 4 --retry-connrefused \
        -H "Host: $1" -H 'Cookie: test=sample' -H 'Authorization: test' \
        -H 'Proxy-Authorization: test' -w ':%{http_code}:%{content_type}' \
        "https://127.0.0.1/media/$2" ${3:+"$3"}
}
for host in "$SNS_HOST" "$ADMIN_HOST" "$ADS_HOST"; do
    test "$(request "$host" a.webp)" = "RIFFtest:200:image/webp"
    test "$(request "$host" a.mp4 -r0-3)" = "1234:206:video/mp4"
    echo "$host HTTPS WebP/MP4 OK"
done
test "$(request unknown.example.test a.webp | tail -1 | cut -d: -f2)" = 404
HTTP
)

cd ../nginx
mkdir "$work"/{conf.d,sites-enabled,snippets}
render .env.example nginx.conf.example "$work/nginx.conf"

for file in sites-available/tmi-*.conf.example; do
    name=${file##*/}
    render .env.example "$file" "$work/sites-enabled/${name%.example}"
done
check_sites() {
    local mode=$1 snippet node
    snippet=tmi-media
    if [ "$mode" = s3 ]; then snippet=tmi-media-s3; fi
    cp "snippets/$snippet.conf.example" "$work/snippets/tmi-media.conf"
    for node in 1 2; do
        render .env.example "sites-available/default-$node.example" "$work/sites-enabled/default"
        echo "Nginx 기본 사이트 $node 검사"
        docker run --rm -i --network none \
            -e SNS_HOST -e ADMIN_HOST -e ADS_HOST -e mode="$mode" \
            -v "$work/nginx.conf:/etc/nginx/nginx.conf:ro" \
            -v "$work/conf.d:/etc/nginx/conf.d:ro" \
            -v "$work/sites-enabled:/etc/nginx/sites-enabled:ro" \
            -v "$work/snippets:/etc/nginx/snippets:ro" \
            --entrypoint sh nginx:1.24 -eu <<'CHECK'
nginx -t
mkdir -p /srv/tmi/media/posts /srv/tmi/media/chat
printf test > /srv/tmi/media/posts/a.webp
printf private > /srv/tmi/media/chat/a.webp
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
    for direct in 80 "$port"; do
        base="http://127.0.0.1:$direct/media"
        for key in chat/a.webp posts/a.webp; do
            actual=$(curl --noproxy '*' -sS -o /dev/null -w '%{http_code}:%{content_type}' -H "Host: $host" "$base/$key")
            if [ "$mode:$key" = local:posts/a.webp ]; then
                test "$actual" = "200:image/webp"
            else
                test "${actual%%:*}" = 404
            fi
        done
    done
    echo "$mode $port $root OK"
done
CHECK
    done
}
check_sites local
check_sites s3
