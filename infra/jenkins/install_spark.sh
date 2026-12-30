#!/bin/bash
# gateway VM에 Spark 작업의 새 코드를 설치하고 켠다. 계산은 클러스터의 워커가 한다.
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
# data-pipelines/transforms의 파일 이름. 작업을 더하면 여기에 적는다.
# streams는 항상 켜 두고, batches는 tmi-spark-batch@<작업>.timer가 정해진 시각에 실행한다.
unit=tmi-spark-cluster@.service streams=(usage_hourly abuse_watch post_surge) batches=(members_daily content_hourly trend_daily lake_daily usage_daily db_daily ad_mart member_retention feed_daily creator_weekly feed_ranking)
# 이 VM에 넣을 systemd 파일
units=("$unit" tmi-spark-batch@.service)
timers=()
for job in "${batches[@]}"; do timers+=("tmi-spark-batch@$job.timer"); done
units+=("${timers[@]}")
service() { echo "${unit%.service}$1"; } # 작업의 서비스 이름: tmi-spark-cluster@post_surge
# 첫 묶음을 읽어 저장하면 준비가 끝난다. Spark가 켜지는 시간까지 넉넉히 기다린다.
ready_seconds=${READY_SECONDS:-900}
# RestartSec(10초)보다 길게 봐야 꺼졌다가 다시 켜지는 것을 잡는다.
watch_seconds=15

if [ "$(id -u)" != 0 ]; then echo "Run as root" >&2; exit 1; fi
if [ "${VM_NAME:-$(hostname)}" != gateway ]; then echo "This VM is $(hostname), not gateway" >&2; exit 1; fi
if ! hostname -I | tr ' ' '\n' | grep -Fxq "$host"; then
    echo "SSH target does not match $host" >&2
    exit 1
fi
exec 9> /run/tmi-spark-install.lock
if ! flock -n 9; then echo "Another install is running" >&2; exit 1; fi
test -s "$archive"
if [ ! -x /opt/spark/bin/spark-submit ] || [ ! -x "$python" ]; then echo "Run prepare_vm.sh first" >&2; exit 1; fi
if [ ! -s "$settings/spark.env" ]; then echo "$settings/spark.env is missing" >&2; exit 1; fi
# 인증서를 쓰는 Kafka일 때만 spark.env에 경로가 있다.
ca=$(sed -n 's/^KAFKA_CA_FILE=//p' "$settings/spark.env" | tail -n 1 | tr -d "\"'\r")
if [ -n "$ca" ] && [ ! -s "$ca" ]; then echo "$ca is missing" >&2; exit 1; fi
release=$releases/$(basename "$archive" .tar.gz)
if [ -e "$release" ]; then echo "$release already exists" >&2; exit 1; fi

# 1. 돌고 있는 작업을 건드리지 않고 새 코드를 풀어 불러오기까지 확인한다.
mkdir -p "$releases"
mkdir -m 755 "$release"
trap 'rm -rf -- "${release:?}"' ERR
tar --no-same-owner -xzf "$archive" -C "$release"
test -z "$(find "$release" -type l -print -quit)"
chmod -R a+rX "$release"
for file in "${units[@]}"; do test -f "$release/infra/systemd/$file"; done
for job in "${streams[@]}" "${batches[@]}"; do
    # 작업끼리 함께 쓰는 파일도 같은 폴더에서 찾는다.
    PYTHONPATH=$release/data-pipelines/transforms "$python" -B \
        -c 'import runpy, sys; runpy.run_path(sys.argv[1], run_name="preflight")' \
        "$release/data-pipelines/transforms/$job.py"
done

# 2. 바꿔 켠다. 체크포인트는 HDFS에 그대로라 멈춘 곳부터 이어서 읽는다.
# 처음 설치할 때는 current가 없다. -f는 없는 경로도 돌려주므로 -e를 쓴다.
previous=$(readlink -e "$current" || true)
# 되돌릴 때는 전에 켜 두던 작업만 다시 켠다. 이번에 더한 작업이 실패해도 나머지는 돌아온다.
before=()
for job in "${streams[@]}"; do
    if systemctl is-enabled --quiet "$(service "$job")" 2>/dev/null; then before+=("$job"); fi
