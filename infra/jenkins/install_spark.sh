#!/bin/bash
# Jenkins가 Gateway에서 root로 실행한다. 세 번째 인자 --check는 설치 계획만 검사한다.
set -Eeuo pipefail
archive=${1:?archive}
host=${2:?gateway IP}
if (( $# > 3 )) || [[ ${3:---check} != --check ]]; then exit 2; fi
root=/opt/tmi-spark
python=$root/.venv/bin/python
settings=/etc/tmi-spark
unit=tmi-spark-cluster@.service streams=(usage_hourly abuse_watch post_surge user_interest_live) batches=(members_daily content_hourly trend_daily lake_daily usage_daily db_daily ad_mart member_retention feed_daily creator_weekly feed_ranking safety_daily today_search ad_training)
# rank_recent는 search_rank_hourly의 잠정 모드다. Python 모듈은 한 번만 검사한다.
search=(search_rank_hourly hourly_tags search_daily search_quality_hourly search_reformulations_daily keyword_gap_daily)

[[ $(id -u) == 0 && $(hostname) == gateway ]] || { echo "Run as root on gateway" >&2; exit 1; }
hostname -I | tr ' ' '\n' | grep -Fxq "$host" || { echo "SSH target mismatch" >&2; exit 1; }
exec 9> /run/tmi-spark-install.lock
flock -n 9 || { echo "Another install is running" >&2; exit 1; }
test -s "$archive"
if [[ ! -x /opt/spark/bin/spark-submit || ! -x $python ]]; then echo "Run prepare_vm.sh first" >&2; exit 1; fi
test -s "$settings/spark.env"
ca=$(sed -n 's/^KAFKA_CA_FILE=//p' "$settings/spark.env" | tail -n 1 | tr -d "\"'\r")
if [ -n "$ca" ] && [ ! -s "$ca" ]; then echo "Missing CA file" >&2; exit 1; fi

name=$(basename -- "$archive" .tar.gz)
[[ $name =~ ^[[:alnum:]][[:alnum:]_.-]*$ ]] || exit 2
mkdir -p "$root/releases"
stage=$(mktemp -d "$root/releases/.incoming.XXXXXXXX")
trap 'rm -rf -- "${stage:?}"' EXIT
tar --no-same-owner -xzf "$archive" -C "$stage"
test -z "$(find "$stage" ! -type f ! -type d -print -quit)"
chmod -R a+rX "$stage"
code=$stage/data-pipelines/transforms
bash -n "$code/run_batch.sh"
for job in "${streams[@]}" "${batches[@]}" "${search[@]}" search_schedule lake; do
    PYTHONPATH=$code "$python" -B -c 'import runpy,sys; runpy.run_path(sys.argv[1], run_name="preflight")' "$code/$job.py"
done
# 설치 과정은 이 파일을 포함하는 동일한 Git 묶음에서 실행한다.
"$python" -IB "$stage/infra/systemd/spark_install.py" "$name" "$unit" \
    --streams "${streams[@]}" --batches "${batches[@]}" "${@:3}"
