# 서비스별 배포 경로

각 서비스의 배포 작업은 저장소 루트에서 시작합니다. 빌드 산출물과 대기 슬롯 경로는 서비스별로 지정합니다.

| 배포 대상 | Vue 빌드 디렉터리 | FastAPI 실행 디렉터리 |
| --- | --- | --- |
| SNS | `services/sns/frontend` | `services/sns/backend` |
| 관리자 | `services/admin/frontend` | `services/admin/backend` |
| 광고주 | `services/advertiser/frontend` | `services/advertiser/backend` |

- Vue는 대상 폴더에서 `npm ci`와 `npm run build`를 실행하고 `dist/`를 해당 호스트에 배포합니다.
- FastAPI 배포에는 대상 서비스의 `backend/` 디렉터리를 사용하고 그 디렉터리에서 `python -m uvicorn main:app`으로 실행합니다. 컨테이너로 배포할 경우 이 디렉터리를 Docker 빌드 컨텍스트로 사용합니다.
- HAProxy는 호스트별로 대상을 구분합니다. 각 호스트의 `/api/`는 그 서비스의 FastAPI로, 화면 요청은 해당 Nginx로 전달합니다. SNS WebSocket도 SNS FastAPI에 전달합니다. 기본 로컬 모드에서는 각 Nginx의 `/media/` 경로가 동일한 저장소를 참조합니다. [MinIO 전환](../../docs/minio-media.md) 시에는 세 호스트의 미디어 요청을 SNS API로 보내며, 서비스별 S3 환경 파일과 프록시 설정을 별도로 적용합니다.
- SNS 호스트의 기존 `/admin` 즐겨찾기를 유지하려면 관리자 호스트로 리다이렉트합니다. 관리자와 광고주는 각 호스트에서 로그인합니다.
- 서버별 `ALLOWED_ORIGINS`와 `COOKIE_SECURE=1`을 설정합니다. 각 대기 슬롯에서 화면과 `/api/health`를 확인한 뒤 트래픽을 전환합니다.
- DB 마이그레이션은 [공통 설치·검증 절차](../../database/schema/README.md)를 따릅니다.

## 서버 배치와 배포 스크립트

