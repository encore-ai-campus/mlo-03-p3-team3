# Spark VM 준비와 배포

항상 켜 두는 Spark 작업을 돌리는 VM입니다. Docker 없이 VM에 Spark를 설치하고 systemd 서비스로 켭니다. **지금은 한 대로 시작하고, 같은 크기의 VM을 더해 클러스터로 늘릴 수 있게 자리를 잡아 둡니다.** 지금 도는 작업은 [관심 급증 게시물 찾기](../../data-pipelines/transforms/POST_SURGE.md) 하나입니다.

| 파일 | 하는 일 |
| --- | --- |
| [prepare_vm.sh](prepare_vm.sh) | 새 VM에 이름, Java 17, Spark 3.5.8, 접속 정보 폴더를 준비합니다 |
| [tmi-spark@.service](../systemd/tmi-spark@.service) | 작업을 항상 켜 두는 systemd 서비스. 작업마다 하나씩 켭니다 |
| [install_spark.sh](../jenkins/install_spark.sh) | 새 코드를 설치하고, 실패하면 이전 코드로 되돌립니다 |

## VM 크기

가장 작은 크기로 시작하고, 모자라면 VM을 끄고 늘립니다. 모든 VM을 같은 크기로 만듭니다.

| VM | CPU | 메모리 | 디스크 | 역할 | 시기 |
| --- | ---: | ---: | ---: | --- | --- |
| `spark-01` | 1 | 2GB | 40GB | 작업 실행. 늘린 뒤에는 관리 역할도 함께 | 지금 |
| `spark-02`, `spark-03` | 1 | 2GB | 40GB | 계산만 나눠 맡음 | 필요할 때 |

- 작업 하나가 CPU 1개와 메모리 1.5GB까지 씁니다. CPU 1개로 밀린 노출 기록 60만 건을 읽는 시험에서 메모리를 최대 1.2GB 썼습니다. **2GB VM에는 작업을 하나만 켭니다.**
- 밀린 기록은 1분에 1만 건씩 나눠 읽습니다. 한 번에 모두 읽으면 메모리가 넘쳐 작업이 꺼집니다.
- IP는 이어진 번호 세 개를 처음부터 정해 둡니다. 나중에 Kafka와 MariaDB의 허용 주소를 한 번에 정리할 수 있습니다.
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
   sudo bash prepare_vm.sh spark-01
   ```

5. `/etc/tmi-spark/spark.env`에 접속 정보를 채우고, Kafka CA 파일을 `/etc/tmi-spark/kafka-ca.pem`에 권한 644로 둡니다. 비밀번호는 작은따옴표로 감싸고, DB 주소 안의 비밀번호는 URL 인코딩합니다.
6. DB와 Kafka 계정을 준비합니다. [필요한 권한](../../data-pipelines/transforms/POST_SURGE.md#켜기)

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
- 작업을 더할 때는 `data-pipelines/transforms`에 코드를 넣고 `install_spark.sh`의 `jobs`에 파일 이름을 추가합니다. 새 작업도 준비가 끝나면 `ready`를 출력해야 하고, 다른 작업과 같은 체크포인트 폴더를 쓰지 않습니다.

상태는 VM에서 확인합니다. Spark 화면은 VM 안에서만 열리므로 `ssh -L 4040:127.0.0.1:4040 <계정>@<VM IP>`로 접속한 뒤 `http://localhost:4040`에서 봅니다.

```bash
systemctl status tmi-spark@post_surge
journalctl -u tmi-spark@post_surge -n 20
```

## 클러스터로 늘릴 때

`batch` 처리 시간이 실행 간격인 1분에 가까워지거나, 작업이 늘어 한 대의 CPU와 메모리가 모자랄 때 늘립니다. **한 PC에 VM을 더하면 계산만 나눠집니다.** PC가 꺼지면 모두 멈추므로 고장에 대비하려면 다른 PC에 둡니다.

| 바꿀 것 | 내용 |
| --- | --- |
| 계산할 곳 | `spark.env`에 `MASTER=spark://spark-01:7077`. 지금은 서비스 파일의 기본값 `local[2]` |
| 통신 | `spark.env`에 `SPARK_LOCAL_IP=<VM IP>`. 지금은 VM 안에서만 통신 |
| Spark | `spark-01`에서 `/opt/spark/sbin/start-master.sh`, 나머지에서 `start-worker.sh`를 켜는 서비스 추가 |
| 체크포인트 | 모든 VM이 함께 쓰는 저장소(NFS나 HDFS)로 이동. 세던 값을 worker가 직접 저장하기 때문 |
| 파일 | 모든 VM의 같은 위치에 Kafka CA 파일 |

집계 코드는 바꾸지 않습니다. 클러스터 구성은 아직 만들거나 시험하지 않았습니다.
