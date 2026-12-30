# Spark VM 준비와 배포

Spark 작업은 모두 [HDFS·YARN 클러스터](#클러스터yarn에서-돌리기)에서 돕니다. 작업을 보내고 지켜보는 곳은 `gateway` VM 한 대이고, 계산은 워커가 나눠 맡습니다. Docker 없이 systemd 서비스로 켭니다.

| 파일 | 하는 일 |
| --- | --- |
| [prepare_vm.sh](prepare_vm.sh) | `gateway`에 Kafka 연결 파일, Python 패키지, 접속 정보 폴더를 준비합니다 |
| [install_spark.sh](../jenkins/install_spark.sh) | 새 코드를 설치하고, 실패하면 이전 코드로 되돌립니다 |

## VM 크기

가장 작은 크기로 시작하고, 모자라면 VM을 끄고 늘립니다. 역할이 같은 VM은 크기도 같게 둡니다.

| VM | CPU | 메모리 | 쓸 수 있는 디스크 | 역할 |
| --- | ---: | ---: | ---: | --- |
| `gateway` | 2 | 6GB | 10GB | 클러스터로 작업 보내기 |
| `hdfs-master-01`~`03` | 1 | 2GB | 19GB | 파일 위치와 작업 배정 관리 |
| `hdfs-worker-01`~`03` | 2 | 4GB | 40GB | 파일 저장과 계산 |

- `gateway`에서는 작업마다 메모리를 1.2GB까지 씁니다. 항상 켜 두는 작업 3개와 배치 1개가 한도까지 써도 4.8GB입니다.
- **`gateway`가 꺼지면 Spark 작업이 모두 멈춥니다.** 다시 켜면 항상 켜 두는 작업은 멈춘 곳부터 이어서 읽습니다.
- 밀린 기록은 한 번에 모두 읽습니다. 나눠 읽으면 파티션마다 시각이 달라 뒤처진 기록이 버려집니다. 5일치 30만 건으로 시험했고, 이보다 훨씬 많이 밀리면 실행기 메모리부터 확인합니다.
- VM이 있는 PC는 항상 켜 두고 절전을 끕니다. 멈춘 동안의 기록은 Kafka 보존 기간(7일) 안이면 다시 켰을 때 이어서 읽습니다.

## 처음 한 번 준비

1. VMware에서 Ubuntu 이미지를 **새 이름과 새 폴더**로 가져옵니다. 켜기 전에 위 크기로 바꾸고 네트워크를 Bridged로 둡니다. 복제한 VM은 MAC 주소를 새로 만듭니다.
2. VM 화면에서 고정 IP를 정하고 다른 서버와 겹치지 않는지 확인합니다.
3. 디스크를 늘렸으면 Ubuntu에서도 늘립니다. 먼저 `lsblk`로 장치 이름을 확인합니다. 아래는 Ubuntu Server 기본 설치의 이름입니다.

   ```bash
   sudo growpart /dev/sda 3
   sudo pvresize /dev/sda3
   sudo lvextend -l +100%FREE -r /dev/ubuntu-vg/ubuntu-lv
   ```

4. 준비 스크립트를 VM으로 보내 실행합니다. Spark를 내려받는 데 10분쯤 걸릴 수 있습니다. 다시 실행해도 접속 정보는 바뀌지 않습니다.

   ```bash
   sudo bash prepare_vm.sh gateway
   ```

5. `/etc/tmi-spark/spark.env`에 Kafka와 DB 주소를 채웁니다. DB 주소는 작은따옴표로 감싸고, 그 안의 비밀번호는 URL 인코딩합니다. **Kafka는 계정과 인증서 없이 접속합니다(`PLAINTEXT`).** 로그인이나 암호화를 쓰는 Kafka라면 [나머지 `KAFKA_*` 값](../../docs/design/kafka-event-spec.md)도 이 파일에 적습니다.
6. DB 계정을 준비합니다. [필요한 권한](../../data-pipelines/transforms/POST_SURGE.md#켜기)

## 배포

FastAPI의 blue/green과 관계없으므로 따로 배포합니다. Jenkins가 서비스 파일과 작업 코드가 있는 두 폴더를 묶어 VM으로 보내고 `install_spark.sh <묶음> <VM의 IP>`를 root로 실행합니다. 묶음 이름은 커밋으로 정합니다.

```bash
git archive --format=tar.gz -o "$SHA.tar.gz" "$SHA" infra/systemd data-pipelines/transforms
```

```text
/opt/spark                        Spark. prepare_vm.sh가 설치
/opt/tmi-spark/.venv              작업이 쓰는 Python 패키지
/opt/tmi-spark/releases/<커밋>/   배포할 때마다 생기는 코드
/opt/tmi-spark/current            지금 쓰는 코드
/etc/tmi-spark/                   접속 정보. 배포해도 그대로
/var/lib/tmi-spark/               읽은 위치와 세던 값. 배포해도 그대로
```

- 새 코드를 불러와 본 뒤에 바꿔 켭니다. 여기서 실패하면 돌고 있는 작업은 그대로입니다.
- Spark나 Python 패키지의 버전을 바꿀 때는 `prepare_vm.sh`를 고쳐 VM에서 다시 실행한 뒤 배포합니다.
- 새 코드가 첫 묶음을 읽어 저장하고 `ready`를 남겨야 성공입니다. 밀린 기록이 많으면 그 뒤로도 이어서 읽습니다. DB나 Kafka에 닿지 못하거나 꺼지면 이전 코드로 되돌립니다.
- **세는 방식을 바꾸면 `post_surge.py`의 `CHECKPOINT` 번호를 올립니다.** 올리지 않으면 작업이 꺼지거나, 꺼지지 않고 이전 방식으로 세던 값과 섞입니다. 번호를 올리면 Kafka에 남은 기록부터 다시 셉니다.
- 작업을 더할 때는 `data-pipelines/transforms`에 코드를 넣고 `install_spark.sh`의 `streams`에 파일 이름을 추가합니다. 배치는 `batches`에 넣고 같은 이름의 `.timer`를 만듭니다. 항상 켜 두는 새 작업도 준비가 끝나면 `ready`를 출력해야 하고, 다른 작업과 같은 체크포인트 폴더를 쓰지 않습니다.

상태는 `gateway`에서 확인합니다. Spark 화면은 YARN 화면의 작업 목록에서 엽니다.

```bash
systemctl status tmi-spark-cluster@post_surge
journalctl -u tmi-spark-cluster@post_surge -n 20
```

## 클러스터(YARN)에서 돌리기

`install_spark.sh`가 `gateway`에 아래 작업을 모두 켭니다.

| 항상 켜 두는 작업 | 정해진 시각의 배치 |
| --- | --- |
| [`post_surge`](../../data-pipelines/transforms/POST_SURGE.md), [`usage_hourly`](../../data-pipelines/transforms/USAGE_HOURLY.md), [`abuse_watch`](../../data-pipelines/transforms/ABUSE_WATCH.md) | [`members_daily`](../../data-pipelines/transforms/MEMBERS_DAILY.md) 새벽 4시 30분, [`content_hourly`](../../data-pipelines/transforms/CONTENT_HOURLY.md) 매시 10분, [`trend_daily`](../../data-pipelines/transforms/TREND_DAILY.md) 새벽 4시 50분, [`lake_daily`](../../data-pipelines/transforms/LAKE_DAILY.md) 새벽 5시 20분, [`usage_daily`](../../data-pipelines/transforms/USAGE_HOURLY.md#다음-날-확정하기) 새벽 5시 40분, [`ad_mart`](../../data-pipelines/transforms/AD_MART.md) 새벽 6시, [`member_retention`](../../data-pipelines/transforms/MEMBER_RETENTION.md) 새벽 6시 10분, [`creator_weekly`](../../data-pipelines/transforms/CREATOR_WEEKLY.md) 새벽 6시 30분 |

| 파일 | 하는 일 |
| --- | --- |
| [tmi-spark-cluster@.service](../systemd/tmi-spark-cluster@.service) | 클러스터에서 항상 켜 두는 작업 |
| [tmi-spark-batch@.service](../systemd/tmi-spark-batch@.service) | 한 번 돌고 끝나는 배치. 실패하면 10분 간격으로 세 번까지 |
| `tmi-spark-batch@<작업>.timer` | 배치를 실행할 시각 |
| [run_batch.sh](../../data-pipelines/transforms/run_batch.sh) | 배치 하나를 YARN으로 보냅니다. 다시 계산할 때도 씁니다 |

작업 하나가 1,152MB를 쓰고, 밀린 기록에서 기억할 것이 많은 `post_surge`만 1,536MB를 씁니다. 워커는 한 대에 2,560MB씩 모두 7,680MB를 내줍니다. 지금은 항상 켜 두는 작업 3개와 배치 1개로 4,992MB입니다.

### 준비

1. `gateway`가 클러스터에 붙어 있어야 합니다. `/etc/hadoop`, `/opt/hadoop`, `/opt/spark`와 작업 크기를 적은 `/opt/spark/conf/yarn.conf`를 씁니다. 지금은 관리자 384MB, 실행기 768MB입니다. `post_surge`는 코드에서 실행기를 1,152MB로 늘립니다.
2. **YARN의 `yarn.scheduler.capacity.maximum-am-resource-percent`를 0.5로 올립니다.** 기본값 0.1이면 항상 켜 둔 작업 하나로 관리자 몫이 다 차서 두 번째 작업과 배치가 시작하지 못하고 계속 기다립니다.
3. `gateway`에서 `sudo bash prepare_vm.sh gateway`를 실행합니다. Kafka 연결 파일과 Python 패키지를 더하고, 작업을 보낼 때마다 올리지 않도록 Spark 파일을 HDFS에 한 번 둡니다.
4. `/etc/tmi-spark/spark.env`를 채우고, DB 계정에 `gateway`의 주소를 허용합니다. 필요한 권한과 값(`member_retention`의 `RETENTION_START` 등)은 작업마다 안내에 있습니다.
5. [배포](#배포)와 같은 방법으로 설치합니다. 배치는 항상 켜 두는 작업이 Kafka와 DB에 닿은 것을 확인한 뒤에 예약됩니다.

읽은 위치와 세던 값은 HDFS의 `/user/tmi-spark/checkpoints`에 있습니다. 배치는 한 번에 하나만 돌고, 겹치면 앞의 것이 끝날 때까지 기다립니다.

```bash
systemctl status 'tmi-spark-cluster@*'
systemctl list-timers 'tmi-spark-batch@*'
journalctl -u tmi-spark-batch@members_daily -n 20
```

### 실행 간격

처음 정한 값입니다. 운영에서 걸리는 시간을 본 뒤 조정합니다. 대부분 한 번에 30초 안팎이 걸립니다.

| 작업 | 간격 | 이유 |
| --- | --- | --- |
| `usage_hourly` | 1분 | 화면의 현재 값 |
| `abuse_watch` | 1분 | 도배를 빨리 알립니다 |
| `post_surge` | 1분 | 최근 5분의 변화를 봅니다 |
| `content_hourly` | 매시 10분 | 한 시간 단위 값이라 더 자주 돌아도 새 값이 없습니다. 10분은 늦게 도착하는 기록을 기다립니다. |
| `members_daily` | 매일 04:30 | 하루가 끝나야 셀 수 있습니다. 04:00의 [체류 시간 집계](../../data-pipelines/transforms/README.md)와 DB 사용을 나눕니다. |
| `trend_daily` | 매일 04:50 | 앞 배치가 실패해 다시 하더라도 대부분 끝난 뒤입니다. |
| `lake_daily` | 매일 05:20 | 1~2분 걸려 가장 깁니다. 짧은 배치를 먼저 끝냅니다. |
| `usage_daily` | 매일 05:40 | 화면에는 이미 잠정값이 있어 가장 급하지 않습니다. |
| `ad_mart` | 매일 06:00 | `lake_daily`가 정리한 표를 읽습니다. 다시 하더라도 끝났을 때입니다. |
| `member_retention` | 매일 06:10 | `db_daily`(05:50)의 글 사본 뒤, 회원 사본을 읽는 `feed_daily`(06:20)와 `creator_weekly`(06:30) 앞입니다. |

배치 간격은 `infra/systemd/tmi-spark-batch@<작업>.timer`의 `OnCalendar`를 고치고 다시 배포하면 바뀝니다. 스트리밍의 1분은 `usage_hourly.py`의 `processingTime`입니다.

지난 날짜를 다시 계산하는 방법은 [재처리 안내](../../data-pipelines/workflows/README.md)에 있습니다.
