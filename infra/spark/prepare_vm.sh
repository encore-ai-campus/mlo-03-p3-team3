#!/bin/bash
# 새 Ubuntu VM에 Java와 Spark를 설치한다. 다시 실행해도 된다: sudo bash prepare_vm.sh <VM 이름>
# IP와 디스크 크기는 먼저 정해 둔다(README.md). 접속 정보를 채운 뒤 install_spark.sh로 작업을 설치한다.
set -Eeuo pipefail
name=${1:?VM name, e.g. spark-01}
settings=/etc/tmi-spark
root=/opt/tmi-spark
# 버전을 올릴 때는 아래 해시와 Kafka 커넥터를 함께 바꾼다. 커넥터는 Spark가 정한 버전이다.
spark=spark-3.5.8-bin-hadoop3
spark_sha512=5d5d2e6e111182ee1210d4a46a17ae27107c7ccc70433da0ded3d8197e027f949b00445bb5678ed0c1d5c59f12993d9b9ed12e43686d5aad89a9ec570e93a083
jars=(
    "d2b7068eabce2a1267103625e58efae32f7ee384db1cbc22424532ad2ed95fb4 org/apache/spark/spark-sql-kafka-0-10_2.12/3.5.8/spark-sql-kafka-0-10_2.12-3.5.8.jar"
    "85f44359b60943d262f37d1327ebb7931fe47e0392286fe3023299e25b84b0d8 org/apache/spark/spark-token-provider-kafka-0-10_2.12/3.5.8/spark-token-provider-kafka-0-10_2.12-3.5.8.jar"
    "9d0a9058c8ede79db6e54ae378ed16fe8d1bead2894635a4aa6aa0b7981668c6 org/apache/kafka/kafka-clients/3.4.1/kafka-clients-3.4.1.jar"
    "ea0505ee7515e58b1ac0e686e4d1a5d9f7d808e251a61bc371aa0595b9963f83 org/apache/commons/commons-pool2/2.11.1/commons-pool2-2.11.1.jar"
)

if [ "$(id -u)" != 0 ]; then echo "Run as root" >&2; exit 1; fi
if [[ ! $name =~ ^spark-[0-9]{2}$ ]]; then echo "Use a name like spark-01" >&2; exit 1; fi
cpus=$(nproc)
memory=$(awk '/MemTotal/ {print int($2 / 1024)}' /proc/meminfo)
disk=$(df --output=avail -BG / | tail -1 | tr -dc 0-9)
# 6GB를 주면 5,900MB쯤으로 보인다. 작업 하나에 CPU 2개와 2GB를 쓴다.
if [ "$cpus" -lt 2 ] || [ "$memory" -lt 3500 ] || [ "$disk" -lt 10 ]; then
    echo "Too small: CPU $cpus, memory ${memory}MB, free disk ${disk}GB (needs 2, 3500MB, 10GB)" >&2
    exit 1
fi

hostnamectl set-hostname "$name"
sed -i '/^127\.0\.1\.1[[:space:]]/d' /etc/hosts
echo "127.0.1.1 $name" >> /etc/hosts

export DEBIAN_FRONTEND=noninteractive
apt-get update -q
apt-get install -yq openjdk-17-jre-headless python3-venv curl

# 다 받아 해시까지 확인한 뒤에만 /opt에 둔다. 중간에 끊기면 다시 실행한다.
if [ ! -d "/opt/$spark" ]; then
    work=$(mktemp -d /opt/.spark-download.XXXXXX)
    trap 'rm -rf -- "${work:?}"' EXIT
    fetch() { curl -fsSL --retry 5 --retry-all-errors --connect-timeout 20 -o "$work/$2" "$1"; }
    echo "Downloading $spark (400MB, can take 10 minutes)"
    fetch "https://archive.apache.org/dist/spark/spark-3.5.8/$spark.tgz" spark.tgz
    echo "$spark_sha512  $work/spark.tgz" | sha512sum -c --quiet -
    tar --no-same-owner -xzf "$work/spark.tgz" -C "$work"
    for jar in "${jars[@]}"; do
        file=$(basename "${jar#* }")
        fetch "https://repo1.maven.org/maven2/${jar#* }" "$file"
        echo "${jar%% *}  $work/$file" | sha256sum -c --quiet -
        install -m 644 "$work/$file" "$work/$spark/jars/"
    done
    mv "$work/$spark" "/opt/$spark"
fi
ln -sfn "/opt/$spark" /opt/spark

if ! id tmi-spark >/dev/null 2>&1; then
    useradd --system --home-dir /var/lib/tmi-spark --no-create-home --shell /usr/sbin/nologin tmi-spark
fi
install -d -m 755 "$root" "$settings"
[ -x "$root/.venv/bin/python" ] || python3 -m venv "$root/.venv"
"$root/.venv/bin/pip" install -q --disable-pip-version-check sqlalchemy==2.0.59 pymysql==1.2.4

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
echo "$name ready: CPU $cpus, memory ${memory}MB, free disk ${disk}GB, $(java -version 2>&1 | head -1), $spark"
echo "Next: fill in $settings/spark.env and copy the Kafka CA to $settings/kafka-ca.pem"
