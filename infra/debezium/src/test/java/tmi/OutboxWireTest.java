package tmi;

import static org.junit.jupiter.api.Assertions.assertArrayEquals;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.io.InputStream;
import java.math.BigDecimal;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.stream.Stream;
import org.apache.kafka.common.config.ConfigException;
import org.apache.kafka.connect.data.Decimal;
import org.apache.kafka.connect.data.Schema;
import org.apache.kafka.connect.data.SchemaBuilder;
import org.apache.kafka.connect.data.Struct;
import org.apache.kafka.connect.header.Header;
import org.apache.kafka.connect.source.SourceRecord;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.MethodSource;

/** wire-cases.json은 Python 발행기 message()가 만든 바이트다(tests/backend/tests/events/test_outbox_wire_cases.py). */
class OutboxWireTest {
    private static final Schema ID = Decimal.builder(0).build();
    private static final Schema ROW = SchemaBuilder.struct()
        .field("id", ID).field("event_id", Schema.STRING_SCHEMA)
        .field("event_type", Schema.STRING_SCHEMA).field("schema_version", Schema.INT16_SCHEMA)
        .field("aggregate_type", Schema.STRING_SCHEMA).field("aggregate_id", ID)
        .field("payload", Schema.STRING_SCHEMA).field("occurred_at", Schema.INT64_SCHEMA)
        .build();
    private static final Schema ENVELOPE = SchemaBuilder.struct()
        .field("op", Schema.STRING_SCHEMA).field("after", ROW).build();

    static Stream<JsonNode> cases() throws Exception {
        try (InputStream in = OutboxWireTest.class.getResourceAsStream("wire-cases.json")) {
            List<JsonNode> cases = new ArrayList<>();
            new ObjectMapper().readTree(in).forEach(cases::add);
            return cases.stream();
        }
    }

    static OutboxWire wire(String minimum, String all) {
        OutboxWire wire = new OutboxWire();
        Map<String, String> props = new HashMap<>(Map.of("minimum.id", minimum));
        if (all != null) {
            props.put("all.minimum.id", all);
        }
        wire.configure(props);
        return wire;
    }

    static SourceRecord insert(JsonNode row, String op) {
        Struct after = new Struct(ROW)
            .put("id", new BigDecimal(row.get("id").asText()))
            .put("event_id", row.get("event_id").asText())
            .put("event_type", row.get("event_type").asText())
            .put("schema_version", (short) row.get("schema_version").asInt())
            .put("aggregate_type", row.get("aggregate_type").asText())
            .put("aggregate_id", new BigDecimal(row.get("aggregate_id").asText()))
            .put("payload", row.get("payload").asText())
            .put("occurred_at", row.get("occurred_at_ms").asLong());
        Struct value = new Struct(ENVELOPE).put("op", op).put("after", after);
        return new SourceRecord(Map.of(), Map.of(), "tmi-outbox-cdc.tmi.event_outbox", 0,
            null, null, ENVELOPE, value, 1L);
    }

    static String header(SourceRecord record, String name) {
        Header header = record.headers().lastWithName(name);
        return header == null ? null : header.value().toString();
    }

    @ParameterizedTest(name = "{0}")
    @MethodSource("cases")
    void everyTypeMatchesPythonBytes(JsonNode c) {
        JsonNode row = c.get("row");
        SourceRecord record = wire("64144", "64144").apply(insert(row, "c"));
        JsonNode expected = c.get("expected");
        if (expected.isNull()) {
            assertNull(record, c.get("name").asText());
            return;
        }
        assertNotNull(record);
        assertEquals(expected.get("topic").asText(), record.topic());
        assertEquals(expected.get("key").isNull() ? null : expected.get("key").asText(), record.key());
        assertEquals(expected.get("value").asText(),
            new String((byte[]) record.value(), StandardCharsets.UTF_8));
        assertArrayEquals(expected.get("value").asText().getBytes(StandardCharsets.UTF_8),
            (byte[]) record.value());
        expected.get("headers").fields().forEachRemaining(
            h -> assertEquals(h.getValue().asText(), header(record, h.getKey())));
        assertEquals(row.get("id").asText(), header(record, "outbox_id"));
        assertEquals(row.get("event_id").asText(), header(record, "outbox_event_id"));
    }

    @ParameterizedTest(name = "{0}")
    @MethodSource("cases")
    void withoutAllBoundaryOnlyTheOriginalSetIsSent(JsonNode c) {
        JsonNode row = c.get("row");
        String type = row.get("event_type").asText();
        String kind = type.split("\\.")[0];
        boolean original = (kind.equals("comment") && row.get("schema_version").asInt() == 2)
            || List.of("like", "bookmark", "follow", "message").contains(kind)
            || (row.get("payload").asText().startsWith("{\"activity_event\""));
        for (OutboxWire wire : List.of(wire("64144", null), wire("64144", "99999999"))) {
            SourceRecord record = wire.apply(insert(row, "c"));
            if (original && !c.get("expected").isNull()) {
                assertArrayEquals(c.get("expected").get("value").asText().getBytes(StandardCharsets.UTF_8),
                    (byte[]) record.value());
            } else {
                assertNull(record, c.get("name").asText());
            }
        }
    }

    @ParameterizedTest(name = "{0}")
    @MethodSource("cases")
    void rowsBeforeTheBoundaryAndNonInsertsAreIgnored(JsonNode c) {
        assertNull(wire("99999999", null).apply(insert(c.get("row"), "c")));
        assertNull(wire("64144", "64144").apply(insert(c.get("row"), "u")));
        assertNull(wire("64144", "64144").apply(insert(c.get("row"), "d")));
        assertNull(wire("64144", "64144").apply(insert(c.get("row"), "r")));
    }

    @Test
    void allBoundaryCannotPrecedeTheFirstBoundary() {
        assertThrows(ConfigException.class, () -> wire("64144", "64143"));
        assertThrows(ConfigException.class, () -> wire("64144", "0"));
    }
}
