# 통합 관제 시안의 시스템 모니터링

서버·API·DB와 데이터 파이프라인은 Grafana에서 분리해 본다. 두 JSON은 대시보드 가져오기용 초안이다. 저장소에 이 파일을 추가해도 서비스나 알림이 자동으로 실행되지는 않는다.

1. 개인 검증용 Grafana의 대시보드 가져오기에서 각 JSON을 선택한다. 동일 UID의 기존 대시보드를 덮어쓰지 않는다.
2. 상단 메트릭 저장소에서 Prometheus를 선택한다. 권한은 Grafana 폴더 단위로 설정한다.
3. 실제 수집기의 이름과 라벨을 대조한다. 서버는 node_exporter 계열, DB는 mysqld_exporter 계열, Kafka는 kafka_exporter 계열, API는 status 라벨이 있는 요청 카운터와 초 단위 지연 히스토그램을 가정한다. HAProxy는 proxy와 state 라벨을 사용한다. 전체 P95는 히스토그램 버킷을 합친 뒤 계산한다.
4. Outbox, Kafka 소비 지연, 격리 지표는 [파이프라인 감시](../../data-pipelines/ingestion/kafka/README.md#파이프라인-감시)가 내보낸다. 경보 규칙은 [`tmi-pipeline.rules.yml`](tmi-pipeline.rules.yml)이다. Spark와 집계의 `tmi_*` 이름은 아직 생산자와 합의할 지표 후보이다. 수집기가 제공하지 않는 항목은 비어 있다. 개발 Compose에는 Grafana, Prometheus와 수집기를 포함하지 않는다.

누락 지표와 대상 중단을 구별한다. 예를 들어 `up == 0`과 `absent(up{job="api"})`를 실제 job 이름에 맞춰 별도 규칙으로 검증한다. 미수집 구간을 0으로 채우지 않는다. 운영 경보 수신처, 재알림 주기 및 재처리 승인은 운영 환경에서 별도로 정한다.
