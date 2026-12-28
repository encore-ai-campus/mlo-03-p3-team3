# 유형별 게시글과 반응 (Spark)

[content_hourly.py](content_hourly.py)는 한 시간에 한 번 도는 Spark 배치입니다. 글, 댓글, 좋아요, 열람을 시간과 글 유형별로 세어 `tmi_admin.content_hourly`에 넣습니다. 관리자 게시글 통계의 유형별 표가 이 값을 씁니다.

| 칸 | 세는 이벤트 |
| --- | --- |
| `posts_created` | `post.created` |
| `posts_deleted` | `post.deleted` |
| `posts_hidden` | `post.hidden` 관리자가 숨긴 글 |
| `comments_created` | `comment.created` |
| `likes_added` | `like.added` |
| `views` | `post.viewed` 상세를 연 횟수 |

## 세는 기준

- 유형은 글에 붙은 파일로 정합니다. 동영상이 있으면 `video`, 사진만 있으면 `image`, 없으면 `text`입니다. 댓글과 좋아요는 그것이 달린 글의 유형으로 셉니다.
- **일어난 횟수입니다.** 좋아요를 눌렀다가 취소하고 다시 누르면 두 번이고, 취소는 빼지 않습니다. 화면 위쪽의 좋아요 수는 지금 남아 있는 것을 세므로 서로 다를 수 있습니다.
- **끝난 시간만 셉니다.** 지금 시간의 글은 다음 시간 10분 뒤에 나옵니다.
- 실행할 때마다 지난 24시간을 다시 셉니다. 늦게 도착한 기록이 반영되고, 하루보다 짧게 멈췄으면 빠진 시간이 저절로 채워집니다.
- 두 번 온 이벤트는 한 번만 세고, 시뮬레이터 이벤트는 뺍니다.
- 그동안 이벤트가 하나도 없으면 실패로 끝내고 저장된 값을 바꾸지 않습니다.

## 켜기

준비와 설치는 [클러스터에서 돌리기](../../infra/spark/README.md#클러스터yarn에서-돌리기)를 따릅니다. 이 작업에는 아래가 더 필요합니다.

1. 다른 Spark 작업과 같은 DB 계정에 권한을 더합니다.

   ```sql
   GRANT SELECT (post_id, kind) ON tmi.media_assets TO 'tmi_spark'@'<VM IP>';
   GRANT SELECT, INSERT, DELETE ON tmi_admin.content_hourly TO 'tmi_spark'@'<VM IP>';
   GRANT SELECT, INSERT, UPDATE ON tmi_admin.pipeline_runs TO 'tmi_spark'@'<VM IP>';
   ```

2. Kafka 계정에 `tmi.posts.changed.v1`, `tmi.comments.changed.v1`, `tmi.activity.recorded.v1`의 읽기와 `tmi-spark-content` 그룹의 읽기 권한을 더합니다.

실행 기록은 `tmi_admin.pipeline_runs`에 `content_hourly`로 남습니다. 하루 넘게 멈췄으면 빠진 날짜를 [직접 계산합니다](../../infra/spark/README.md#준비). Kafka가 기록을 7일만 두므로 `--date`는 최근 5일까지만 받습니다.
