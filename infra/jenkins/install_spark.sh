#!/bin/bash
# Spark VM에 새 코드를 설치하고 켠다.
# Jenkins가 서버로 보내 root로 실행한다: install_spark.sh <묶음.tar.gz> <이 서버의 IP>
# 새 이미지를 다 만든 뒤에 바꿔 켜고, 작업이 Kafka와 DB에 닿지 못하면 이전 코드로 되돌린다.
set -Eeuo pipefail
archive=$1
host=$2

root=/opt/tmi-spark
releases=$root/releases
current=$root/current
settings=/etc/tmi-spark
# 처음 켜거나 체크포인트 번호를 올리면 Kafka에 남은 7일치를 읽은 뒤에 준비가 끝난다.
ready_seconds=${READY_SECONDS:-900}
watch_seconds=15

if [ "$(id -u)" != 0 ]; then echo "Run as root" >&2; exit 1; fi
if ! hostname -I | tr ' ' '\n' | grep -Fxq "$host"; then
    echo "SSH target does not match $host" >&2
    exit 1
fi
exec 9> /run/tmi-spark-install.lock
if ! flock -n 9; then echo "Another install is running" >&2; exit 1; fi
test -s "$archive"
for file in spark.env kafka-ca.pem; do
    if [ ! -s "$settings/$file" ]; then echo "$settings/$file is missing" >&2; exit 1; fi
done
release=$releases/$(basename "$archive" .tar.gz)
if [ -e "$release" ]; then echo "$release already exists" >&2; exit 1; fi

export SPARK_ENV_FILE=$settings/spark.env KAFKA_CA_PATH=$settings/kafka-ca.pem
compose() { # compose <릴리스 폴더> <명령...>
    local dir=$1
    shift
    SPARK_RELEASE=$(basename "$dir") docker compose -f "$dir/infra/spark/compose.yaml" "$@"
}

# 1. 돌고 있는 작업을 건드리지 않고 새 이미지를 만든다.
mkdir -p "$releases"
mkdir -m 755 "$release"
trap 'rm -rf -- "${release:?}"' ERR
tar --no-same-owner -xzf "$archive" -C "$release"
test -z "$(find "$release" -type l -print -quit)"
compose "$release" build --quiet

# 2. 바꿔 켠다. 체크포인트 볼륨은 그대로라 멈춘 곳부터 이어서 읽는다.
previous=$(readlink -f "$current" || true)

use() {
    ln -sfn "$1" "$current.next"
    mv -Tf "$current.next" "$current"
    compose "$1" up -d --no-build --remove-orphans
}
healthy() { # healthy <컨테이너>: 한 번도 다시 켜지지 않고 돌고 있다
    [ "$(docker inspect -f '{{.State.Status}} {{.RestartCount}}' "$1")" = "running 0" ]
}
steady() {
    local service id deadline
    for service in $(compose "$1" config --services); do
        id=$(compose "$1" ps -aq "$service")
        deadline=$((SECONDS + ready_seconds))
        until [ "$(docker logs "$id" 2>&1 | grep -cx ready)" != 0 ]; do
            if ! healthy "$id" || [ "$SECONDS" -ge "$deadline" ]; then
                echo "$service does not get ready" >&2
                docker logs --tail 15 "$id" >&2
                return 1
            fi
            sleep 3
        done
    done
    sleep "$watch_seconds"
    for id in $(compose "$1" ps -aq); do
        if ! healthy "$id"; then docker logs --tail 15 "$id" >&2; return 1; fi
    done
}
rollback() {
    trap - ERR
    set +e
    # 체크포인트 볼륨은 남는다. 폴더를 지워야 접속 정보를 고친 뒤 같은 커밋을 다시 설치할 수 있다.
    compose "$release" down
    rm -rf -- "$current.next" "${release:?}"
    if [ ! -d "$previous" ]; then
        rm -f -- "$current"
        echo "Nothing to go back to. Spark is off on $host." >&2
        exit 1
    fi
    echo "Restoring $previous" >&2
    use "$previous"
    if steady "$previous"; then echo "$host restored" >&2; else echo "Restore failed. Check $host now." >&2; fi
    exit 1
}
trap rollback ERR
use "$release"
steady "$release"
trap - ERR
echo "$host OK $(basename "$release")"
