#!/bin/bash
# 저장소 루트에서 package_spark.sh <커밋> <새 출력 폴더>. 전송과 설치는 하지 않는다.
set -euo pipefail
[[ $# == 2 ]] || { echo "Usage: package_spark.sh <commit> <new-directory>" >&2; exit 2; }
sha=$(git rev-parse --verify --end-of-options "$1^{commit}")
umask 077
out=$2
mkdir -- "$out"
archive=$out/$sha.tar.gz
installer=$out/install_spark-$sha.sh
# contracts/lake/tables.json은 hive_catalog·hive_daily가 같은 커밋의 표 목록을 읽게 넣는다.
git archive --format=tar.gz -o "$archive" "$sha" infra/systemd data-pipelines/transforms contracts/lake/tables.json
git show "$sha:infra/jenkins/install_spark.sh" > "$installer"
bash -n "$installer"
members=$(tar -tzf "$archive")
need() {
    grep -Fxq "$1" <<< "$members" || { echo "Missing: $1" >&2; exit 1; }
}
need infra/systemd/spark_install.py
need infra/systemd/tmi-search-batch@.service
need infra/systemd/tmi-spark-batch@.service
need infra/systemd/tmi-spark-cluster@.service
need data-pipelines/transforms/run_batch.sh
need contracts/lake/tables.json
need data-pipelines/transforms/search_schedule.py
for slot in rank_recent hourly_tags search_daily search_quality_hourly search_rank_hourly search_reformulations_daily keyword_gap_daily; do
    need "infra/systemd/tmi-search-batch@$slot.timer"
    need "data-pipelines/transforms/${slot/rank_recent/search_rank_hourly}.py"
done
printf '%s\n' "$archive" "$installer"
