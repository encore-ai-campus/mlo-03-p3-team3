#!/bin/bash
# 새 Ubuntu VM에 Java와 Spark를 설치한다. 다시 실행해도 된다: sudo bash prepare_vm.sh <VM 이름>
# 클러스터에 작업을 보내는 gateway에서는 이미 있는 Spark에 필요한 것만 더한다: sudo bash prepare_vm.sh gateway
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
if [[ ! $name =~ ^(spark-[0-9]{2}|gateway)$ ]]; then echo "Use a name like spark-01, or gateway" >&2; exit 1; fi
if [ "$name" = gateway ]; then
    [ "$(hostname)" = gateway ] || { echo "This VM is $(hostname), not gateway" >&2; exit 1; }
    for file in /opt/hadoop/bin/hdfs /opt/spark/conf/yarn.conf /etc/hadoop/core-site.xml; do
        [ -e "$file" ] || { echo "$file is missing. Join this VM to the cluster first" >&2; exit 1; }
    done
fi
cpus=$(nproc)
memory=$(awk '/MemTotal/ {print int($2 / 1024)}' /proc/meminfo)
disk=$(df --output=avail -BG / | tail -1 | tr -dc 0-9)
# 2GB를 주면 1,950MB쯤으로 보인다. 작업 하나에 CPU 1개와 1.5GB를 쓴다.
if [ "$cpus" -lt 1 ] || [ "$memory" -lt 1800 ] || [ "$disk" -lt 10 ]; then
    echo "Too small: CPU $cpus, memory ${memory}MB, free disk ${disk}GB (needs 1, 1800MB, 10GB)" >&2
    exit 1
fi

if [ "$name" != gateway ]; then # gateway의 이름과 주소는 클러스터 설정이 정한다.
    hostnamectl set-hostname "$name"
    sed -i '/^127\.0\.1\.1[[:space:]]/d' /etc/hosts
    echo "127.0.1.1 $name" >> /etc/hosts
fi

export DEBIAN_FRONTEND=noninteractive
apt-get update -q
apt-get install -yq openjdk-17-jre-headless python3-venv curl

# 다 받아 해시까지 확인한 뒤에만 /opt에 둔다. 중간에 끊기면 다시 실행한다.
work=$(mktemp -d /opt/.spark-download.XXXXXX)
trap 'rm -rf -- "${work:?}"' EXIT
fetch() { curl -fsSL --retry 5 --retry-all-errors --connect-timeout 20 -o "$work/$2" "$1"; }
if [ ! -d "/opt/$spark" ]; then
    echo "Downloading $spark (400MB, can take 10 minutes)"
    fetch "https://archive.apache.org/dist/spark/spark-3.5.8/$spark.tgz" spark.tgz
    echo "$spark_sha512  $work/spark.tgz" | sha512sum -c --quiet -
    tar --no-same-owner -xzf "$work/spark.tgz" -C "$work"
    mv "$work/$spark" "/opt/$spark"
fi
for jar in "${jars[@]}"; do
    file=$(basename "${jar#* }")
    [ ! -e "/opt/$spark/jars/$file" ] || continue
    fetch "https://repo1.maven.org/maven2/${jar#* }" "$file"
    echo "${jar%% *}  $work/$file" | sha256sum -c --quiet -
    install -m 644 "$work/$file" "/opt/$spark/jars/"
done
ln -sfn "/opt/$spark" /opt/spark

if ! id tmi-spark >/dev/null 2>&1; then
    useradd --system --home-dir /var/lib/tmi-spark --no-create-home --shell /usr/sbin/nologin tmi-spark
fi
install -d -m 755 "$root" "$settings"
[ -x "$root/.venv/bin/python" ] || python3 -m venv "$root/.venv"
"$root/.venv/bin/pip" install -q --disable-pip-version-check sqlalchemy==2.0.59 pymysql==1.2.4

if [ "$name" = gateway ]; then
    # 작업을 보낼 때마다 Spark 파일 300MB를 올리지 않게 HDFS에 한 번만 둔다. 서비스 파일의 spark.yarn.jars와 같은 곳이다.
    shared=/user/tmi-spark/spark-3.5.8
    lake() { runuser -u tmi-spark -- env HADOOP_CONF_DIR=/etc/hadoop /opt/hadoop/bin/hdfs dfs "$@"; }
    if [ "$(lake -ls "$shared" 2>/dev/null | grep -c '\.jar$')" != "$(ls /opt/spark/jars/*.jar | wc -l)" ]; then
        echo "Copying Spark to HDFS $shared"
        lake -mkdir -p "$shared"
        lake -put -f /opt/spark/jars/*.jar "$shared/"
    fi
    # 원본에는 글과 댓글의 본문이 있어 작업 계정만 읽는다. 맨 위 폴더는 HDFS 관리 계정(hadoop)만 만들 수 있다.
    if ! lake -ls /raw >/dev/null 2>&1; then
        admin() { env HADOOP_USER_NAME=hadoop HADOOP_CONF_DIR=/etc/hadoop /opt/hadoop/bin/hdfs dfs "$@"; }
        admin -mkdir -p /raw
        admin -chmod 700 /raw
        admin -chown tmi-spark /raw
    fi
fi

if [ ! -e "$settings/spark.env" ]; then
    install -m 600 /dev/null "$settings/spark.env"
    cat > "$settings/spark.env" <<'ENV'
KAFKA_BOOTSTRAP_SERVERS=
KAFKA_SECURITY_PROTOCOL=SASL_SSL
KAFKA_SASL_MECHANISM=PLAIN
KAFKA_USERNAME=
KAFKA_PASSWORD=''
ANALYTICS_DATABASE_URL='mysql+pymysql://tmi_spark:<비밀번호>@<MariaDB 주소>:3306/tmi_admin?charset=utf8mb4'
ENV
fi
echo "$name ready: CPU $cpus, memory ${memory}MB, free disk ${disk}GB, $(java -version 2>&1 | head -1), $spark"
echo "Next: fill in $settings/spark.env and copy the Kafka CA to $settings/kafka-ca.pem"
