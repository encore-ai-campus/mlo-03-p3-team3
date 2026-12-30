# TMI 배포와 장애 진단

증상이 나타난 요청이나 작업을 기준으로 확인할 구성 요소와 복구 절차를 찾으세요. 개발 환경에서 앱을 실행하려면 [로컬 실행 가이드](local/README.md)를 따르세요.

## 증상별 진단

먼저 영향받은 앱, 요청 경로, 발생 시각과 마지막 정상 응답을 기록하세요. 조회 권한으로 상태와 로그를 대조하고, 수집이 끊긴 구간은 0건으로 해석하지 마세요.

| 증상 | 먼저 확인할 곳 | 다음 확인 |
| --- | --- | --- |
| 한 앱의 화면만 열리지 않음 | [HAProxy의 Host와 화면 포트](haproxy/README.md#요청-경로) | 해당 [Nginx 가상 호스트](nginx/README.md)의 `index.html`과 화면이 요청한 JS 파일을 대조하세요. |
| 화면은 열리지만 API가 실패함 | [앱별 FastAPI 포트와 대기 슬롯](jenkins/README.md#서버-배치와-배포-스크립트) | 같은 Host의 `/api/health` 응답과 HAProxy가 선택한 서버를 확인하세요. |
| 이미지나 첨부를 열 수 없음 | [저장 방식별 전달 경로](nginx/README.md#미디어와-검증) | 두 슬롯의 설정과 요청 권한을 확인하세요. 이관 중이면 [쓰기 재개 전후의 복구 조건](../docs/minio-media.md#중단과-복구)을 구분하세요. |
| 새 글이나 수정 내용이 검색에 반영되지 않음 | [게시물 변경과 색인](monitoring/SEARCH_PIPELINE.md#index) | [Logstash 출력](logstash/README.md#ls05--출력-순서-및-복구)과 [Elasticsearch 읽기 별칭](elasticsearch/README.md)에서 같은 게시물의 버전을 대조하세요. |
| 검색 결과는 보이지만 이용 통계가 늦음 | [검색 행동과 Spark](monitoring/SEARCH_PIPELINE.md#spark) | 행동 이벤트 입력량, 스트리밍 처리율, 마지막 커밋 시각을 비교하세요. |
| 전날의 검색 품질 결과가 비어 있음 | [검색 배치 실행 이력](monitoring/README.md#검색-배치-실행-이력) | [예약 시각과 선행 작업](../data-pipelines/transforms/README.md#검색-배치-예약)을 대조하세요. 미실행·실패·성공 0건·조회 실패를 구분하세요. |
| 대시보드 값이 비어 있음 | [수집 상태](monitoring/SEARCH_PIPELINE.md#collect) | 마지막 수집 시각과 수집 대상의 상태를 확인한 뒤 [경보](monitoring/README.md#이벤트-파이프라인-경보)를 확인하세요. |

## 배포 단위와 복구

[배포 스크립트](jenkins/README.md)는 대상별로 적용 범위가 다릅니다. 변경 전에는 실제 활성 슬롯, 설치 버전, 진행 중인 작업을 확인하고 이전 설정과 복구에 필요한 파일을 보관하세요.

| 대상 | 함께 바뀌는 범위 | 확인과 복구 |
| --- | --- | --- |
| 앱 화면 | 대기 Nginx 서버에 SNS·관리자·광고주 화면을 함께 설치합니다. | [Host별 화면 검사](nginx/README.md)와 [설치 실패 시 복원](jenkins/README.md#서버-배치와-배포-스크립트)을 확인하세요. |
| 앱 API | 대기 FastAPI 서버의 세 앱을 검사한 뒤 세 API 풀을 함께 전환합니다. | [활성·대기 슬롯](haproxy/README.md#설정값과-슬롯)과 [전환 스크립트](jenkins/switch_haproxy.py)를 대조하세요. |
| 이벤트 발행·적재 | 두 FastAPI 서버에 [Python 발행기](../data-pipelines/ingestion/kafka/README.md)와 [MongoDB 컨슈머](../data-pipelines/ingestion/mongodb/README.md)를 설치합니다. 실행 중이던 서비스만 재시작합니다. | [Kafka 토픽과 권한](kafka/README.md)을 확인하세요. [Debezium](debezium/README.md)의 발행 경계를 바꾸는 경우 [전환과 복구 절차](../docs/handoff/debezium-outbox-cutover.md)를 따르세요. |
| Spark | Gateway에서 스트리밍과 일반·검색 배치 예약을 관리합니다. 패키지 생성과 설치는 별도 단계입니다. | [설치 전 점검](spark/README.md#설치-순서)과 [전환 후 확인과 복구](spark/README.md#전환-후-확인과-복구)를 따르세요. |

저장소의 프록시 설정 사본, [관제 시안](monitoring/README.md), [MinIO 전환 절차](../docs/minio-media.md)는 적용 여부를 대상 환경에서 확인해야 합니다. 날짜가 있는 [Gateway 조사 기록](spark/README.md#2026-12-30-gateway-읽기-전용-조사)은 당시의 실행 결과입니다. [재처리](../data-pipelines/workflows/README.md) 전에는 대상일의 정기 실행과 재시도가 겹치지 않는지 확인하세요.
