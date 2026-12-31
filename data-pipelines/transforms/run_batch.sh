#!/bin/bash
# Spark 배치 하나를 클러스터(YARN)에서 실행한다. tmi-spark-batch@.service와 다시 계산할 때 함께 쓴다.
#   bash run_batch.sh <작업> [--date 2026-12-27 | --from 2026-12-25 --to 2026-12-27]
#   bash run_batch.sh --scheduled <검색 예약 이름>
# 접속 정보(/etc/tmi-spark/spark.env)는 부르는 쪽이 환경 변수로 넣는다.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd -P)
job=$1
shift
export HADOOP_CONF_DIR=/etc/hadoop JAVA_HOME=/usr/lib/jvm/java-17-openjdk-amd64
export PYSPARK_DRIVER_PYTHON=/opt/tmi-spark/.venv/bin/python PYSPARK_PYTHON=python3
export PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
export MEMBER_DAYS_DIR=hdfs:///clean/member_days
export LAKE_DIR=hdfs:///
export TODAY_DIR=hdfs:///user/tmi-spark/today
lock=/var/lib/tmi-spark/batch.lock
scheduled=false
submit() {
    local cmd=(/opt/spark/bin/spark-submit --properties-file /opt/spark/conf/yarn.conf
        --conf "spark.yarn.jars=hdfs:///user/tmi-spark/spark-3.5.8/*.jar"
        "$here/$job.py" "$@")
    if [[ $scheduled == true ]]; then
        "${cmd[@]}"  # 검색 예약은 선행 조건을 검사하기 전에 이미 잠갔다.
    elif [[ $job == today_search ]]; then
        # 낮의 잠정 집계는 다른 배치를 기다리지도, 오래 막지도 않는다. 건너뛰면 다음 회차가 대신한다.
        local code=0
        flock -n -E 75 "$lock" timeout 20m "${cmd[@]}" || code=$?
        if (( code == 75 )); then echo "Another batch is running, skipped"; code=0; fi
        return "$code"
    else
        flock "$lock" "${cmd[@]}"
    fi
}

if [[ $job == --scheduled ]]; then
    if (( $# != 1 )); then echo "Use --scheduled <search schedule>" >&2; exit 2; fi
    scheduled=true
    job=$1
    shift
    daily=false
    case $job in
        rank_recent|hourly_tags) ;;
        search_daily|search_quality_hourly|search_rank_hourly|search_reformulations_daily|keyword_gap_daily)
            daily=true ;;
        *) echo "Unknown search schedule" >&2; exit 2 ;;
    esac
    # 잠금을 얻은 뒤에 실행 이력을 확인하고 제출까지 같은 잠금을 유지한다.
    export TZ=UTC IS_BACKFILL=0
    exec 9>"$lock"
    flock -w 600 9
    if [[ $daily == true ]]; then
        day=$(TZ=Asia/Seoul date -d yesterday +%F)
        "$PYSPARK_DRIVER_PYTHON" -IB "$here/search_schedule.py" "$job" "$day"
        set -- --date "$day"
    else
        "$PYSPARK_DRIVER_PYTHON" -IB "$here/search_schedule.py" --hourly "$job"
        if [[ $job == rank_recent ]]; then
            job=search_rank_hourly
            set -- --recent 2
        fi
    fi
    submit "$@"
    exit
fi
if [[ $job == rank_recent ]]; then echo "Use --scheduled rank_recent" >&2; exit 2; fi
# 잠정 집계의 --recent는 정규 실행이다. 날짜와 범위 등 기존 재처리 인자는 유지한다.
if [[ $job == search_rank_hourly && ( $# == 0 ||
        ($# == 2 && $1 == --recent) || ($# == 1 && $1 == --recent=*) ) ]]; then
    export IS_BACKFILL=0
elif (( $# )); then
    export IS_BACKFILL=1
fi
if [ "${1:-}" != --from ]; then submit "$@"; exit; fi
# 여러 날은 앞에서부터 하루씩 한다. 실패하면 그날에서 멈춘다.
if [ $# != 4 ] || [ "$3" != --to ]; then echo "Use --from <date> --to <date>" >&2; exit 1; fi
day=$(date -d "$2" +%F)
last=$(date -d "$4" +%F)
if [[ $day > $last ]]; then echo "$day is after $last" >&2; exit 1; fi
until [[ $day > $last ]]; do
    echo "== $job $day"
    submit --date "$day"
    day=$(date -d "$day + 1 day" +%F)
done
