package tmi;

import com.fasterxml.jackson.core.JsonParser;
import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.core.JsonToken;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.io.IOException;
import java.math.BigDecimal;
import java.math.BigInteger;
import java.nio.ByteBuffer;
import java.nio.CharBuffer;
import java.nio.charset.CharacterCodingException;
import java.nio.charset.CodingErrorAction;
import java.nio.charset.StandardCharsets;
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
    private static final String ALL_MINIMUM_ID = "all.minimum.id";
    private static final String ACTIVITY_TOPIC = "tmi.activity.recorded.v1";
    private static final String ACTIVITY_ENVELOPE = "activity_event";
    private static final String HEARTBEAT_PREFIX = "__debezium-heartbeat.";
    private static final ObjectMapper JSON = new ObjectMapper();
    private static final DateTimeFormatter UTC_MILLIS = new DateTimeFormatterBuilder()
        .appendInstant(3).toFormatter();
    private static final Set<String> DIRECT_TYPES = Set.of(
        "ad.clicked", "ad.exposed", "ad.hidden", "ad.served", "ad.viewed",
        "feed.served", "post.exposed", "post.interest_restored", "post.not_interested",
        "post.viewed", "search.completed", "search.refined", "search.result_clicked",
        "search.served", "video.watched"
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
    private static final Route OPS = new Route("tmi.ops.recorded.v1", null, false);
    // Python 발행기(data-pipelines/ingestion/kafka/publisher.py)의 ROUTES와 같다. 그 밖의 종류는 OPS다.
    private static final Map<String, Route> KIND_ROUTES = Map.of(
        "post", new Route("tmi.posts.changed.v1", "post_id", false),
        "comment", new Route("tmi.comments.changed.v1", "post_id", false),
        "message", new Route("tmi.chat.changed.v1", "room_id", false),
        "like", new Route(ACTIVITY_TOPIC, "user_id", false),
        "bookmark", new Route(ACTIVITY_TOPIC, "user_id", false),
        "repost", new Route(ACTIVITY_TOPIC, "user_id", false),
        "follow", new Route(ACTIVITY_TOPIC, "follower_id", false)
    );
    private static final Set<String> CONTENT_KINDS = Set.of("post", "comment");
    private BigInteger minimumId;
    private BigInteger allMinimumId;

    @Override
    public ConfigDef config() {
        return new ConfigDef()
            .define(MINIMUM_ID, ConfigDef.Type.STRING, ConfigDef.Importance.HIGH,
                "First CDC-owned Outbox ID")
            .define(ALL_MINIMUM_ID, ConfigDef.Type.STRING, "", ConfigDef.Importance.HIGH,
                "First Outbox ID for which CDC owns every event type; empty keeps the original set");
    }

    @Override
    public void configure(Map<String, ?> props) {
        Map<String, Object> parsed = config().parse(props);
        minimumId = id(parsed.get(MINIMUM_ID).toString(), MINIMUM_ID);
        String all = parsed.get(ALL_MINIMUM_ID).toString();
        allMinimumId = all.isEmpty() ? null : id(all, ALL_MINIMUM_ID);
        if (allMinimumId != null && allMinimumId.compareTo(minimumId) < 0) {
            throw new ConfigException(ALL_MINIMUM_ID + " must not be below " + MINIMUM_ID);
        }
    }

    private static BigInteger id(String text, String name) {
        try {
            BigInteger value = new BigInteger(text);
            if (value.signum() <= 0 || value.bitLength() > 64) {
                throw new NumberFormatException();
            }
            return value;
        } catch (NumberFormatException e) {
            throw new ConfigException(name + " must be a positive unsigned BIGINT");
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
        String uuid = row.getString("event_id");
        String text = row.getString("payload");
        try {
            JsonNode payload = JSON.readTree(text);
            boolean all = allMinimumId != null && id.compareTo(allMinimumId) >= 0;
            boolean direct = DIRECT_TYPES.contains(type)
                && (all ? payload.has(ACTIVITY_ENVELOPE) : version == 1);
            Route route = direct
                ? new Route(ACTIVITY_TOPIC, "user_id", true)
                : all ? fullRoute(type, version) : route(type, version);
            if (route == null) {
                return null;
            }
            byte[] value;
            JsonNode keySource;
            if (direct) {
                JsonNode activity = payload.get(ACTIVITY_ENVELOPE);
                if (activity == null && "search.completed".equals(type)) {
                    return null; // 예전 검색 Outbox는 행동 메시지 형식이 없다.
                }
                if (activity == null || !uuid.equals(activity.path("event_id").asText())
                    || !type.equals(activity.path("event_type").asText())
                    || activity.path("schema_version").asInt() != version) {
                    throw new DataException("Inconsistent activity envelope");
                }
                keySource = activity.path("payload");
                value = activityEvent(text);
            } else {
                keySource = payload;
                value = businessEvent(row, id, uuid, type, version, text);
            }
            String key;
            if (route.key() == null) {
                key = unsigned(row.get("aggregate_id")).toString();
            } else {
                JsonNode field = keySource.get(route.key());
                if (field == null
                    || (!field.isIntegralNumber() && !(field.isNull() && route.nullable()))) {
                    throw new DataException("Invalid Outbox key");
                }
                key = field.isNull() ? null : field.asText();
            }
            ConnectHeaders headers = new ConnectHeaders();
            headers.addString("event_type", type);
            headers.addString("schema_version", Integer.toString(version));
            headers.addString("outbox_id", id.toString());
            headers.addString("outbox_event_id", uuid);
            return record.newRecord(
                route.topic(), null, Schema.OPTIONAL_STRING_SCHEMA, key, Schema.BYTES_SCHEMA,
                value, record.timestamp(), headers
            );
        } catch (JsonProcessingException e) {
            throw new DataException("Invalid Outbox JSON");
        } catch (IOException e) {
            throw new DataException("Outbox JSON write failed");
        }
    }

    /** 행동 이벤트는 저장한 원래 메시지를 그대로 보낸다. */
    private static byte[] activityEvent(String text) throws IOException {
        StringBuilder out = new StringBuilder(text.length());
        try (JsonParser parser = JSON.getFactory().createParser(text)) {
            parser.nextToken();
            while (parser.nextToken() == JsonToken.FIELD_NAME) {
                parser.nextToken();
                if (ACTIVITY_ENVELOPE.equals(parser.currentName())) {
                    copy(parser, out);
                    break;
                }
                parser.skipChildren();
            }
        }
        return utf8(out);
    }

    private static byte[] businessEvent(
        Struct row, BigInteger id, String uuid, String type, int version, String payload
    ) throws IOException {
        Instant occurredAt = Instant.ofEpochMilli(((Number) row.get("occurred_at")).longValue());
        StringBuilder out = new StringBuilder(payload.length() + 256);
        out.append("{\"event_id\":");
        string(uuid, out);
        out.append(",\"event_seq\":").append(id).append(",\"event_type\":");
        string(type, out);
        out.append(",\"schema_version\":").append(version).append(",\"occurred_at\":");
        string(UTC_MILLIS.format(occurredAt), out);
        out.append(",\"aggregate_type\":");
        string(row.getString("aggregate_type"), out);
        out.append(",\"aggregate_id\":").append(unsigned(row.get("aggregate_id")))
            .append(",\"payload\":");
        try (JsonParser parser = JSON.getFactory().createParser(payload)) {
            parser.nextToken();
            copy(parser, out);
        }
        return utf8(out.append('}'));
    }

    /**
     * Python json.dumps(ensure_ascii=False, separators=(",", ":"))와 같은 문자열로 옮긴다.
     * 숫자는 DB에 저장된 표기(Python repr)를 그대로 쓴다. Jackson의 실수·이모지 표기는 Python과 다르다.
     */
    private static void copy(JsonParser parser, StringBuilder out) throws IOException {
        int depth = 0;
        boolean comma = false; // 앞에 같은 단계의 값이 있다.
        do {
            JsonToken token = parser.currentToken();
            if (token == JsonToken.END_OBJECT || token == JsonToken.END_ARRAY) {
                out.append(token == JsonToken.END_OBJECT ? '}' : ']');
                depth--;
                comma = true;
                continue;
            }
            if (comma) {
                out.append(',');
            }
            comma = true;
            switch (token) {
                case START_OBJECT -> { out.append('{'); depth++; comma = false; }
                case START_ARRAY -> { out.append('['); depth++; comma = false; }
                case FIELD_NAME -> { string(parser.currentName(), out); out.append(':'); comma = false; }
                case VALUE_STRING -> string(parser.getText(), out);
                case VALUE_NUMBER_INT, VALUE_NUMBER_FLOAT -> out.append(parser.getText());
                case VALUE_TRUE -> out.append("true");
                case VALUE_FALSE -> out.append("false");
                case VALUE_NULL -> out.append("null");
                default -> throw new DataException("Unexpected Outbox JSON token");
            }
        } while (depth > 0 && parser.nextToken() != null);
    }

    /** Python json의 문자열 이스케이프(ensure_ascii=False) */
    private static void string(String value, StringBuilder out) {
        out.append('"');
        for (int i = 0; i < value.length(); i++) {
            char c = value.charAt(i);
            switch (c) {
                case '"' -> out.append("\\\"");
                case '\\' -> out.append("\\\\");
                case '\n' -> out.append("\\n");
                case '\r' -> out.append("\\r");
                case '\t' -> out.append("\\t");
                case '\b' -> out.append("\\b");
                case '\f' -> out.append("\\f");
                default -> {
                    if (c < 0x20) {
                        out.append(String.format("\\u%04x", (int) c));
                    } else {
                        out.append(c);
                    }
                }
            }
        }
        out.append('"');
    }

    private static byte[] utf8(CharSequence text) {
        // Python은 짝 없는 서로게이트를 UTF-8로 바꾸지 못해 발행을 멈춘다. 같은 행에서 멈춘다.
        try {
            ByteBuffer bytes = StandardCharsets.UTF_8.newEncoder()
                .onMalformedInput(CodingErrorAction.REPORT)
                .onUnmappableCharacter(CodingErrorAction.REPORT)
                .encode(CharBuffer.wrap(text));
            byte[] result = new byte[bytes.remaining()];
            bytes.get(result);
            return result;
        } catch (CharacterCodingException e) {
            throw new DataException("Invalid Outbox text");
        }
    }

    private static BigInteger unsigned(Object value) {
        if (value instanceof BigDecimal decimal) {
            return decimal.toBigIntegerExact();
        }
        return new BigInteger(value.toString());
    }

    /** all.minimum.id 전의 범위. 2026-12-29 운영 배포와 같다. */
    private static Route route(String type, int version) {
        if (version == 2 && COMMENT_TYPES.contains(type)) {
            return KIND_ROUTES.get("comment");
        }
        if (version != 1) {
            return null;
        }
        if (CHAT_TYPES.contains(type)) {
            return KIND_ROUTES.get("message");
        }
        if (FOLLOW_TYPES.contains(type)) {
            return KIND_ROUTES.get("follow");
        }
        if (USER_TYPES.contains(type)) {
            return KIND_ROUTES.get("like");
        }
        return null;
    }

    /** all.minimum.id부터의 범위. Python 발행기가 보내던 모든 종류다. */
    private static Route fullRoute(String type, int version) {
        if ("search.completed".equals(type)) {
            return null; // 행동 메시지 형식이 없는 예전 검색 기록
        }
        String kind = type.split("\\.", 2)[0];
        if (version == 1 && CONTENT_KINDS.contains(kind)) {
            return null; // 버전 1 글·댓글에는 내용이 없어 받는 쪽이 쓸 수 없다.
        }
        return KIND_ROUTES.getOrDefault(kind, OPS);
    }

    @Override
    public void close() {}

    private record Route(String topic, String key, boolean nullable) {}
}
