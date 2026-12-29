package tmi;

import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.JsonNodeFactory;
import com.fasterxml.jackson.databind.node.ObjectNode;
import java.math.BigDecimal;
import java.math.BigInteger;
import java.time.Instant;
import java.time.format.DateTimeFormatter;
import java.time.format.DateTimeFormatterBuilder;
import java.util.Map;
import java.util.Set;
import org.apache.kafka.common.config.ConfigDef;
import org.apache.kafka.common.config.ConfigException;
import org.apache.kafka.connect.data.Schema;
import org.apache.kafka.connect.data.Struct;
import org.apache.kafka.connect.errors.DataException;
import org.apache.kafka.connect.header.ConnectHeaders;
import org.apache.kafka.connect.transforms.Transformation;
import org.apache.kafka.connect.source.SourceRecord;

/** DB의 신규 Outbox INSERT를 기존 서비스의 Kafka 메시지로 변환한다. */
public final class OutboxWire implements Transformation<SourceRecord> {
    private static final String MINIMUM_ID = "minimum.id";
    private static final String ACTIVITY_TOPIC = "tmi.activity.recorded.v1";
    private static final String HEARTBEAT_PREFIX = "__debezium-heartbeat.";
    private static final ObjectMapper JSON = new ObjectMapper();
    private static final DateTimeFormatter UTC_MILLIS = new DateTimeFormatterBuilder()
        .appendInstant(3).toFormatter();
    private static final Set<String> DIRECT_TYPES = Set.of(
        "ad.clicked", "ad.exposed", "ad.hidden", "ad.served", "ad.viewed",
        "post.exposed", "post.viewed", "search.completed", "video.watched"
    );
    private static final Set<String> COMMENT_TYPES = Set.of(
        "comment.created", "comment.updated", "comment.deleted", "comment.hidden", "comment.restored"
    );
    private static final Set<String> CHAT_TYPES = Set.of(
        "message.created", "message.updated", "message.deleted"
    );
    private static final Set<String> USER_TYPES = Set.of(
        "like.added", "like.removed", "bookmark.added", "bookmark.removed"
    );
    private static final Set<String> FOLLOW_TYPES = Set.of("follow.created", "follow.removed");
    private BigInteger minimumId;

    @Override
    public ConfigDef config() {
        return new ConfigDef().define(
            MINIMUM_ID, ConfigDef.Type.STRING, ConfigDef.Importance.HIGH, "First CDC-owned Outbox ID"
        );
    }

    @Override
    public void configure(Map<String, ?> props) {
        try {
            minimumId = new BigInteger(config().parse(props).get(MINIMUM_ID).toString());
            if (minimumId.signum() <= 0 || minimumId.bitLength() > 64) {
                throw new NumberFormatException();
            }
        } catch (NumberFormatException e) {
            throw new ConfigException("minimum.id must be a positive unsigned BIGINT");
        }
    }

    @Override
    public SourceRecord apply(SourceRecord record) {
        if (record.topic().startsWith(HEARTBEAT_PREFIX)) {
            // 첫 업무 쓰기 전에도 Connect가 스트리밍 시작 위치를 커밋할 수 있게 한다.
            return record.newRecord(
                record.topic(), null, Schema.STRING_SCHEMA, record.topic(), Schema.BYTES_SCHEMA,
                new byte[] {'{', '}'}, record.timestamp()
            );
        }
        if (!(record.value() instanceof Struct envelope)
            || envelope.schema().field("op") == null || !"c".equals(envelope.getString("op"))) {
            return null;
        }
        Struct row = envelope.getStruct("after");
        BigInteger id = unsigned(row.get("id"));
        if (id.compareTo(minimumId) < 0) {
            return null;
        }
        String type = row.getString("event_type");
        int version = ((Number) row.get("schema_version")).intValue();
        Route route = route(type, version);
        if (route == null) {
            return null;
        }
        String uuid = row.getString("event_id");
        try {
            JsonNode payload = JSON.readTree(row.getString("payload"));
            JsonNode value;
            if (DIRECT_TYPES.contains(type)) {
                value = payload.get("activity_event");
                if (value == null && "search.completed".equals(type)) {
                    return null; // 예전 검색 Outbox는 행동 메시지 형식이 없다.
                }
                if (value == null || !uuid.equals(value.path("event_id").asText())
                    || !type.equals(value.path("event_type").asText())
                    || value.path("schema_version").asInt() != version) {
                    throw new DataException("Inconsistent activity envelope");
                }
                payload = value.path("payload");
            } else {
                value = businessEvent(row, id, uuid, type, version, payload);
            }
            JsonNode key = payload.get(route.key());
            if (key == null || (!key.isIntegralNumber() && !(key.isNull() && route.nullable()))) {
                throw new DataException("Invalid Outbox key");
            }
            ConnectHeaders headers = new ConnectHeaders();
            headers.addString("event_type", type);
            headers.addString("schema_version", Integer.toString(version));
            headers.addString("outbox_id", id.toString());
            headers.addString("outbox_event_id", uuid);
            return record.newRecord(
                route.topic(), null, Schema.OPTIONAL_STRING_SCHEMA,
                key.isNull() ? null : key.asText(), Schema.BYTES_SCHEMA,
                JSON.writeValueAsBytes(value), record.timestamp(), headers
            );
        } catch (JsonProcessingException e) {
            throw new DataException("Invalid Outbox JSON");
        }
    }

    private static ObjectNode businessEvent(
        Struct row, BigInteger id, String uuid, String type, int version, JsonNode payload
    ) {
        ObjectNode event = JsonNodeFactory.instance.objectNode();
        event.put("event_id", uuid);
        event.put("event_seq", id);
        event.put("event_type", type);
        event.put("schema_version", version);
        Instant occurredAt = Instant.ofEpochMilli(((Number) row.get("occurred_at")).longValue());
        event.put("occurred_at", UTC_MILLIS.format(occurredAt));
        event.put("aggregate_type", row.getString("aggregate_type"));
        event.put("aggregate_id", unsigned(row.get("aggregate_id")));
        event.set("payload", payload);
        return event;
    }

    private static BigInteger unsigned(Object value) {
        if (value instanceof BigDecimal decimal) {
            return decimal.toBigIntegerExact();
        }
        return new BigInteger(value.toString());
    }

    private static Route route(String type, int version) {
        if (version == 2 && COMMENT_TYPES.contains(type)) {
            return new Route("tmi.comments.changed.v1", "post_id", false);
        }
        if (version != 1) {
            return null;
        }
        if (CHAT_TYPES.contains(type)) {
            return new Route("tmi.chat.changed.v1", "room_id", false);
        }
        if (FOLLOW_TYPES.contains(type)) {
            return new Route(ACTIVITY_TOPIC, "follower_id", false);
        }
        if (USER_TYPES.contains(type) || DIRECT_TYPES.contains(type)) {
            return new Route(ACTIVITY_TOPIC, "user_id", DIRECT_TYPES.contains(type));
        }
        return null;
    }

    @Override
    public void close() {}

    private record Route(String topic, String key, boolean nullable) {}
}
