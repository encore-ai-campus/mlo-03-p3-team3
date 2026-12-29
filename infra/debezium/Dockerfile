FROM maven:3.9-eclipse-temurin-17 AS build
WORKDIR /src
COPY pom.xml .
COPY src src
RUN mvn -B -ntp package

FROM quay.io/debezium/connect:3.2@sha256:bb7a4e3e44afe245fbb5b84b2acb3d8f29cceb9d6ab97d84d32311c7b167126c
RUN set -eu; \
    curl -fsSL https://repo.maven.apache.org/maven2/io/debezium/debezium-connector-mariadb/3.2.7.Final/debezium-connector-mariadb-3.2.7.Final-plugin.tar.gz -o /tmp/mariadb.tar.gz; \
    echo '52c943c953d65f546f6639b79a23c2985c4c1ae7c74534a70c2eddb033735fb2  /tmp/mariadb.tar.gz' | sha256sum -c -; \
    rm -r /kafka/connect/debezium-connector-mariadb; \
    tar -xzf /tmp/mariadb.tar.gz -C /kafka/connect; \
    rm /tmp/mariadb.tar.gz
COPY --from=build /src/target/outbox-wire-1.0.0.jar /kafka/connect/debezium-connector-mariadb/
