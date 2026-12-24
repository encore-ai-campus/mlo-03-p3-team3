#!/bin/bash
# 새 Ubuntu VM을 Spark용으로 준비한다. 다시 실행해도 된다: sudo bash prepare_vm.sh <VM 이름>
# IP와 디스크 크기는 먼저 정해 둔다(README.md). 접속 정보를 채운 뒤 install_spark.sh로 설치한다.
set -Eeuo pipefail
name=${1:?VM name, e.g. spark-01}
settings=/etc/tmi-spark

if [ "$(id -u)" != 0 ]; then echo "Run as root" >&2; exit 1; fi
if [[ ! $name =~ ^spark-[0-9]{2}$ ]]; then echo "Use a name like spark-01" >&2; exit 1; fi
cpus=$(nproc)
memory=$(awk '/MemTotal/ {print int($2 / 1024)}' /proc/meminfo)
disk=$(df --output=avail -BG / | tail -1 | tr -dc 0-9)
# 6GB를 주면 5,900MB쯤으로 보인다. 작업 하나에 CPU 2개와 2GB를 쓴다.
if [ "$cpus" -lt 2 ] || [ "$memory" -lt 3500 ] || [ "$disk" -lt 15 ]; then
    echo "Too small: CPU $cpus, memory ${memory}MB, free disk ${disk}GB (needs 2, 3500MB, 15GB)" >&2
    exit 1
fi

hostnamectl set-hostname "$name"
sed -i '/^127\.0\.1\.1[[:space:]]/d' /etc/hosts
echo "127.0.1.1 $name" >> /etc/hosts

export DEBIAN_FRONTEND=noninteractive
apt-get update -q
apt-get install -yq docker.io docker-compose-v2 docker-buildx
systemctl enable --now docker

install -d -m 700 "$settings"
if [ ! -e "$settings/spark.env" ]; then
    install -m 600 /dev/null "$settings/spark.env"
    cat > "$settings/spark.env" <<'ENV'
KAFKA_BOOTSTRAP_SERVERS=
KAFKA_SECURITY_PROTOCOL=SASL_SSL
KAFKA_SASL_MECHANISM=PLAIN
KAFKA_USERNAME=
KAFKA_PASSWORD=''
ANALYTICS_DATABASE_URL='mysql+pymysql://tmi_spark:<비밀번호>@<MariaDB 주소>:3306/tmi_analytics?charset=utf8mb4'
ENV
fi
echo "$name ready: CPU $cpus, memory ${memory}MB, free disk ${disk}GB, $(docker --version)"
echo "Next: fill in $settings/spark.env and copy the Kafka CA to $settings/kafka-ca.pem"
