#!/bin/bash
# 대기 Nginx 서버 한 대에 SNS, 관리자, 광고주 화면을 함께 설치하고 확인한다.
# Jenkins가 서버로 보내 실행한다:
#   install_frontend.sh <묶음.tar.gz> <이 서버의 IP> <SNS 주소> <관리자 주소> <광고주 주소>
# 묶음에는 빌드 결과가 sns/, admin/, advertiser/로 들어 있다.
# 새 화면이 해당 주소에서 보이지 않으면 세 화면을 모두 배포 전으로 되돌린다.
set -Eeuo pipefail
archive=$1
host=$2
names=(admin advertiser sns)
declare -A site=([sns]=$3 [admin]=$4 [advertiser]=$5)
declare -A dir=([sns]=/var/www/html [admin]=/var/www/tmi-admin [advertiser]=/var/www/tmi-advertiser)

if ! hostname -I | tr ' ' '\n' | grep -Fxq "$host"; then
    echo "SSH target does not match $host" >&2
    exit 1
fi
for name in "${names[@]}"; do
    test -n "${site[$name]}" || { echo "$name 주소가 정해지지 않았습니다." >&2; exit 1; }
done
test -s "$archive"
work=$(mktemp -d)
backup=$(mktemp -d)
trap 'rm -rf -- "$work" "$backup"' EXIT
tar -xzf "$archive" -C "$work"
test -z "$(find "$work" -type l -print -quit)"
systemctl is-active --quiet nginx
test -f "${dir[sns]}/index.html"
for name in "${names[@]}"; do
    test -s "$work/$name/index.html"
    if [ -f "${dir[$name]}/index.html" ]; then cp "${dir[$name]}/index.html" "$backup/$name"; fi
done

rollback() {
    [ "$BASH_SUBSHELL" -eq 0 ] || exit 1
    trap - ERR
    set +e
    for name in "${names[@]}"; do
        if [ -f "$backup/$name" ]; then
            sudo -n install -m 0644 "$backup/$name" "${dir[$name]}/index.html"
        else
            sudo -n rm -f -- "${dir[$name]}/index.html"
        fi
    done
    echo "Nginx check failed; restored index.html on $host" >&2
    exit 1
}
trap rollback ERR

for name in "${names[@]}"; do
    sudo -n mkdir -p "${dir[$name]}"
    # 기존 해시 자산을 유지한 채 index.html을 마지막에 전환한다.
    sudo -n rsync -rt --chmod=D755,F644 --exclude=/index.html "$work/$name/" "${dir[$name]}/"
    sudo -n install -m 0644 "$work/$name/index.html" "${dir[$name]}/.team3-next"
    sudo -n mv -f "${dir[$name]}/.team3-next" "${dir[$name]}/index.html"
done
for name in "${names[@]}"; do
    curl -fsS --max-time 8 -H "Host: ${site[$name]}" "http://$host/" | cmp -s - "$work/$name/index.html"
    echo "$name ${site[$name]} OK"
done
trap - ERR
echo "$host OK"
