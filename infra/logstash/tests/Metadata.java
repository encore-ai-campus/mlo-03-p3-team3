import java.util.*;
import org.apache.kafka.clients.admin.*;
import org.apache.kafka.common.TopicPartition;

// Admin API만 사용한다. 구독, 오프셋 변경, 메시지 발행은 수행하지 않는다.
class Metadata {
    public static void main(String[] args) throws Exception {
        var topic = "tmi.posts.changed.v1";
        var group = "tmi-es-posts";
        var cfg = Map.<String, Object>of(
            "bootstrap.servers", "192.168.0.208:9093",
            "security.protocol", "PLAINTEXT",
            "default.api.timeout.ms", 15000,
            "request.timeout.ms", 10000);
        try (var admin = Admin.create(cfg)) {
            var info = admin.describeTopics(List.of(topic)).allTopicNames().get().get(topic);
            var offsets = admin.listConsumerGroupOffsets(group).partitionsToOffsetAndMetadata().get();
            var requests = new HashMap<TopicPartition, OffsetSpec>();
            for (var part : info.partitions()) {
                requests.put(new TopicPartition(topic, part.partition()), OffsetSpec.latest());
            }
            var end = admin.listOffsets(requests).all().get();
            for (var part : info.partitions()) {
                var tp = new TopicPartition(topic, part.partition());
                var committed = offsets.get(tp);
                long last = end.get(tp).offset();
                System.out.printf("partition=%d leader=%d replicas=%d isr=%d committed=%s end=%d lag=%s%n",
                    part.partition(), part.leader() == null ? -1 : part.leader().id(),
                    part.replicas().size(), part.isr().size(),
                    committed == null ? "-" : committed.offset(), last,
                    committed == null ? "-" : last - committed.offset());
            }
            var desc = admin.describeConsumerGroups(List.of(group)).describedGroups().get(group).get();
            System.out.println("state=" + desc.groupState() + " members=" + desc.members().size());
            for (var m : desc.members()) {
                System.out.printf("client=%s partitions=%d%n", m.clientId(), m.assignment().topicPartitions().size());
            }
        } catch (Exception error) {
            System.err.println(error.getClass().getSimpleName() + " cause=" +
                (error.getCause() == null ? "unknown" : error.getCause().getClass().getSimpleName()));
            System.exit(1);
        }
    }
}