done

# 돌고 있는 배치는 끝까지 둔다. 이미 읽은 코드로 끝나고, 다음부터 새 코드를 쓴다.
stop() { for job in "${streams[@]}"; do systemctl stop "$(service "$job")" 2>/dev/null || true; done; }
use() {
    local file name
    stop
    # 되돌릴 때 이전 코드에 없던 배치는 끈다.
    for name in "${timers[@]}"; do
        [ -f "$1/infra/systemd/$name" ] || systemctl disable --now --quiet "$name" 2>/dev/null || true
    done
    for file in "${units[@]}"; do
        if [ -f "$1/infra/systemd/$file" ]; then
            install -m 644 "$1/infra/systemd/$file" "/etc/systemd/system/$file"
        else
            rm -f -- "/etc/systemd/system/$file"
        fi
    done
    systemctl daemon-reload
    ln -sfn "$1" "$current.next"
    mv -Tf "$current.next" "$current"
    for job in "${streams[@]}"; do
        name=$(service "$job")
        systemctl reset-failed "$name" 2>/dev/null || true
        systemctl enable --quiet "$name"
        systemctl start "$name"
    done
}
schedule() { for name in "${timers[@]}"; do [ ! -f "/etc/systemd/system/$name" ] || systemctl enable --now --quiet "$name"; done; }
healthy() { # healthy <작업>: 한 번도 다시 켜지지 않고 돌고 있다
    [ "$(systemctl is-active "$(service "$1")")" = active ] &&
        [ "$(systemctl show -p NRestarts --value "$(service "$1")")" = 0 ]
}
logs() { # logs <작업>: 이번에 켠 뒤의 기록만
    journalctl -q --no-pager -o cat "_SYSTEMD_INVOCATION_ID=$(systemctl show -p InvocationID --value "$(service "$1")")"
}
failed() { echo "$1 $2" >&2; journalctl -u "$(service "$1")" -n 15 --no-pager -o cat >&2; return 1; }
steady() {
    local job deadline
    for job in "${streams[@]}"; do
        deadline=$((SECONDS + ready_seconds))
        until [ "$(logs "$job" | grep -cx ready)" != 0 ]; do
            if ! healthy "$job" || [ "$SECONDS" -ge "$deadline" ]; then failed "$job" "does not get ready"; return 1; fi
            sleep 3
        done
    done
    sleep "$watch_seconds"
    for job in "${streams[@]}"; do healthy "$job" || { failed "$job" "does not stay up"; return 1; }; done
}
rollback() {
    trap - ERR
    set +e
    stop
    rm -f -- "$current.next"
    if [ ! -d "$previous" ]; then
        for job in "${streams[@]}"; do systemctl disable --quiet "$(service "$job")"; done
        rm -f -- "$current" "${units[@]/#//etc/systemd/system/}"
        systemctl daemon-reload
        rm -rf -- "${release:?}"
        echo "Nothing to go back to. Spark is off on $host." >&2
        exit 1
    fi
    echo "Restoring $previous" >&2
    for job in "${streams[@]}"; do
        [[ " ${before[*]} " = *" $job "* ]] || systemctl disable --quiet "$(service "$job")"
    done
    streams=("${before[@]}")
    use "$previous"
    # 폴더를 지워야 접속 정보를 고친 뒤 같은 커밋을 다시 설치할 수 있다.
    rm -rf -- "${release:?}"
    if steady; then schedule; echo "$host restored" >&2; else echo "Restore failed. Check $host now." >&2; fi
    exit 1
}
trap rollback ERR
use "$release"
steady
# 배치는 항상 켜 두는 작업이 Kafka와 DB에 닿은 것을 확인한 뒤에 예약한다.
schedule
trap - ERR
echo "$host OK $(basename "$release")"