SNS·관리자·광고주는 **같은 계층 안에서 세 앱을 함께** 배포합니다. 화면과 API의 blue/green 전환은 별개입니다. [HAProxy 요청 경로](../haproxy/README.md#요청-경로)에서 Host별 화면 포트와 API 포트를 확인하세요.

- `deploy: backend`는 대기 FastAPI 서버 한 대에 세 백엔드를 설치합니다. 각 포트의 `/api/health`와 OpenAPI 제목을 확인한 뒤 세 API 풀을 한 번에 전환합니다.
- `deploy: frontend`는 대기 Nginx 서버 한 대에 세 화면을 설치합니다. 설치기는 80번 포트에 Host별로 요청해 응답을 배포한 `index.html`과 비교합니다. 실제 [화면 라우팅](../nginx/README.md)은 서비스별 포트를 사용합니다.

| 서비스 | FastAPI 포트 | FastAPI 폴더 | systemd 유닛 | Nginx 화면 폴더 |
| --- | --- | --- | --- | --- |
| SNS | 8000 | `/opt/sns` | `sns-fastapi` | `/var/www/html` |
| 광고주 | 8010 | `/opt/tmi-advertiser` | `tmi-advertiser` | `/var/www/tmi-advertiser` |
| 관리자 | 8020 | `/opt/tmi-admin` | `tmi-admin` | `/var/www/tmi-admin` |

| 파일 | 하는 일 |
| --- | --- |
| [install_backend.sh](install_backend.sh) | 대기 FastAPI 서버에 세 백엔드를 설치하고 포트별 응답을 확인합니다. 하나라도 실패하면 모두 배포 전으로 되돌립니다. |
| [switch_haproxy.py](switch_haproxy.py) | API 세 포트나 화면 세 포트의 연결을 한 번에 전환합니다. 실패하면 이전 설정으로 되돌립니다. |
| [install_frontend.sh](install_frontend.sh) | 대기 Nginx 서버에 세 화면을 설치하고 주소별 응답을 확인합니다. 실패하면 이전 화면으로 되돌립니다. |
| [install_data_pipelines.sh](install_data_pipelines.sh) | FastAPI 서버에 발행기와 컨슈머의 새 코드를 설치합니다. 켜져 있던 서비스만 새 코드로 다시 켜고, 계속 켜져 있지 않으면 이전 코드로 되돌립니다. |
| [package_spark.sh](package_spark.sh) | Gateway 전용으로 승인한 한 커밋의 타이머·실행 코드와 별도 설치기를 묶고 파일을 확인합니다. 전송이나 설치는 하지 않습니다. |
| [install_spark.sh](install_spark.sh) | [Spark VM](../spark/README.md)에 새 코드를 설치하고 켭니다. Kafka와 DB에 닿지 못하면 이전 코드로 되돌립니다. |
| [install_simulator.py](install_simulator.py) | 시뮬레이션 PC의 [가상 사용자 실행기](../../simulation/live/README.md)를 잠깐 멈추고 새 코드로 바꿉니다. 다시 돌지 못하면 이전 코드로 되돌립니다. root가 필요 없고, 동시 접속을 재는 시간에는 설치하지 않습니다. |

관리자와 광고주 유닛은 배포할 때 `sns-fastapi` 유닛을 복사해 만들고, 폴더·포트·쿠키 이름만 바꿉니다. 가상환경은 `/opt/sns/.venv` 하나를 함께 씁니다.

SNS는 서버의 코어 수만큼, 많아도 4개까지 프로세스를 띄웁니다(`WEB_CONCURRENCY`, [install_backend.sh](install_backend.sh)). 채팅 알림과 빈도 제한 횟수는 [peers.py](../../services/sns/backend/tmi_sns/common/peers.py)가 모든 프로세스에 함께 전합니다. 프로세스마다 메모리 약 100MB와 DB 연결 최대 15개를 더 쓰고, MariaDB가 받는 연결은 모두 151개입니다.

### 화면과 API 자동 배포

[Jenkinsfile.web](Jenkinsfile.web) 하나를 두 작업이 함께 씁니다. 라벨 판정, 묶음 만들기, 알림은 [web_deploy.py](../../scripts/web_deploy.py)가 합니다. `main`에 병합된 배포 PR의 라벨에 이 작업의 대상이 없으면 건너뜁니다.

| 작업 설정 | `backend` | `frontend` |
| --- | --- | --- |
| `TARGET` | `backend` | `frontend` |
| `HOSTS` | `mlo-03-fastapi-blue=<IP>,mlo-03-fastapi-green=<IP>` | `mlo-03-nginx-blue=<IP>,mlo-03-nginx-green=<IP>` |
| `HA_STATS` | `http://<HAProxy IP>:9000/stats;csv` | 같음 |
| `SITES` | 비워 둠 | `<SNS 주소> <관리자 주소> <광고주 주소>` |
| 시작 | GitHub push | GitHub push |

작업은 `Pipeline script from SCM`(브랜치 `main`, 파일 `infra/jenkins/Jenkinsfile.web`)으로 두고, 위 네 값은 문자열 매개변수의 기본값으로 넣습니다. push 시작은 작업 설정에서만 켭니다.

**Jenkins 화면에 있던 파이프라인에서 바꾸는 순서**

1. 기존 두 작업의 `config.xml`을 저장합니다. 되돌릴 때 씁니다.
2. 새 작업 `backend-scm`, `frontend-scm`을 위 설정으로 만들되 **push 시작은 켜지 않습니다**.
3. `main`의 마지막 커밋이 해당 작업의 배포 대상이 아닐 때 새 작업을 직접 실행합니다. `배포 생략`으로 끝나고 디스코드 알림이 없으면 정상입니다. 방금 전환을 마친 커밋에서 다시 시작하면 알림 없이 건너뜁니다.
4. 새 작업을 사용 안 함으로 바꾼 뒤, 기존 작업에 같은 매개변수와 `Pipeline script from SCM`을 넣습니다. 이름과 빌드 번호가 이어져 배포 기록과 콘솔 주소가 그대로입니다.
5. 기존 작업을 배포 생략 커밋에서 한 번 직접 실행한 다음 **push 시작을 다시 켭니다**. 예전 파이프라인이 켠 push 시작은 첫 실행 때 꺼집니다. 켜지 않으면 병합해도 배포되지 않습니다.

- **되돌리기**: 작업의 정의를 `Pipeline script`로 바꿔 저장해 둔 내용을 붙여 넣고 push 시작이 켜져 있는지 확인합니다. 서버에 설치된 서비스는 바뀌지 않습니다.
- **두 작업이 함께 배포하지 않게**: 같은 대상에서 push로 시작하는 작업은 항상 하나만 둡니다. 새 작업을 켜기 전에 기존 작업을 끕니다. `backend`와 `frontend`는 지금처럼 동시에 돌 수 있고, HAProxy 설정은 서버의 잠금으로 한 번에 하나만 바꿉니다.

### 데이터 배포 범위

- 수집 서버의 `install_data_pipelines.sh`와 Gateway의 `install_spark.sh`는 별도 작업입니다. 수집 서버에 `transforms`를 설치해도 Gateway의 systemd 예약은 바뀌지 않습니다. [Spark 설치 순서](../spark/README.md#설치-순서)에서 패키지 생성, 설치 전 검사와 전환 단계를 확인하세요.
- 발행기와 컨슈머를 배포하는 묶음에는 [하루 집계](../../data-pipelines/transforms/README.md) 폴더 `data-pipelines/transforms`도 넣습니다. 없으면 설치가 서비스를 바꾸기 전에 멈춥니다.
- 발행기와 컨슈머는 blue/green과 관계없이 동작하므로 두 서버에 모두 설치합니다. 코드를 바꾸는 몇 초 동안 생긴 이벤트는 DB와 Kafka에 남아 있다가 이어서 처리됩니다. 세 백엔드 배포와 따로 실행합니다.

### 데이터 파이프라인과 Spark 자동 설치

**지금은 Jenkins 없이 각 서버가 스스로 설치합니다.** [auto_install.sh](auto_install.sh)를 한 번 켜 두면 09~22시에 매시간 `main`을 확인합니다.

| 서버 | 설치하는 것 | 확인 시각 |
| --- | --- | --- |
| `gateway` | Spark | 매시 28분 |
| `fastapi-01` | 발행기, 컨슈머 | 매시 35분 |
| `fastapi-02` | 발행기, 컨슈머 | 매시 45분 |

- 바뀐 코드의 판단과 `hold.txt`의 쉬는 시간은 아래 Jenkins 방식과 같습니다. 설치에 실패한 커밋은 다시 설치하지 않고, `SparkBatchFailed` 경보로 알립니다.
- 끌 때는 그 서버에서 `auto_install.sh off spark` 또는 `off data`를 실행합니다. 아래의 Jenkins 예약을 켜기 전에 먼저 끕니다.

[Jenkinsfile.data](Jenkinsfile.data) 하나를 두 작업이 함께 씁니다. 지난번 성공한 빌드 뒤에 설치할 코드가 바뀌었을 때만 설치합니다([data_deploy.py](../../scripts/data_deploy.py)). 문서와 시험만 바뀌면 건너뜁니다.

| 작업 설정 | `data-pipelines` | `spark` |
| --- | --- | --- |
| `TARGET` | `data` | `spark` |
| `HOSTS` | `mlo-03-fastapi-blue=<IP>,mlo-03-fastapi-green=<IP>` | `mlo-03-gateway=<IP>` |
| 시작 | GitHub push, 매일 09:20 | 09:15부터 23:15까지 매시 15분 |

- 작업은 `Pipeline script from SCM`(브랜치 `main`, 파일 `infra/jenkins/Jenkinsfile.data`)으로 만들고, 위 두 값은 문자열 매개변수의 기본값으로 넣습니다. 시작 시각에는 `TZ=Asia/Seoul`을 먼저 적습니다.
- `gateway`에 접속하는 계정에는 설치 권한(root 또는 비밀번호 없는 `sudo`)이 필요합니다. Spark는 `--check`를 통과한 뒤에만 설치합니다.
- **설치를 쉬는 시간**은 [hold.txt](hold.txt)에 적습니다. 그 사이에 바뀐 코드는 쉬는 시간이 끝난 뒤 첫 예약에서 설치합니다. 화면과 API 배포에는 적용되지 않으므로, 그 시간에는 배포 PR을 병합하지 않습니다.
- 설치에 실패한 커밋은 저절로 다시 설치하지 않습니다. 원인을 고친 새 커밋을 올리거나 직접 `Build with Parameters`를 누릅니다. 쉬는 시간은 직접 눌러도 지킵니다.
- 직접 누르면 `data`는 바뀐 코드가 없어도 다시 설치합니다. Spark는 같은 커밋이면 설치기가 `already installed`로 끝내므로 멈춘 실시간 작업을 살리지 못합니다.
- 새 Spark 배치는 파일만 설치하고 예약은 켜지 않습니다.
- 다음 변경은 준비를 마칠 때까지 `hold.txt`로 막습니다: `tmi-search-batch@*.timer` 내용, 먼저 필요한 DB 열과 권한, 체크포인트 이름, 앞 작업의 새 파일이 있어야 하는 배치.
- Kafka 브로커와 Debezium은 여기서 설치하거나 다시 켜지 않습니다.

### 실행 환경

- 가상 사용자 실행기는 시뮬레이션 PC가 매일 `main`에서 받아 갑니다([설치 방법](../../simulation/live/README.md#새-코드-설치)). Jenkins의 SSH 서버 목록에 이 PC가 없기 때문입니다. 등록되면 같은 스크립트를 Jenkins에서 부를 수 있습니다.
- 서버 주소는 저장소에 두지 않고 Jenkins 작업에서 넘깁니다.

### HAProxy와 Nginx에 필요한 설정

아래가 없으면 배포는 서비스 전환 전에 멈춥니다.

- HAProxy에 8000, 8010, 8020 포트의 `backend`가 하나씩 이상 있고, 각각 blue와 green 서버를 `server <이름> <IP>:<포트> check` 형식으로 둡니다. 세 `backend` 모두 같은 쪽에 `backup`을 붙입니다. `backend` 이름은 자유이지만 SNS는 `fastapi-server`, 서버 이름은 `fastapi1`·`fastapi2`를 유지합니다.
- 두 Nginx 서버에 관리자와 광고주 주소의 `server` 블록을 만들고 `root`를 위 화면 폴더로 지정합니다.
