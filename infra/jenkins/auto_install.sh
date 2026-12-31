#!/bin/bash
# 서버가 main을 매시간 확인해 바뀐 코드를 스스로 설치하게 한다. 그 서버에서 root로 한 번 실행한다.
#   auto_install.sh on spark    gateway: Spark
#   auto_install.sh on data     FastAPI 서버 두 대: 발행기와 컨슈머
#   auto_install.sh off <대상>  끄기(설치된 코드는 그대로 둔다)
set -Eeuo pipefail
trap 'echo "STOPPED: line $LINENO" >&2' ERR
stop() { echo "STOPPED: $*" >&2; exit 1; }
[ "$(id -u)" = 0 ] || stop "run as root"
target=${2:-} host=$(hostname -s)
# 두 FastAPI 서버는 10분 간격으로 설치해 함께 멈추지 않게 한다.
case $target:$host in
    spark:gateway) minute=28 current=/opt/tmi-spark/current;;
    data:fastapi-01) minute=35 current=/opt/tmi/releases/current;;
    data:fastapi-02) minute=45 current=/opt/tmi/releases/current;;
    *) stop "$target does not belong on $host";;
esac
name=tmi-$target-update bin=/usr/local/bin/tmi-$target-update units=/etc/systemd/system
if [ "${1:-}" = off ]; then
    systemctl disable --now --quiet $name.timer 2>/dev/null || true
    rm -f $bin $units/$name.service $units/$name.timer; systemctl daemon-reload; echo "AUTO OFF"; exit
fi
[ "${1:-}" = on ] || exit 2
for tool in git python3 curl; do command -v $tool >/dev/null || stop "$tool is not installed"; done
readlink -e $current >/dev/null || stop "$current does not exist"
{ echo '#!/bin/bash'; echo "target=$target current=$current"; cat <<'S'; } > $bin
# main의 코드가 바뀌었으면 설치한다. 쉬는 시간은 infra/jenkins/hold.txt를 따른다.
set -Eeuo pipefail
export TZ=Asia/Seoul HOME=${HOME:-/root}
repo=${UPDATE_REPO:-https://github.com/encore-ai-campus/mlo-03-p3-team3.git} pause=${UPDATE_PAUSE:-120}
work=${STATE_DIRECTORY:?} ip=$(hostname -I | cut -d' ' -f1)
new=$(git ls-remote "$repo" refs/heads/main | cut -f1)
[[ $new =~ ^[0-9a-f]{40}$ ]] || { echo "could not read main" >&2; exit 1; }
# 설치 폴더 이름에 커밋이 들어 있다.
now=$(basename -- "$(readlink -e "$current")" | grep -oE '[0-9a-f]{40}' || true)
[[ $new != "$now" ]] || { echo "same ${new:0:8}"; exit 0; }
# 설치에 실패한 커밋은 다시 설치하지 않는다. 반복하면 매시간 서비스가 멈춘다.
if [[ -f $work/failed && $(<"$work/failed") == "$new" ]]; then echo "failed before ${new:0:8}. Waiting for a new commit"; exit 0; fi
rm -rf -- "${work:?}/src"
git clone -q --no-checkout --filter=blob:none "$repo" "$work/src"
cd "$work/src"; git checkout -q "$new"
what=$(python3 scripts/data_deploy.py decide "$target" "${now:--}" "$new")
[[ $what == deploy ]] || { echo "$what ${new:0:8}"; exit 0; }
out=tmi-$target-$new-auto
python3 scripts/data_deploy.py package "$target" "$new" "$out"
run=(bash "$out/install.sh" "$out"/*.tar.gz "$ip")
if [[ $target == spark ]]; then # Spark는 새벽 배치나 매시 작업과 겹치면 사전 검사에서 멈춘다.
    ok=
    for i in 1 2 3; do
        if "${run[@]}" --check; then ok=1; break; fi
        (( i == 3 )) || sleep "$pause"
    done
    [[ $ok ]] || { echo "check failed ${new:0:8}. Nothing changed" >&2; exit 1; }
fi
echo "$new" > "$work/failed"
READY_SECONDS=900 "${run[@]}"
rm -f -- "$work/failed"
echo "installed ${new:0:8}"
S
chmod 755 $bin; bash -n $bin
cat > $units/$name.service <<U
[Unit]
Description=TMI $target code from main
After=network-online.target
[Service]
Type=oneshot
ExecStart=$bin
StateDirectory=$name
TimeoutStartSec=90min
U
cat > $units/$name.timer <<U
[Unit]
Description=TMI $target code from main (hourly)
[Timer]
OnCalendar=*-*-* 09..22:$minute:00 Asia/Seoul
[Install]
WantedBy=timers.target
U
systemd-analyze verify $units/$name.service $units/$name.timer
systemctl daemon-reload
systemctl enable --now --quiet $name.timer; systemctl is-active -q $name.timer
echo "now $(basename "$(readlink -e $current)")"
systemctl list-timers $name.timer --no-pager | sed -n 2p
echo "AUTO OK"
