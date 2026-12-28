#!/bin/bash
# Spark 배치 하나를 클러스터(YARN)에서 실행한다. tmi-spark-batch@.service와 다시 계산할 때 함께 쓴다.
#   bash run_batch.sh <작업> [--date 2026-12-27 | --from 2026-12-25 --to 2026-12-27]
# 접속 정보(/etc/tmi-spark/spark.env)는 부르는 쪽이 환경 변수로 넣는다.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
job=$1
shift
export HADOOP_CONF_DIR=/etc/hadoop JAVA_HOME=/usr/lib/jvm/java-17-openjdk-amd64
export PYSPARK_DRIVER_PYTHON=/opt/tmi-spark/.venv/bin/python PYSPARK_PYTHON=python3
export PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
export KAFKA_CA_FILE=/etc/tmi-spark/kafka-ca.pem MEMBER_DAYS_DIR=hdfs:///clean/member_days
export LAKE_DIR=hdfs:///
# 날짜를 주면 다시 계산하는 것이다. pipeline_runs에 그렇게 남긴다.
[ $# = 0 ] || export IS_BACKFILL=1
submit() {
    # 워커가 작아 배치는 한 번에 하나만 돈다. 앞의 배치가 끝날 때까지 기다린다.
    flock /var/lib/tmi-spark/batch.lock \
        /opt/spark/bin/spark-submit --properties-file /opt/spark/conf/yarn.conf \
        --conf "spark.yarn.jars=hdfs:///user/tmi-spark/spark-3.5.8/*.jar" \
        "$here/$job.py" "$@"
}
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
