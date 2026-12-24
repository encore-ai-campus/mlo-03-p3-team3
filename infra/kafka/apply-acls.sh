#!/usr/bin/env bash
set -euo pipefail

: "${KAFKA_HOME:?Kafka 설치 경로를 지정하세요}"
: "${KAFKA_BOOTSTRAP_SERVERS:?브로커 주소를 지정하세요}"
: "${KAFKA_ADMIN_CONFIG:?관리자 설정 파일 경로를 지정하세요}"

acls=("$KAFKA_HOME/bin/kafka-acls.sh"
  --bootstrap-server "$KAFKA_BOOTSTRAP_SERVERS"
  --command-config "$KAFKA_ADMIN_CONFIG"
  --add --resource-pattern-type literal)

"${acls[@]}" --allow-principal User:tmi_publisher --operation Write \
  --topic tmi.posts.changed.v1 --topic tmi.comments.changed.v1 --topic tmi.chat.changed.v1 \
  --topic tmi.activity.recorded.v1 --topic tmi.ops.recorded.v1
"${acls[@]}" --allow-principal User:tmi_activity_api --operation Write \
  --topic tmi.activity.recorded.v1

while read -r principal topic group; do
  "${acls[@]}" --allow-principal "User:$principal" --operation Read \
    --topic "$topic" --group "$group"
done <<'READERS'
tmi_logstash        tmi.posts.changed.v1    tmi-es-posts
tmi_mongo_posts     tmi.posts.changed.v1    tmi-mongo-posts
tmi_mongo_comments  tmi.comments.changed.v1 tmi-mongo-comments
tmi_mongo_chat      tmi.chat.changed.v1     tmi-mongo-chat
tmi_mongo_activity  tmi.activity.recorded.v1 tmi-mongo-activity
tmi_dlq_reader      tmi.dlq.quarantined.v1      tmi-dlq-review
READERS

# 감시 프로그램은 밀린 수만 봅니다. 메시지를 읽는 권한은 주지 않습니다.
"${acls[@]}" --allow-principal User:tmi_monitor --operation Describe \
  --topic tmi.posts.changed.v1 --topic tmi.comments.changed.v1 --topic tmi.chat.changed.v1 \
  --topic tmi.activity.recorded.v1 --topic tmi.dlq.quarantined.v1 \
  --group tmi-es-posts --group tmi-mongo-posts --group tmi-mongo-comments \
  --group tmi-mongo-chat --group tmi-mongo-activity

# MongoDB 컨슈머는 명세 §10의 오류 메타데이터만 DLQ에 기록합니다.
"${acls[@]}" --operation Write --topic tmi.dlq.quarantined.v1 \
  --allow-principal User:tmi_mongo_posts --allow-principal User:tmi_mongo_comments \
  --allow-principal User:tmi_mongo_chat --allow-principal User:tmi_mongo_activity
