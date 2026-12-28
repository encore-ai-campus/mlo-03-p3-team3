#!/bin/bash
# Spark VM에 새 코드를 설치하고 켠다.
# Jenkins가 서버로 보내 root로 실행한다: install_spark.sh <묶음.tar.gz> <이 서버의 IP>
# 작업이 Kafka와 DB에 닿지 못하면 이전 코드로 되돌린다. Java와 Spark는 prepare_vm.sh가 먼저 설치한다.
set -Eeuo pipefail
archive=$1
host=$2

root=/opt/tmi-spark
releases=$root/releases
current=$root/current
python=$root/.venv/bin/python
settings=/etc/tmi-spark
unit=tmi-spark@.service
# data-pipelines/transforms의 파일 이름. 작업을 더하면 여기에 적는다.
jobs=(post_surge)
# 처음 켜거나 체크포인트 번호를 올리면 Kafka에 남은 7일치를 읽은 뒤에 준비가 끝난다.
ready_seconds=${READY_SECONDS:-900}
# RestartSec(10초)보다 길게 봐야 꺼졌다가 다시 켜지는 것을 잡는다.
watch_seconds=15

if [ "$(id -u)" != 0 ]; then echo "Run as root" >&2; exit 1; fi
if ! hostname -I | tr ' ' '\n' | grep -Fxq "$host"; then
    echo "SSH target does not match $host" >&2
    exit 1
fi
exec 9> /run/tmi-spark-install.lock
if ! flock -n 9; then echo "Another install is running" >&2; exit 1; fi
test -s "$archive"
if [ ! -x /opt/spark/bin/spark-submit ] || [ ! -x "$python" ]; then echo "Run prepare_vm.sh first" >&2; exit 1; fi
for file in spark.env kafka-ca.pem; do
    if [ ! -s "$settings/$file" ]; then echo "$settings/$file is missing" >&2; exit 1; fi
done
release=$releases/$(basename "$archive" .tar.gz)
if [ -e "$release" ]; then echo "$release already exists" >&2; exit 1; fi

# 1. 돌고 있는 작업을 건드리지 않고 새 코드를 풀어 불러오기까지 확인한다.
mkdir -p "$releases"
mkdir -m 755 "$release"
trap 'rm -rf -- "${release:?}"' ERR
tar --no-same-owner -xzf "$archive" -C "$release"
test -z "$(find "$release" -type l -print -quit)"
chmod -R a+rX "$release"
test -f "$release/infra/systemd/$unit"
for job in "${jobs[@]}"; do
    "$python" -B -c 'import runpy, sys; runpy.run_path(sys.argv[1], run_name="preflight")' \
        "$release/data-pipelines/transforms/$job.py"
done

# 2. 바꿔 켠다. 체크포인트는 /var/lib/tmi-spark에 그대로라 멈춘 곳부터 이어서 읽는다.
# 처음 설치할 때는 current가 없다. -f는 없는 경로도 돌려주므로 -e를 쓴다.
previous=$(readlink -e "$current" || true)

stop() { for job in "${jobs[@]}"; do systemctl stop "tmi-spark@$job" 2>/dev/null || true; done; }
use() {
    stop
    install -m 644 "$1/infra/systemd/$unit" "/etc/systemd/system/$unit"
    systemctl daemon-reload
    ln -sfn "$1" "$current.next"
    mv -Tf "$current.next" "$current"
    for job in "${jobs[@]}"; do
        systemctl reset-failed "tmi-spark@$job" 2>/dev/null || true
        systemctl enable --quiet "tmi-spark@$job"
        systemctl start "tmi-spark@$job"
    done
}
healthy() { # healthy <작업>: 한 번도 다시 켜지지 않고 돌고 있다
    [ "$(systemctl is-active "tmi-spark@$1")" = active ] &&
        [ "$(systemctl show -p NRestarts --value "tmi-spark@$1")" = 0 ]
}
logs() { # logs <작업>: 이번에 켠 뒤의 기록만
    journalctl -q --no-pager -o cat "_SYSTEMD_INVOCATION_ID=$(systemctl show -p InvocationID --value "tmi-spark@$1")"
}
failed() { echo "$1 $2" >&2; journalctl -u "tmi-spark@$1" -n 15 --no-pager -o cat >&2; return 1; }
steady() {
    local job deadline
    for job in "${jobs[@]}"; do
        deadline=$((SECONDS + ready_seconds))
        until [ "$(logs "$job" | grep -cx ready)" != 0 ]; do
            if ! healthy "$job" || [ "$SECONDS" -ge "$deadline" ]; then failed "$job" "does not get ready"; return 1; fi
            sleep 3
        done
    done
    sleep "$watch_seconds"
    for job in "${jobs[@]}"; do healthy "$job" || { failed "$job" "does not stay up"; return 1; }; done
}
rollback() {
    trap - ERR
    set +e
    stop
    rm -f -- "$current.next"
    if [ ! -d "$previous" ]; then
        for job in "${jobs[@]}"; do systemctl disable --quiet "tmi-spark@$job"; done
        rm -f -- "$current" "/etc/systemd/system/$unit"
        systemctl daemon-reload
        rm -rf -- "${release:?}"
        echo "Nothing to go back to. Spark is off on $host." >&2
        exit 1
    fi
    echo "Restoring $previous" >&2
    use "$previous"
    # 폴더를 지워야 접속 정보를 고친 뒤 같은 커밋을 다시 설치할 수 있다.
    rm -rf -- "${release:?}"
    if steady; then echo "$host restored" >&2; else echo "Restore failed. Check $host now." >&2; fi
    exit 1
}
trap rollback ERR
use "$release"
steady
trap - ERR
echo "$host OK $(basename "$release")"
