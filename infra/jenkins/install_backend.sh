#!/bin/bash
# 대기 FastAPI 서버 한 대에 SNS, 관리자, 광고주 백엔드를 함께 설치하고 확인한다.
# Jenkins가 서버로 보내 실행한다: install_backend.sh <묶음.tar.gz> <이 서버의 IP>
# 하나라도 실패하면 세 서비스를 모두 배포 전으로 되돌린다.
set -Eeuo pipefail
archive=$1
host=$2

names=(sns admin advertiser)
declare -A dir=([sns]=/opt/sns [admin]=/opt/tmi-admin [advertiser]=/opt/tmi-advertiser)
declare -A unit=([sns]=sns-fastapi [admin]=tmi-admin [advertiser]=tmi-advertiser)
declare -A port=([sns]=8000 [admin]=8020 [advertiser]=8010)
declare -A cookie=([sns]=tmi_session [admin]=tmi_admin_session [advertiser]=tmi_advertiser_session)
units=/etc/systemd/system
override=50-tmi-service.conf
# 관리자와 광고주의 의존성은 SNS에 모두 들어 있어 가상환경 하나를 함께 쓴다.
venv=/opt/sns/.venv
# 파이썬 프로세스 하나는 코어 하나만 쓴다. 요청이 많은 SNS만 서버의 코어 수만큼 띄운다.
# 프로세스마다 DB 연결을 15개까지 쓰므로 4개를 넘기지 않는다(MariaDB는 모두 151개).
cores=$(nproc)
declare -A workers=([sns]=$((cores < 4 ? cores : 4)) [admin]=1 [advertiser]=1)

if ! hostname -I | tr ' ' '\n' | grep -Fxq "$host"; then
    echo "SSH target does not match $host" >&2
    exit 1
fi
test -s "$archive"
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
tar -xzf "$archive" -C "$work"
test -z "$(find "$work" -type l -print -quit)"
for name in "${names[@]}"; do
    test -f "$work/services/$name/backend/main.py"
    test -f "$work/services/$name/backend/requirements.txt"
done

base=${unit[sns]}.service
test -x "$venv/bin/python"
test -f "$units/$base"
systemctl is-active --quiet "$base"
systemctl is-enabled --quiet "$base"
test "$(systemctl show -p WorkingDirectory --value "$base")" = "${dir[sns]}"
run_user=$(systemctl show -p User --value "$base")
test "$run_user" = test
run_group=$(id -gn "$run_user")
# 지금 쓰는 실행 옵션을 그대로 두고 앱 이름과 포트만 바꾼다.
command=$(systemctl show -p ExecStart --value "$base" | sed -n 's/.*argv\[\]=\([^;]*[^; ]\) *;.*/\1/p')
[[ " $command " =~ \ (app\.)?main:app\  ]] || { echo "Unexpected ExecStart in $base" >&2; exit 1; }
command=$(sed -E 's/ (app\.)?main:app( |$)/ main:app\2/; s/ --port[= ][0-9]+//' <<<"$command")

backup=$(sudo -n mktemp -d /opt/sns-backup.XXXXXXXX)
sudo -n mkdir "$backup/failed"
for name in "${names[@]}"; do
    if sudo -n test -d "${dir[$name]}"; then sudo -n cp -a "${dir[$name]}" "$backup/$name"; fi
    for path in "${unit[$name]}.service" "${unit[$name]}.service.d"; do
        if sudo -n test -e "$units/$path"; then sudo -n cp -a "$units/$path" "$backup/$path"; fi
    done
done

