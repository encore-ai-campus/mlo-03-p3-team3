# 도배와 반복 활동 찾기 (Spark)

[abuse_watch.py](abuse_watch.py)는 항상 켜 두는 Spark Structured Streaming 작업입니다. 짧은 시간에 너무 많이 활동한 회원을 찾아 관리자 검토 대기열에 사건을 만듭니다. **글을 숨기거나 회원을 정지하지 않습니다.** 판단은 운영자가 합니다.

| 규칙 | 세는 것 |
| --- | --- |
| N01 댓글 도배 | 댓글 작성 |
| N02 글 도배 | 글 작성 |
| N03 반응 이상 | 좋아요와 팔로우, 그 취소를 모두 합한 수 |
| N07 신고 남용 | 신고 |

## 찾는 기준

- 기준은 관리자가 켠 탐지 정책(`detection_policies`)의 기간(`window_seconds`)과 횟수(`threshold`)입니다. 켜진 정책이 없으면 사건도 없습니다. 정책을 바꾸면 1분 안에 적용되고, 정책을 만들기 전의 일은 보지 않습니다.
- 기간은 10초씩 옮겨 가며 봅니다. 12시 0분 50초부터 20초 동안 몰아 쓴 댓글도 찾습니다.
- **같은 내용은 기준의 1/3만 되풀이해도 잡습니다.** 적어도 3번입니다. 띄어쓰기, 문장 부호, 대소문자만 바꾼 것은 같은 내용으로 봅니다.
- 두 번 온 이벤트는 한 번만 셉니다. 내용은 저장하지 않고 비교할 숫자만 메모리에 둡니다.

## 만드는 사건

`moderation_incidents`에 `source='anomaly_rule'`, 대상은 회원으로 들어갑니다. 정책, 회원, 구간이 같으면 사건은 하나이고 `hit_count`만 올라갑니다. 운영자가 처리한 사건의 상태는 바꾸지 않습니다. `evidence.reason`은 횟수로 잡았으면 `count`, 같은 내용으로 잡았으면 `same_text`입니다.

관리자 화면의 '탐지 실행'과 사건 이름을 같은 방법으로 짓습니다. 다만 '탐지 실행'은 누른 때를, 이 작업은 몰아서 활동한 때를 기준으로 하므로 구간이 바뀔 때 누르면 두 건이 될 수 있습니다.

## 멈췄다 켜면

읽은 위치를 이어 쓰지 않습니다. 마지막으로 돌던 때(`aggregation_freshness`)보다 한 시간 남짓 앞에서 다시 읽고, 이미 만든 사건은 그대로 둡니다. 멈춘 동안의 도배도 최근 6일까지는 찾습니다. 기간이 더 긴 정책이 생기면 스스로 꺼졌다 켜져 앞의 기록까지 읽습니다.

## 켜기

준비와 설치는 [클러스터에서 돌리기](../../infra/spark/README.md#클러스터yarn에서-돌리기)를 따릅니다. 이 작업에는 아래가 더 필요합니다.

1. 다른 Spark 작업과 같은 DB 계정에 권한을 더합니다.

   ```sql
   GRANT SELECT (id, rule_code, target, window_seconds, threshold, severity, is_active, created_at)
     ON tmi_admin.detection_policies TO 'tmi_spark'@'<VM IP>';
   GRANT SELECT (dedup_key, hit_count, observed_value, evidence), INSERT,
     UPDATE (hit_count, observed_value, evidence) ON tmi_admin.moderation_incidents TO 'tmi_spark'@'<VM IP>';
   GRANT SELECT, INSERT, DELETE ON tmi_admin.aggregation_freshness TO 'tmi_spark'@'<VM IP>';
   ```

2. Kafka 계정에 `tmi.comments.changed.v1`, `tmi.posts.changed.v1`, `tmi.activity.recorded.v1`, `tmi.ops.recorded.v1`의 읽기와 `tmi-spark-abuse` 그룹의 읽기 권한을 더합니다.
3. 관리자 화면에서 정책을 켭니다. **N03과 N07은 아직 화면에서 만들 수 없습니다.** 정책 API가 M02, M03, N01, N02만 받습니다.

로그인 실패(N05)는 `auth.login_failed` 이벤트를 만드는 코드가 없어 찾지 못합니다.
