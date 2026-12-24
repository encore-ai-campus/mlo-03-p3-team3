# 최근 5분 관심 급증 게시물 (Spark)

[post_surge.py](post_surge.py)는 항상 켜 두는 Spark Structured Streaming 작업입니다. Kafka의 행동 기록을 읽어 **지금 갑자기 관심이 몰린 글**을 `tmi_analytics.post_surge_5m`에 표시합니다. [행동 이벤트 명세 §9.3](../../docs/design/behavior-events.md#93-실시간)

```mermaid
flowchart LR
    A["Kafka 행동 토픽"] --> B["Spark: 5분 구간을 1분마다 글별로 셈"]
    B --> C["직전 1시간 평균과 비교"]
    C --> D["MariaDB post_surge_5m"]
```

## 급증으로 보는 기준

피드 노출만 세고, 관심은 **5초 이상 본 회원 수**입니다. 횟수가 아니라 회원 수로 세므로 한 사람이 새로 고침을 반복해도 올라오지 않습니다. 아래를 모두 넘어야 급증입니다.

| 기준 | 값 | 이유 |
| --- | --- | --- |
| 관심 회원 | 10명 이상 | 적은 수에서 생기는 우연을 뺌 |
| 평소와 비교 | 직전 1시간의 5분 평균의 3배 이상 | 늘 인기 있는 글은 빼고 갑자기 몰린 글만 찾음 |
| 우연과 구분 | 평균 + 표준편차의 5배 이상 | 평균이 낮은 글이 잠깐 튀는 것을 뺌 |

- 값은 실제 데이터가 쌓이기 전의 가정값입니다.
- 본 회원이 5명보다 적은 구간은 저장하지 않고, 비교할 때 관심 회원 2명으로 봅니다.
- 서비스 전체 이용자가 1시간 안에 3배로 늘면 여러 글이 함께 올라올 수 있습니다.
- 기록이 시작된 뒤 첫 1시간은 비교할 "평소"가 모자라 급증이 많게 나옵니다.
- 2분보다 늦게 도착한 기록은 세지 않습니다. 저장한 행은 7일 뒤 지웁니다.

## 켜기

**CPU 2개와 메모리 2GB를 쓸 수 있는 서버에 Docker로 켭니다.** 서비스가 도는 FastAPI와 MariaDB 서버에는 켜지 않습니다. 한 대에서만 켭니다.

1. [020_post_surge_5m.sql](../../database/migrations/020_post_surge_5m.sql)을 적용하고 계정을 만듭니다.

   ```sql
   CREATE USER 'tmi_spark'@'<서버 IP>' IDENTIFIED BY '<비밀번호>';
   GRANT SELECT, INSERT, DELETE ON tmi_analytics.post_surge_5m TO 'tmi_spark'@'<서버 IP>';
   ```

2. Kafka 계정에 `tmi.activity.recorded.v1` 토픽과 `tmi-spark-surge` 그룹의 읽기 권한을 줍니다. MongoDB 컨슈머와 계정을 나눠 씁니다.
3. `infra/spark/.env`를 만듭니다. 커밋하지 않습니다. DB 비밀번호의 특수 문자는 URL 인코딩합니다.

   ```ini
   KAFKA_BOOTSTRAP_SERVERS=<주소>:9093
   KAFKA_SECURITY_PROTOCOL=SASL_SSL
   KAFKA_SASL_MECHANISM=PLAIN
   KAFKA_USERNAME=<계정>
   KAFKA_PASSWORD=<비밀번호>
   ANALYTICS_DATABASE_URL=mysql+pymysql://tmi_spark:<비밀번호>@<MariaDB 주소>:3306/tmi_analytics?charset=utf8mb4
   # 이 서버에 있는 Kafka CA 파일. 컨테이너가 읽을 수 있어야 합니다.
   KAFKA_CA_PATH=/etc/tmi/kafka-ca.pem
   ```

4. 켜고 확인합니다. 1분마다 `batch 번호: windows 구간 수, surges 급증 수`가 나옵니다.

   ```bash
   cd infra/spark
   docker compose up -d --build
   docker compose logs -f --tail 20
   ```

서버를 다시 켜면 자동으로 켜지고, 멈춘 곳부터 이어서 읽습니다. 읽은 위치는 Kafka가 아니라 `checkpoint` 볼륨에 있어 Kafbat의 컨슈머 밀림에는 나오지 않습니다. **집계 방식을 바꾸면 이전 체크포인트를 쓸 수 없어** 볼륨을 지우고 다시 켭니다. 그러면 Kafka에 남은 7일치를 처음부터 다시 셉니다.

## 결과 보기

관리자 화면의 **콘텐츠·상호작용 → 지금 급증한 게시글**에서 봅니다. DB에서 바로 볼 때는 아래를 실행합니다.

```sql
SELECT post_id, window_end, interested, usual
FROM tmi_analytics.post_surge_5m
WHERE is_surge AND window_end > UTC_TIMESTAMP() - INTERVAL 5 MINUTE
ORDER BY interested / usual DESC;
```