rollback() {
    # 괄호로 묶은 명령이 실패하면 안과 밖에서 두 번 불린다. 되돌리기는 바깥에서 한 번만 한다.
    [ "$BASH_SUBSHELL" -eq 0 ] || exit 1
    trap - ERR
    set +e
    echo "Restoring $host from $backup" >&2
    for name in "${names[@]}"; do
        service=${unit[$name]}.service
        if ! sudo -n test -e "$backup/$service" && sudo -n test -e "$units/$service"; then
            sudo -n systemctl disable --now "$service"
        fi
        sudo -n rm -rf -- "${units:?}/$service.d"
        if sudo -n test -e "$backup/$service.d"; then sudo -n cp -a "$backup/$service.d" "$units/"; fi
        if sudo -n test -e "$backup/$service"; then
            sudo -n cp -a "$backup/$service" "$units/"
        else
            sudo -n rm -f -- "${units:?}/$service"
        fi
        if sudo -n test -d "${dir[$name]}"; then sudo -n mv "${dir[$name]}" "$backup/failed/$name"; fi
        if sudo -n test -d "$backup/$name"; then sudo -n mv "$backup/$name" "${dir[$name]}"; fi
    done
    sudo -n systemctl daemon-reload
    for name in "${names[@]}"; do
        if sudo -n test -e "$units/${unit[$name]}.service"; then
            sudo -n systemctl restart "${unit[$name]}.service"
        fi
    done
    for _ in {1..20}; do
        if curl -fsS --max-time 3 "http://$host:${port[sns]}/api/health" 2>/dev/null; then
            echo " restored" >&2
            exit 1
        fi
        sleep 2
    done
    echo "Restore failed. Check $host now. Backup: $backup" >&2
    exit 1
}
trap rollback ERR

for name in "${names[@]}"; do
    sudo -n mkdir -p "${dir[$name]}"
    sudo -n rsync -rt --chmod=D755,F644 --exclude='/.env' --exclude='/.venv' \
        "$work/services/$name/backend/" "${dir[$name]}/"
done
sudo -n chown -R "$run_user:$run_group" "$venv"
sudo -n -u "$run_user" "$venv/bin/python" -m pip install --disable-pip-version-check \
    -r "${dir[sns]}/requirements.txt" -r "${dir[admin]}/requirements.txt" \
    -r "${dir[advertiser]}/requirements.txt"
sudo -n -u "$run_user" "$venv/bin/python" -m pip check

for name in "${names[@]}"; do
    (cd "${dir[$name]}" && sudo -n -u "$run_user" "$venv/bin/python" -c 'from main import app')
    service=${unit[$name]}.service
    # 관리자와 광고주는 SNS 유닛을 복사해 DB 접속 정보와 재시작 규칙을 같게 한다.
    if [ "$name" != sns ]; then
        sudo -n install -m "$(stat -c %a "$units/$base")" "$units/$base" "$units/$service"
        if sudo -n test -d "$units/$base.d"; then
            sudo -n rm -rf -- "${units:?}/$service.d"
            sudo -n cp -a "$units/$base.d" "$units/$service.d"
        fi
    fi
    sudo -n mkdir -p "$units/$service.d"
    sudo -n tee "$units/$service.d/$override" >/dev/null <<EOF
[Unit]
Description=TMI $name FastAPI
[Service]
WorkingDirectory=${dir[$name]}
Environment=SESSION_COOKIE_NAME=${cookie[$name]} WEB_CONCURRENCY=${workers[$name]}
ExecStart=
ExecStart=$command --port ${port[$name]}
EOF
done
sudo -n systemctl daemon-reload
for name in "${names[@]}"; do
    sudo -n systemctl enable --quiet "${unit[$name]}.service"
    sudo -n systemctl restart "${unit[$name]}.service"
done

# 상태뿐 아니라 앱 이름도 본다. 예전 코드가 그대로 떠 있으면 실패해야 한다.
healthy() {
    curl -fsS --max-time 3 "http://$host:$2/api/health" | grep -q '"status":"ok"' &&
        curl -fsS --max-time 5 "http://$host:$2/openapi.json" |
        python3 -c 'import json,sys; sys.exit(json.load(sys.stdin)["info"]["title"] != sys.argv[1])' "TMI API · $1"
}
for name in "${names[@]}"; do
    ok=no
    for _ in {1..20}; do
        if healthy "$name" "${port[$name]}" 2>/dev/null; then ok=yes; break; fi
        sleep 2
    done
    echo "$name ${port[$name]} healthy=$ok"
    test "$ok" = yes
done
trap - ERR
[[ "$backup" =~ ^/opt/sns-backup[.][a-zA-Z0-9]{8}$ ]] && sudo -n rm -rf -- "$backup"
free -m | awk '/^Mem/ {print "memory available " $7 "MB"}'
echo "$host OK"
