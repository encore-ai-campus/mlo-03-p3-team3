#!/bin/bash
# gateway에서 root로 실행. main의 Spark 코드가 바뀌면 스스로 설치하게 한다(09~22시, 매시 28분).
#   auto.sh on    켜기
#   auto.sh off   끄기(설치된 Spark는 그대로 둔다)
set -Eeuo pipefail
trap 'echo "STOPPED: line $LINENO" >&2' ERR
[ "$(hostname -s)" = gateway ] && [ "$(id -u)" = 0 ] || { echo "STOPPED: run as root on gateway" >&2; exit 1; }
bin=/usr/local/bin/tmi-spark-update units=/etc/systemd/system
if [ "${1:-}" = off ]; then
    systemctl disable --now --quiet tmi-spark-update.timer 2>/dev/null || true
    rm -f $bin $units/tmi-spark-update.service $units/tmi-spark-update.timer; systemctl daemon-reload; echo "AUTO OFF"; exit
fi
[ "${1:-}" = on ] || exit 2
command -v git python3 >/dev/null; readlink -e /opt/tmi-spark/current >/dev/null
cat > $bin <<'S'
#!/bin/bash
# main의 Spark 코드가 바뀌었으면 검사하고 설치한다. 쉬는 시간은 infra/jenkins/hold.txt를 따른다.
set -Eeuo pipefail
export TZ=Asia/Seoul HOME=${HOME:-/root}
repo=${SPARK_REPO:-https://github.com/encore-ai-campus/mlo-03-p3-team3.git}
current=${SPARK_CURRENT:-/opt/tmi-spark/current} ip=${SPARK_IP:-$(hostname -I | cut -d" " -f1)}
work=${STATE_DIRECTORY:-/var/lib/tmi-spark-update} pause=${SPARK_PAUSE:-120}
new=$(git ls-remote "$repo" refs/heads/main | cut -f1)
[[ $new =~ ^[0-9a-f]{40}$ ]] || { echo "could not read main" >&2; exit 1; }
now=$(basename -- "$(readlink -e "$current")")
[[ $new != "$now" ]] || { echo "same ${new:0:8}"; exit 0; }
# 설치에 실패한 커밋은 다시 설치하지 않는다. 반복하면 매시간 실시간 작업이 멈춘다.
if [[ -f $work/failed && $(<"$work/failed") == "$new" ]]; then echo "failed before ${new:0:8}. Waiting for a new commit"; exit 0; fi
rm -rf -- "${work:?}/src"
git clone -q --no-checkout --filter=blob:none "$repo" "$work/src"
cd "$work/src"; git checkout -q "$new"
what=$(python3 scripts/data_deploy.py decide spark "$now" "$new")
[[ $what == deploy ]] || { echo "$what ${new:0:8}"; exit 0; }
python3 scripts/data_deploy.py package spark "$new" out
run=(bash out/install.sh "out/$new.tar.gz" "$ip") ok=
for i in 1 2 3; do
    if "${run[@]}" --check; then ok=1; break; fi
    (( i == 3 )) || sleep "$pause"
done
[[ $ok ]] || { echo "check failed ${new:0:8}. Nothing changed" >&2; exit 1; }
echo "$new" > "$work/failed"
READY_SECONDS=900 "${run[@]}"
rm -f -- "$work/failed"
echo "installed ${new:0:8}"
S
chmod 755 $bin; bash -n $bin
cat > $units/tmi-spark-update.service <<'U'
[Unit]
Description=TMI Spark code from main
After=network-online.target
[Service]
Type=oneshot
ExecStart=/usr/local/bin/tmi-spark-update
StateDirectory=tmi-spark-update
TimeoutStartSec=90min
U
cat > $units/tmi-spark-update.timer <<'U'
[Unit]
Description=TMI Spark code from main (hourly)
[Timer]
OnCalendar=*-*-* 09..22:28:00 Asia/Seoul
[Install]
WantedBy=timers.target
U
systemd-analyze verify $units/tmi-spark-update.service $units/tmi-spark-update.timer
systemctl daemon-reload
systemctl enable --now --quiet tmi-spark-update.timer; systemctl is-active -q tmi-spark-update.timer
echo "now $(basename "$(readlink -e /opt/tmi-spark/current)")"
systemctl list-timers tmi-spark-update.timer --no-pager | sed -n 2p
echo "AUTO OK"
