# 항상 켜 두는 Spark 작업(data-pipelines/transforms/post_surge.py). 설치 방법은 README.md
FROM apache/spark:3.5.8-python3
USER root
# Kafka 커넥터. Spark 3.5.8이 정한 버전이며 Spark를 올릴 때 함께 바꾼다.
ADD --chmod=644 --checksum=sha256:d2b7068eabce2a1267103625e58efae32f7ee384db1cbc22424532ad2ed95fb4 https://repo1.maven.org/maven2/org/apache/spark/spark-sql-kafka-0-10_2.12/3.5.8/spark-sql-kafka-0-10_2.12-3.5.8.jar /opt/spark/jars/
ADD --chmod=644 --checksum=sha256:85f44359b60943d262f37d1327ebb7931fe47e0392286fe3023299e25b84b0d8 https://repo1.maven.org/maven2/org/apache/spark/spark-token-provider-kafka-0-10_2.12/3.5.8/spark-token-provider-kafka-0-10_2.12-3.5.8.jar /opt/spark/jars/
ADD --chmod=644 --checksum=sha256:9d0a9058c8ede79db6e54ae378ed16fe8d1bead2894635a4aa6aa0b7981668c6 https://repo1.maven.org/maven2/org/apache/kafka/kafka-clients/3.4.1/kafka-clients-3.4.1.jar /opt/spark/jars/
ADD --chmod=644 --checksum=sha256:ea0505ee7515e58b1ac0e686e4d1a5d9f7d808e251a61bc371aa0595b9963f83 https://repo1.maven.org/maven2/org/apache/commons/commons-pool2/2.11.1/commons-pool2-2.11.1.jar /opt/spark/jars/
# 이미지의 Python 3.10을 지원하는 버전. 백엔드의 SQLAlchemy 2.1은 3.10에서 설치되지 않는다.
RUN pip install --no-cache-dir -q sqlalchemy==2.0.59 pymysql==1.2.4 \
    && mkdir /checkpoint && chown spark:spark /checkpoint
COPY data-pipelines/transforms/post_surge.py /app/
USER spark
# MASTER는 Spark가 계산할 곳. 지금은 이 컨테이너 안이고, 여러 대로 늘리면 접속 정보 파일에서 바꾼다.
ENV PYTHONUNBUFFERED=1 CHECKPOINT_DIR=/checkpoint MASTER=local[2]
CMD ["/opt/spark/bin/spark-submit", "--driver-memory", "1g", "/app/post_surge.py"]
