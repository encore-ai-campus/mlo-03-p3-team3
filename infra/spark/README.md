# Spark VM 준비와 배포

`gateway` VM 한 대에서 systemd로 Spark 작업을 제출하고 상태를 확인합니다. [HDFS·YARN 클러스터](#클러스터yarn에서-돌리기)의 워커가 계산을 나눠 맡습니다. Docker는 사용하지 않습니다.

- 새로 배포할 때는 [설치 순서](#설치-순서)와 [전환 후 확인과 복구](#전환-후-확인과-복구)를 따르세요.
- 작업별 예약은 [실행 간격](#실행-간격)에서 확인하세요. [2026년 12월 30일 조사](#2026-12-30-gateway-읽기-전용-조사)는 검색 배치를 선배포했을 당시의 기록입니다.

| 파일 | 하는 일 |
| --- | --- |
| [prepare_vm.sh](prepare_vm.sh) | `gateway`에 Kafka 연결 파일, Python 패키지, 접속 정보 폴더를 준비합니다 |
| [install_spark.sh](../jenkins/install_spark.sh) | 새 코드를 설치하고, 실패하면 이전 코드로 되돌립니다 |
| [auto_install.sh](../jenkins/auto_install.sh) | `main`의 새 Spark 코드를 gateway가 스스로 설치합니다([설명](../jenkins/README.md#데이터-파이프라인과-spark-자동-설치)) |

## VM 크기

가장 작은 크기로 시작하고, 모자라면 VM을 끄고 늘립니다. 역할이 같은 VM은 크기도 같게 둡니다.

| VM | CPU | 메모리 | 쓸 수 있는 디스크 | 역할 |
| --- | ---: | ---: | ---: | --- |
| `gateway` | 2 | 6GB | 10GB | 클러스터로 작업 보내기 |
| `hdfs-master-01`~`03` | 1 | 2GB | 19GB | 파일 위치와 작업 배정 관리 |
| `hdfs-worker-01`~`03` | 2 | 4GB | 40GB | 파일 저장과 계산 |

- `gateway`에서는 메모리를 항상 켜 두는 작업마다 2GB, 배치는 1.2GB까지 씁니다. 실제로는 켜 두는 작업 3개가 하나에 0.4~0.8GB를 쓰고, `user_interest_live`는 하루 관심 이벤트가 150만 건일 때 약 1.4GB입니다. VM에는 8GB를 줍니다.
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

FastAPI의 blue/green과 관계없으므로 따로 배포합니다. [Gateway 패키지 생성기](../jenkins/package_spark.sh)로 서비스 파일과 작업 코드를 묶습니다. 패키지에 포함할 경로는 같은 커밋의 생성 스크립트에서 확인하세요. 승인된 배포 단계에서 VM으로 보내고 `install_spark.sh <묶음> <VM의 IP>`를 root로 실행합니다. 묶음 이름은 커밋으로 정합니다.

[설치 순서](#설치-순서)에 따라 `infra/systemd`, `data-pipelines/transforms`, [표 목록](../../contracts/lake/tables.json)을 담은 묶음과 같은 커밋의 설치기를 함께 준비합니다.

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

## 검색 배치 이관

[검색 정식 예약표](../../data-pipelines/transforms/README.md#검색-배치-예약)와 [#509 선배포 기록](https://github.com/encore-ai-campus/mlo-03-p3-team3/pull/509#issuecomment-8208303274)을 기준으로 합니다. 설치기는 **기존 검색 타이머와 같은 이름과 시각**을 씁니다. 타이머를 하나 더 켜거나 기존 검색 타이머를 껐다 켜지 않습니다. `rank_recent`와 `search_rank_hourly`는 서로 다른 인스턴스입니다.

### 설치 순서

1. 향후 승인된 배포에서만 실행합니다. 기존 `current` 대상, 타이머의 활성·사용 설정과 시각, 서비스·추가 설정 경로, 진행 중인 YARN 작업 및 최근 실행 결과를 기록합니다. 기존 버전 묶음을 보관합니다. `member_retention`과 `creator_weekly`의 DB 권한, 회원 사본 준비, `RETENTION_START` 설정과 담당자 일정을 먼저 확인합니다. [안전 관제 일 배치](../../data-pipelines/transforms/SAFETY_DAILY.md)의 입력과 권한도 확인하세요. 업그레이드에서 미설치 일반 예약은 비활성으로 등록하며 원천·권한·설정·선행 작업을 확인한 뒤 별도 승인으로 활성화합니다.
2. Jenkins 작업공간에서 승인된 커밋을 체크아웃합니다. 같은 SHA를 다시 빌드할 때도 출력 경로는 새 폴더여야 합니다. 묶음에는 검색 Python 코드, 공용 실행기, 이력 검사기, 타이머와 설치 보조 코드가 모두 들어가야 합니다.

   ```bash
   SHA=$(git rev-parse HEAD)
   OUT="$(mktemp -d)/spark-$SHA"
   bash infra/jenkins/package_spark.sh "$SHA" "$OUT"
   tar -tzf "$OUT/$SHA.tar.gz" | grep -E 'tmi-search-batch@|spark_install.py|search_schedule.py|run_batch.sh'
   ```

3. 승인된 전송 절차로 출력 폴더 안의 두 파일을 Gateway의 비공개 배포 디렉터리에 넣습니다. 해당 위치에서 승인된 SHA와 Gateway 주소를 지정합니다. `--check`는 로컬 묶음을 임시 해제하고 실행 파일, 해시, systemd와 잠금 상태를 확인하며 서비스를 변경하지 않습니다. 실패하면 원인 확인 전 전환하지 않습니다.

   ```bash
   sudo bash "install_spark-$SHA.sh" "$SHA.tar.gz" "$GATEWAY_IP" --check
   sudo bash "install_spark-$SHA.sh" "$SHA.tar.gz" "$GATEWAY_IP"
   ```

4. [설치 보조 코드](../systemd/spark_install.py)는 설치된 타이머와 실행 중인 타이머의 합집합을 조회합니다. `Triggers`, 서비스 실행 인자와 모드, 시각을 대조합니다. 일부만 존재하거나 다른 이름의 중복 후보, 미확인 변경, 재시도·대기·실행 중인 검색 서비스 또는 점유된 배치 잠금이 있으면 중단합니다. 미등록 유닛은 임의로 끄지 않습니다.
5. 기존 스트리밍의 시작 상태를 기록하고 배포 링크를 원자적으로 바꿉니다. 각 스트림의 이번 실행에서 `ready`를 확인한 뒤 15초간 재시작 없이 유지되는지 검사합니다. 준비가 길어져도 기존 타이머는 계속 동작합니다. 전환 직전에 다시 검사하며 검색과 lake 예약 직전 90초부터 직후 30초까지는 전환을 보류합니다.
6. 신규 설치 시 [검색 서비스](../systemd/tmi-search-batch@.service)를 사용합니다. 선배포 서버에서는 일치하는 기존 유닛을 유지하고 검색 템플릿과 lake 인스턴스의 `.d/90-current.conf` 두 개를 적용합니다. 기존 509 설정과 선배포 파일은 보존합니다. 검색 서비스는 `/opt/tmi-spark/current`에서 `/bin/bash data-pipelines/transforms/run_batch.sh --scheduled %i`를 호출합니다. 검색 예약의 첫 설치·이관 정책은 유지합니다. 기존 일반 예약은 상태를 보존하고, 업그레이드에서 새 일반 타이머는 `disabled/inactive`로 설치합니다. `--check`에는 활성화하지 않을 예약 목록이 표시됩니다. 확인·승인 후 해당 유닛만 별도로 활성화하며 기존 타이머는 재등록하지 않습니다.
7. 설치 잠금은 `/run/tmi-spark-install.lock`, 배치 잠금은 `/var/lib/tmi-spark/batch.lock`입니다. 공용 잠금은 동시 제출을 막고, 같은 이름의 타이머 유지와 실행 이력 확인은 순차 중복을 막습니다. 시간별 예약은 해당 UTC 정시부터 다음 정시 전까지 같은 작업의 정기 이력이 있으면 중단합니다. 일별 예약은 이력이 있는 날짜를 다시 제출하지 않습니다. 검색 예약은 누락분을 자동으로 보충하지 않습니다. 같은 이름의 묶음은 내용이 다르면 거부하며 동일 릴리스와 유닛 상태가 확인되면 재시작 없이 끝납니다.

### 전환 후 확인과 복구

```bash
readlink -e /opt/tmi-spark/current
systemctl list-timers --all 'tmi-search-batch@*' 'tmi-spark-batch@*'
systemctl show 'tmi-search-batch@*.service' tmi-spark-batch@lake_daily.service \
  -p Id -p WorkingDirectory -p ExecStart -p DropInPaths -p ActiveState -p SubState
systemctl show 'tmi-search-batch@*.timer' -p Id -p Triggers -p Persistent -p LastTriggerUSec -p NextElapseUSecRealtime
systemctl list-jobs
/opt/hadoop/bin/yarn application -list
```

[설치기](../jenkins/install_spark.sh) 기준으로 처음부터 모두 켜면 스트리밍 4개, 일반 예약 14개, [검색 배치 6종의 예약 7개](../../data-pipelines/transforms/README.md#검색-배치-예약)입니다. 업그레이드에서는 원래 켜져 있거나 꺼져 있던 일반 예약 상태를 각각 유지하고 미설치 일반 예약은 비활성으로 등록합니다. 설치된 예약 수와 실제 활성 예약 수를 구분하여 검증합니다. 각 검색 실행 직후 해당 서비스의 저널에서 종료 상태를 확인하고, 조회 권한이 있는 세션에서 아래 이력을 대조합니다. 타이머의 마지막 발동 시각만으로 성공을 판정하지 않습니다.

```sql
SELECT job, partition_dt, is_backfill, status, started_at, ended_at, rows_written
FROM tmi_admin.pipeline_runs
WHERE started_at >= UTC_TIMESTAMP() - INTERVAL 2 DAY
  AND job IN ('search_rank_hourly_recent','content_tag_hourly','lake_daily','trend_daily',
              'search_daily','search_quality_hourly','search_rank_hourly',
              'search_reformulations_daily','keyword_gap_daily')
ORDER BY id DESC LIMIT 100;
```

- 실패하면 설치기가 이번에 켠 신규 타이머만 중지하고 원래 설정 파일, `current`, 활성 스트림을 복구합니다. 기존 타이머의 활성화 여부와 실제 실행 경로를 다시 검사합니다. 설치 전 없던 일반 타이머의 빈 stamp는 실행 흔적이 없을 때만 정리합니다. 복구 확인이 실패하면 반복 설치를 멈추고 남은 작업·실행 이력과 stamp를 조사합니다.
- 배포 완료 후 이전 **정식** 버전으로 되돌릴 때는 검색 예약 체계가 포함된 직전 묶음과 해당 설치기로 사전 검사와 설치를 반복합니다. 기존 정식 예약의 식별자나 시각이 다르면 자동 이관하지 않습니다.
- 첫 이관 후 #509 체계로 복구해야 하는 경우, 검색 예약을 모르는 옛 설치기를 단독으로 돌리지 않습니다. 별도 승인된 작업 창에서 배치와 재시도가 없는지 확인한 뒤 두 잠금을 확보합니다. 이관 때 추가된 두 `90-current.conf`만 내용 대조 후 별도 보관 경로로 옮기고, 전환 전 기록에 따라 이번에 추가한 일반 예약과 스트림 상태 및 이전 릴리스 링크를 복구합니다. `daemon-reload` 이후 위 절차로 기존 7개 예약과 `lake_daily`의 선배포 경로를 확인합니다. 기존 검색 타이머를 다시 시작하거나 과거 데이터를 자동 재처리하지 않습니다. 전원 중단·강제 종료로 설치기가 복구를 실행하지 못한 경우에도 같은 점검이 필요합니다.

## 클러스터(YARN)에서 돌리기

[설치기](../jenkins/install_spark.sh)의 `streams`는 상시 실행할 작업, `batches`는 일반 배치 목록입니다. 검색 예약은 [검색 배치 이관](#검색-배치-이관)에서 별도로 다룹니다. 신규 설치와 달리 업그레이드에서는 신규 일반 타이머를 자동으로 켜지 않습니다.

| 파일 | 하는 일 |
| --- | --- |
| [tmi-spark-cluster@.service](../systemd/tmi-spark-cluster@.service) | 클러스터에서 항상 켜 두는 작업 |
| [tmi-spark-batch@.service](../systemd/tmi-spark-batch@.service) | 한 번 돌고 끝나는 배치. 실패하면 10분 간격으로 세 번까지 |
| `tmi-spark-batch@<작업>.timer` | 배치를 실행할 시각 |
| [run_batch.sh](../../data-pipelines/transforms/run_batch.sh) | 배치 하나를 YARN으로 보냅니다. 다시 계산할 때도 씁니다 |

작업 하나가 1,152MB를 쓰고, 밀린 기록에서 기억할 것이 많은 `post_surge`만 1,536MB를 씁니다. 워커는 한 대에 2,560MB씩 모두 7,680MB를 내줍니다. 항상 켜 두는 작업 4개와 배치 1개로 6,144MB입니다.

### 준비

1. `gateway`가 클러스터에 붙어 있어야 합니다. `/etc/hadoop`, `/opt/hadoop`, `/opt/spark`와 작업 크기를 적은 `/opt/spark/conf/yarn.conf`를 씁니다. 지금은 관리자 384MB, 실행기 768MB입니다. `post_surge`는 코드에서 실행기를 1,152MB로 늘립니다.
2. **YARN의 `yarn.scheduler.capacity.maximum-am-resource-percent`를 0.5로 올립니다.** 기본값 0.1이면 항상 켜 둔 작업 하나로 관리자 몫이 다 차서 두 번째 작업과 배치가 시작하지 못하고 계속 기다립니다.
3. `gateway`에서 `sudo bash prepare_vm.sh gateway`를 실행합니다. Kafka 연결 파일과 Python 패키지를 더하고, 작업을 보낼 때마다 올리지 않도록 Spark 파일을 HDFS에 한 번 둡니다.
4. `/etc/tmi-spark/spark.env`를 채우고, DB 계정에 `gateway`의 주소를 허용합니다. 필요한 권한과 값(`member_retention`의 `RETENTION_START` 등)은 작업마다 안내에 있습니다.
5. [배포](#배포)와 같은 방법으로 설치합니다. 배치는 항상 켜 두는 작업이 Kafka와 DB에 닿은 것을 확인한 뒤에 예약됩니다.

읽은 위치와 세던 값은 HDFS의 `/user/tmi-spark/checkpoints`에 있습니다. 배치는 한 번에 하나만 돌고, 겹치면 앞의 것이 끝날 때까지 기다립니다.

```bash
systemctl status 'tmi-spark-cluster@*'
systemctl list-timers 'tmi-spark-batch@*' 'tmi-search-batch@*'
journalctl -u tmi-spark-batch@members_daily -n 20
```

### 실행 간격

[Hive 등록 도구](../../data-pipelines/transforms/HIVE_CATALOG.md#매일-자동-등록)는 패키지에 포함됩니다. `hive_daily`의 등록 대상과 적용 모드는 따로 설정합니다. 현재 설치기에는 이 작업의 타이머가 없습니다.

처음 정한 간격의 근거와 [일반 타이머](../systemd)의 `OnCalendar`를 함께 정리했습니다. 일별·주별 시각은 한국 시간입니다. 초기 예상 소요 시간은 대부분 회당 30초 안팎입니다. 실제 소요 시간을 확인한 뒤 간격을 조정하세요.

| 작업 | 간격 | 실행 기준 |
| --- | --- | --- |
| [`usage_hourly`](../../data-pipelines/transforms/USAGE_HOURLY.md) | 1분 | 화면의 현재 값 |
| [`abuse_watch`](../../data-pipelines/transforms/ABUSE_WATCH.md) | 1분 | 도배를 빨리 알립니다 |
| [`post_surge`](../../data-pipelines/transforms/POST_SURGE.md) | 1분 | 최근 5분의 변화를 봅니다 |
| [`user_interest_live`](../../data-pipelines/transforms/user_interest_live.py) | 1분 | 추천 피드가 쓰는 회원의 지금 관심도 |
| [`content_hourly`](../../data-pipelines/transforms/CONTENT_HOURLY.md) | 매시 10분 | 한 시간 단위 값이라 더 자주 돌아도 새 값이 없습니다. 10분은 늦게 도착하는 기록을 기다립니다. |
| [`members_daily`](../../data-pipelines/transforms/MEMBERS_DAILY.md) | 매일 04:30 | `lake_daily`가 정리한 표를 읽습니다. |
| [`today_search`](../../data-pipelines/transforms/SEARCH_QUALITY_HOURLY.md#낮의-잠정값) | 09·12·15·18·21시 20분 | 오늘의 검색 품질과 광고 성과를 잠정값으로 보여 줍니다. 확정 폴더와 이력은 쓰지 않습니다. |
| [`trend_daily`](../../data-pipelines/transforms/TREND_DAILY.md) | 매일 04:50 | `lake_daily`가 정리한 표를 읽습니다. 관리자 화면은 05:20부터 지연으로 표시합니다. |
| [`lake_daily`](../../data-pipelines/transforms/LAKE_DAILY.md) | 매일 04:20 | 뒤의 배치가 모두 이 결과를 읽어 가장 먼저 돕니다. 자정 전에 받은 기록만 모으므로 일찍 돌아도 빠지지 않습니다. 04:00의 [체류 시간 집계](../../data-pipelines/transforms/README.md)와 DB 사용을 나눕니다. |
| [`usage_daily`](../../data-pipelines/transforms/USAGE_HOURLY.md#다음-날-확정하기) | 매일 05:40 | `lake_daily`가 정리한 표를 읽습니다. 화면에는 이미 잠정값이 있어 급하지 않습니다. |
| [`db_daily`](../systemd/tmi-spark-batch@db_daily.timer) | 매일 05:50 | `member_retention` 전에 DB 사본을 준비합니다. |
| [`ad_mart`](../../data-pipelines/transforms/AD_MART.md) | 매일 06:00 | `lake_daily`가 정리한 표를 읽습니다. 다시 하더라도 끝났을 때입니다. |
| [`member_retention`](../../data-pipelines/transforms/MEMBER_RETENTION.md) | 매일 06:14 | `db_daily`(05:50)의 글 사본 뒤, 회원 사본을 읽는 `feed_daily`(06:20)와 `creator_weekly`(06:30) 앞입니다. |
| [`feed_daily`](../systemd/tmi-spark-batch@feed_daily.timer) | 매일 06:20 | 회원 사본을 읽습니다. |
| [`creator_weekly`](../../data-pipelines/transforms/CREATOR_WEEKLY.md) | [매일 06:30](../systemd/tmi-spark-batch@creator_weekly.timer) | 매일 제재 사본을 만들고 월요일에는 전전 주를 확정한 뒤 직전 주의 잠정 결과를 게시합니다. |
| [`feed_ranking`](../systemd/tmi-spark-batch@feed_ranking.timer) | 월요일 06:40 | 주 1회 실행합니다. |
| [`ad_training`](../../data-pipelines/transforms/AD_MART.md#학습-자료-만들기) | 월요일 08:40 | 주 1회면 28일 자료가 충분히 새롭습니다. 아침 배치를 피합니다. |
| [`safety_daily`](../../data-pipelines/transforms/SAFETY_DAILY.md) | [매일 06:50](../systemd/tmi-spark-batch@safety_daily.timer) | `lake_daily`의 정제 결과와 DB 사건 정보를 사용합니다. |

검색은 [별도 예약표](#검색-배치-이관)를 따릅니다. 일반 배치 간격은 `infra/systemd/tmi-spark-batch@<작업>.timer`의 `OnCalendar`를 고치고 다시 배포하면 바뀝니다. 스트리밍의 1분은 `usage_hourly.py`의 `processingTime`입니다.

지난 날짜를 다시 계산하는 방법은 [재처리 안내](../../data-pipelines/workflows/README.md)에 있습니다.

- **시각 규칙:** 매시 00~13분은 시간별 작업의 자리입니다. 하루·주간 배치를 새로 예약할 때는 14분 이후에 둡니다. 이미 06:00에 도는 `ad_mart`만 예외입니다.
- **이름 규칙:** 예약 이름이 작업 ID입니다. Spark 앱 이름은 `tmi-` 뒤에 작업 ID의 `_`를 `-`로 바꿔 쓰고, 하루 배치에는 대상일을 붙입니다. 예: `rank_recent` → `tmi-rank-recent`

이름을 맞추기 전의 앱은 다음과 같이 찾습니다.

| 작업 ID | 전 앱 이름 |
| --- | --- |
| `rank_recent`, `search_rank_hourly` | `tmi-search-rank-hourly`. **날짜가 없으면** 두 작업이 섞인 옛 이력이므로 입력으로 구분합니다(Kafka는 잠정, `fact_search`는 확정) |
| `hourly_tags` | `tmi-content-tag-hourly` |
| `search_reformulations_daily` | `tmi-search-reformulations <날짜>` |
| `member_retention` | `member-retention` |

### 앞 작업 확인

`clean`을 읽는 배치는 [silver.py](../../data-pipelines/transforms/silver.py)의 `require`로 그날의 `lake_daily`가 성공했고 중요 품질 검사(`DQ-U03`, `C03`, `C04`)를 통과했는지 확인합니다. 아니면 결과를 바꾸지 않고 실패로 끝납니다. **나중에 되살릴 수 없는 DB 사본은 확인하기 전에 뜹니다.** `run_batch.sh`에서 미리 막으면 그날 사본을 잃습니다.

| 작업 | 확인하는 것 |
| --- | --- |
| `members_daily`, `trend_daily`, `usage_daily` | `require` |
| `ad_mart` | 첨부 사본, 소재 사본을 뜬 뒤 `require` |
| `feed_daily` | `require`, `db_daily`의 글 사본 |
| `safety_daily` | 사건 사본을 뜬 뒤 `require`, 노출 기록이 빠진 날이 없는지 |
| `feed_ranking` | 확정된 `feed_daily` 결과의 날 수. 빠진 날은 빼고 만듭니다 |
| `member_retention` | 글 사본, 회원의 활동일 |
| `creator_weekly` | 월요일에 `lake_daily`의 최신 성공 이력과 한 주의 품질 검사 |

막힌 작업은 10분 간격으로 세 번까지 시도합니다. 그 뒤에는 `lake_daily`를 고쳐 다시 돌리고 [그날을 다시 계산](../../data-pipelines/workflows/README.md#다시-계산하기)합니다. 날짜를 지정한 실행도 같은 조건을 봅니다.

### 동시 실행 시험 절차

**아직 실행하지 않았습니다.** 2027년 1월 5일 밤 이후에 따로 승인을 받고 합니다. 운영 배치는 결과와 이력을 DB에 쓰므로 `LAKE_DIR`만 바꿔 시험하면 안 됩니다. 아래는 노출 기록을 읽어 임시 폴더에만 쓰는 조회입니다.

1. 매시 14분 뒤에 시작해 55분 전에 끝냅니다. 04:00~08:30은 피합니다. 스트리밍 작업이 모두 켜져 있고, 대기 중인 YARN 작업이 없고, `gateway`의 `available` 메모리가 2.5GB 이상인지 확인합니다.
2. `gateway`의 root 셸에서 1건, 2건, 3건을 차례로 실행합니다. 배치 잠금을 잡고 있어 운영 배치와 섞이지 않습니다. 잠금을 얻지 못하면 바로 멈춥니다. 세 번 되풀이해 가운데 값을 씁니다.

   ```bash
   (
   set -eu
   exec 9< /var/lib/tmi-spark/batch.lock
   flock -n 9
   from=2026-12-29 to=2027-01-04
   base=/user/tmi-spark/batch-test/$(date +%Y%m%d-%H%M%S)
   for n in 1 2 3; do
     (( 10#$(date +%M) >= 14 && 10#$(date +%M) < 45 )) || { echo "시간이 모자라 멈춥니다"; exit 1; }
     (( $(free -m | awk '/^Mem/ {print $7}') >= 2500 )) || { echo "메모리가 모자라 멈춥니다"; exit 1; }
     begun=$(date +%s) pids=()
     for i in $(seq "$n"); do
       systemd-run --quiet --collect --wait --unit="tmi-batch-test-$n-$i" \
         -p User=tmi-spark -p MemoryMax=1200M -p RuntimeMaxSec=8min \
         -E HADOOP_CONF_DIR=/etc/hadoop -E JAVA_HOME=/usr/lib/jvm/java-17-openjdk-amd64 \
         /opt/spark/bin/spark-sql --properties-file /opt/spark/conf/yarn.conf --name "tmi-batch-test-$n-$i" \
         --conf "spark.yarn.jars=hdfs:///user/tmi-spark/spark-3.5.8/*.jar" \
         --conf spark.sql.catalogImplementation=in-memory --conf spark.sql.shuffle.partitions=4 \
         -e "INSERT OVERWRITE DIRECTORY '$base/$n-$i' USING parquet
             SELECT user_id, post_id, count(*) AS n, sum(visible_ms) AS ms FROM parquet.\`/clean/post_exposures\`
             WHERE dt BETWEEN '$from' AND '$to' GROUP BY user_id, post_id" 9<&- &
       pids+=($!)
     done
     failed=0
     for pid in "${pids[@]}"; do wait "$pid" || failed=1; done
     echo "$n건: $(( $(date +%s) - begun ))초, 실패 $failed"
     (( failed == 0 )) || exit 1
   done
   )
   ```

3. 다른 창에서 5초마다 `free -m`과 `yarn application -list -appStates ACCEPTED`를 적습니다. 전체 시간, `ACCEPTED`에 머문 시간, 가장 적었던 `available` 메모리를 표로 남깁니다.
4. **바로 멈출 때:** `available`이 500MB 아래로 내려가거나, 스트리밍이 재시작하거나, 워커가 빠졌을 때입니다. `systemctl stop 'tmi-batch-test-*'`를 실행하고, YARN에 `tmi-batch-test-`로 시작하는 작업이 남았으면 그 작업만 끕니다.
5. **판단:** 2건의 전체 시간이 1건의 두 배보다 30% 이상 짧고, `available`이 1GB 이상 남고, 스트리밍이 2분 넘게 밀리지 않을 때만 2건을 검토합니다. 아니면 지금처럼 1건씩 돌립니다.
6. 결과를 적은 뒤 이번에 만든 `batch-test/<시각>` 폴더만 확인하고 지웁니다.

## 검색 배치 선배포 기록

당시 일반 예약은 Gateway에서 9개를 확인했고 정식 배포 후보에는 `member_retention`과 `creator_weekly`를 포함해 11개가 있었습니다. 이후 [`safety_daily` 예약](../systemd/tmi-spark-batch@safety_daily.timer)이 추가됐습니다. 설치기 목록과 실제로 활성화된 예약 수는 다를 수 있습니다.

### 2026-12-30 Gateway 읽기 전용 조사

16:10~16:12 KST, systemd 255에서 전체 타이머 33개와 서비스 181개를 조회했습니다. 아래 7개 모두 `enabled`·`active`, `AccuracySec=5s`, `Persistent=false`였습니다. 서비스는 `Restart=no`이고 별도 재시도 대기는 없었습니다. 이름 앞에는 `tmi-search-batch@`, 뒤에는 `.timer` 또는 `.service`가 붙습니다. D는 실행일 기준 KST 어제입니다.

| 인스턴스 | Python 작업과 인자 | OnCalendar (KST) | 마지막 → 다음 예약 (KST) | 실행 이력 |
|---|---|---|---|---|
| rank_recent | search_rank_hourly --recent 2 | 매시 02분 | 12/30 16:02 → 17:02 | 5회 성공 |
| hourly_tags | hourly_tags 무인자 | 매시 06분 | 12/30 16:06 → 17:06 | 3회 성공, 2회 실패 |
| search_daily | search_daily --date D | 07:16 | 없음 → 12/31 07:16 | 미실행 |
| search_quality_hourly | search_quality_hourly --date D | 07:28 | 없음 → 12/31 07:28 | 미실행 |
| search_rank_hourly | search_rank_hourly --date D | 07:37 | 없음 → 12/31 07:37 | 미실행 |
| search_reformulations_daily | search_reformulations_daily --date D | 07:45 | 없음 → 12/31 07:45 | 미실행 |
| keyword_gap_daily | keyword_gap_daily --date D | 07:52 | 없음 → 12/31 07:52 | 미실행 |

- `/etc/systemd/system/tmi-search-batch@.service`는 `/opt/tmi-spark/search-f8150c4`에서 `/bin/bash scheduled.sh %i`를 실행했습니다. 검색 타이머·서비스에는 추가 설정이 없었습니다. `lake_daily`에만 `tmi-spark-batch@lake_daily.service.d/509-search-release.conf`가 같은 디렉터리를 지정했습니다. 기존 `current`는 `releases/tmi-spark-1bc128004a4e`였고 검색 모듈 6개가 없었습니다. 새 파서인 `lake.py`와 검색 모듈 6개는 선배포본과 정식 후보의 해시가 일치했습니다.
- YARN에서는 스트리밍 세 작업과 당시의 `content_hourly`가 실행 중이었습니다. 기존 일반 예약은 9개였습니다. 05:20 `lake_daily`는 성공했지만 신규 파서 지정 전 실행이었습니다. 신규 파서의 첫 정기 결과와 일별 5건의 성공은 이 조사에서 확인할 수 없었습니다.
- [#509 당시 기록](https://github.com/encore-ai-campus/mlo-03-p3-team3/pull/509#issuecomment-8208251513)과 같은 시각과 순서였습니다. 12시부터 16시까지 잠정 순위 이력 5건과 태그 이력 5건 모두 재처리 표시가 0이었습니다. 태그 작업은 12시와 16시에 게시글 입력 없음으로 종료됐습니다. 실패한 서비스와 다음 예약이 있는 타이머의 상태를 구분합니다.
- Gateway의 시스템·사용자 cron에서 관련 실행 명령이 발견되지 않았습니다. 16:22경 Jenkins에서 조회 가능한 `mlo-03` Job 4개의 트리거와 파이프라인을 대조했습니다. 검색 배치 직접 실행과 Spark 중복 예약은 없었습니다. 예약이 있는 배포 보고 Job은 검색 배치를 호출하지 않습니다. `data-pipelines` 최신 빌드 9는 수동으로 시작된 `f8150c4d5b3d`의 수집 서버 배포입니다. 이 Job은 transforms를 포함하지만 systemd와 Spark 설치기를 묶지 않으며 Gateway로 보내지 않습니다. 별도 Spark Job도 보이지 않았습니다. **향후 운영 배포 시** 별도의 Gateway 배포 단계에서 [설치 순서](#설치-순서)의 명령을 사용하고 Job 설정 변경 여부를 대조합니다. 임의의 외부 래퍼까지 systemd 목록만으로 판별할 수 없습니다.
