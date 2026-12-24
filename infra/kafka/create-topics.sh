#!/usr/bin/env bash
set -euo pipefail

: "${KAFKA_HOME:?Kafka 설치 경로를 지정하세요}"
: "${KAFKA_BOOTSTRAP_SERVERS:?브로커 주소를 지정하세요}"
: "${KAFKA_ADMIN_CONFIG:?관리자 설정 파일 경로를 지정하세요}"

topics=("$KAFKA_HOME/bin/kafka-topics.sh"
  --bootstrap-server "$KAFKA_BOOTSTRAP_SERVERS"
  --command-config "$KAFKA_ADMIN_CONFIG")
replication_factor=1
min_isr=1

while read -r topic partitions days; do
  retention_ms=$((days * 86400000))
  "${topics[@]}" --create --if-not-exists --topic "$topic" \
    --partitions "$partitions" --replication-factor "$replication_factor" \
    --config "min.insync.replicas=$min_isr" --config cleanup.policy=delete \
    --config "retention.ms=$retention_ms"

  description=$("${topics[@]}" --describe --topic "${topic//./[.]}")
  if ! awk -v topic="$topic" -v partitions="$partitions" -v retention="$retention_ms" \
    -v replicas="$replication_factor" -v min_isr="$min_isr" '
    $2 == topic && /PartitionCount:/ {
      pattern = "PartitionCount:[[:space:]]+" partitions "[[:space:]]+ReplicationFactor:[[:space:]]+" replicas "([[:space:]]|$)"
      configs = $0
      sub(/^.*Configs:[[:space:]]*/, "", configs)
      count = split(configs, values, ",")
      for (i = 1; i <= count; i++) {
        if (values[i] == "retention.ms=" retention) retention_ok = 1
        if (values[i] == "cleanup.policy=delete") cleanup_ok = 1
        if (values[i] == "min.insync.replicas=" min_isr) isr_ok = 1
      }
      if ($0 ~ pattern && retention_ok && cleanup_ok && isr_ok) found = 1
    }
    END { exit !found }
  ' <<< "$description"; then
    printf '토픽 설정이 명세와 다릅니다. %s\n%s\n' "$topic" "$description" >&2
    exit 1
  fi
  printf '토픽 설정 확인 %s (%s개 파티션, %s일 보존)\n' "$topic" "$partitions" "$days"
done <<'TOPICS'
tmi.posts.changed.v1    6  7
tmi.comments.changed.v1 6  7
tmi.chat.changed.v1     6  3
tmi.activity.recorded.v1 6  7
tmi.ops.recorded.v1      3  7
tmi.dlq.quarantined.v1      1 14
TOPICS
