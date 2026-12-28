#!/bin/bash
# Spark 배치 하나를 클러스터(YARN)에서 실행한다. tmi-spark-batch@.service와 다시 계산할 때 함께 쓴다.
#   bash run_batch.sh <작업> [--date 2026-12-27]
# 접속 정보(/etc/tmi-spark/spark.env)는 부르는 쪽이 환경 변수로 넣는다.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
job=$1
shift
export HADOOP_CONF_DIR=/etc/hadoop JAVA_HOME=/usr/lib/jvm/java-17-openjdk-amd64
export PYSPARK_DRIVER_PYTHON=/opt/tmi-spark/.venv/bin/python PYSPARK_PYTHON=python3
export PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
export KAFKA_CA_FILE=/etc/tmi-spark/kafka-ca.pem MEMBER_DAYS_DIR=hdfs:///clean/member_days
# 워커가 작아 배치는 한 번에 하나만 돈다. 앞의 배치가 끝날 때까지 기다린다.
exec flock /var/lib/tmi-spark/batch.lock \
    /opt/spark/bin/spark-submit --properties-file /opt/spark/conf/yarn.conf \
    --conf "spark.yarn.jars=hdfs:///user/tmi-spark/spark-3.5.8/*.jar" \
    "$here/$job.py" "$@"
