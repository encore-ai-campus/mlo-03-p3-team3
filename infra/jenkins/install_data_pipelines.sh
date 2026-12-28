#!/bin/bash
# FastAPI 서버 한 대에 발행기와 컨슈머의 새 코드를 설치한다.
# Jenkins가 서버로 보내 root로 실행한다: install_data_pipelines.sh <묶음.tar.gz> <이 서버의 IP>
# 켜져 있던 서비스만 새 코드로 다시 켜고, 하나라도 계속 켜져 있지 않으면 이전 코드로 되돌린다.
set -Eeuo pipefail
archive=$1
host=$2

root=/opt/tmi
releases=$root/releases
current=$releases/current
python=$root/.venv/bin/python
publisher=tmi-outbox-publisher
consumers=(tmi-mongo@comments tmi-mongo@chat tmi-mongo@activity)
# RestartSec(10초)보다 길게 봐야 꺼졌다가 다시 켜지는 것을 잡는다.
watch_seconds=15

if [ "$(id -u)" != 0 ]; then echo "Run as root" >&2; exit 1; fi
if ! hostname -I | tr ' ' '\n' | grep -Fxq "$host"; then
    echo "SSH target does not match $host" >&2
    exit 1
fi
test -s "$archive"
test -x "$python"
release=$releases/$(basename "$archive" .tar.gz)
if [ -e "$release" ]; then echo "$release already exists" >&2; exit 1; fi

# 1. 서비스를 건드리지 않고 새 코드를 풀어 불러오기까지 확인한다.
mkdir -m 755 "$release"
trap 'rm -rf -- "${release:?}"' ERR
tar --no-same-owner -xzf "$archive" -C "$release"
test -z "$(find "$release" -type l -print -quit)"
chmod -R a+rX "$release"
(
    cd "$release"
    PYTHONPATH=data-pipelines/ingestion "$python" -B - <<'PY'
import runpy
from importlib.metadata import version
from pathlib import Path

for name in ("services/sns/backend", "data-pipelines/ingestion/mongodb"):
    for line in Path(name, "requirements.txt").read_text().splitlines():
        line = line.split("#")[0].strip()
        if not line or "== 'win32'" in line or "== 'emscripten'" in line:
            continue
        package, wanted = line.split(";")[0].strip().split("==")
        if version(package) != wanted:
            raise SystemExit(f"Update the virtual environment first: {package}=={wanted}")

from mongodb import activity, chat, comments

assert activity.load_contracts() and chat.load_contracts()
assert comments.load_contracts(comments.EVENT_STATUS, 2)
runpy.run_path("data-pipelines/ingestion/kafka/publisher.py", run_name="preflight")
PY
    # 새벽에만 실행되는 집계도 불러올 수 있는지 미리 본다.
    "$python" -B data-pipelines/transforms/post_dwell.py --help >/dev/null
)

# 2. 켜져 있던 서비스만 새 코드로 바꾼다. 꺼져 있던 서버에는 코드만 올라간다.
running=()
for unit in "${consumers[@]}" "$publisher"; do
    if systemctl is-active --quiet "$unit"; then running+=("$unit"); fi
done
previous=$(readlink -f "$current" || true)

use() { # 켤 때는 컨슈머가 먼저, 끌 때는 발행기가 먼저다.
    for ((i = ${#running[@]} - 1; i >= 0; i--)); do systemctl stop "${running[i]}"; done
    ln -sfn "$1" "$current.next"
    mv -Tf "$current.next" "$current"
    for unit in "${running[@]}"; do
        systemctl reset-failed "$unit" 2>/dev/null || true
        systemctl start "$unit"
    done
}
steady() {
    [ "${#running[@]}" -gt 0 ] || return 0
    sleep "$watch_seconds"
    for unit in "${running[@]}"; do
        if [ "$(systemctl is-active "$unit")" != active ] ||
            [ "$(systemctl show -p NRestarts --value "$unit")" != 0 ]; then
            echo "$unit does not stay up" >&2
            journalctl -u "$unit" -n 5 --no-pager -o cat >&2
            return 1
        fi
    done
}
rollback() {
    trap - ERR
    set +e
    if [ ! -d "$previous" ]; then
        echo "Nothing to go back to. Check $host now." >&2
        exit 1
    fi
    echo "Restoring $previous" >&2
    rm -f -- "$current.next"
    use "$previous"
    if steady; then echo "$host restored" >&2; else echo "Restore failed. Check $host now." >&2; fi
    exit 1
}
trap rollback ERR
use "$release"
steady
trap - ERR
echo "$host OK $(basename "$release") running=${running[*]:-none}"
