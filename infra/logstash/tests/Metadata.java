import java.nio.file.*;
import java.util.*;
import org.apache.kafka.clients.admin.Admin;

// Admin API만 사용한다. subscribe, poll, offset 변경, 메시지 발행은 수행하지 않는다.
class Metadata {
    public static void main(String[] args) throws Exception {
        var props = new Properties();
        try (var input = Files.newInputStream(Path.of(args[0]))) {
            props.load(input);
        }
        var dir = Path.of("/etc/logstash/certs/tmi-kafka");
        var topic = "tmi.posts.changed.v1";
        var group = "tmi-es-posts";
        var cfg = Map.<String,Object>ofEntries(
            Map.entry("bootstrap.servers", "192.168.0.208:9093"),
            Map.entry("security.protocol", "SASL_SSL"),
            Map.entry("sasl.mechanism", "PLAIN"),
            Map.entry("sasl.jaas.config", props.getProperty("sasl.jaas.config")),
            Map.entry("ssl.truststore.type", "PKCS12"),
            Map.entry("ssl.truststore.location", dir.resolve("kafka.p12").toString()),
            Map.entry("ssl.truststore.password", Files.readString(dir.resolve("trust.pass")).strip()),
            Map.entry("ssl.endpoint.identification.algorithm", "https"),
            Map.entry("default.api.timeout.ms", 15000),
            Map.entry("request.timeout.ms", 10000));
        try (var admin = Admin.create(cfg)) {
            var info = admin.describeTopics(List.of(topic)).allTopicNames().get().get(topic);
            for (var part : info.partitions()) {
                System.out.printf("partition=%d leader=%d replicas=%d isr=%d%n",
                    part.partition(), part.leader().id(), part.replicas().size(), part.isr().size());
            }
            var offsets = admin.listConsumerGroupOffsets(group).partitionsToOffsetAndMetadata().get();
            System.out.println("offset entries=" + offsets.size());
            offsets.forEach((part, value) -> {
                if (part.topic().equals(topic)) System.out.println(part.partition() + "=" + value.offset());
            });
        } catch (Exception error) {
            System.err.println(error.getClass().getSimpleName() + " cause=" +
                (error.getCause() == null ? "unknown" : error.getCause().getClass().getSimpleName()));
            System.exit(1);
        }
    }
}
