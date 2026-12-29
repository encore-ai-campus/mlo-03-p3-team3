# Phase 1 / 작성자 주간 성장 지표의 계산 위치 정하기

- ID: TMI-CRG-P1-001 · 작성일 2026-12-29 · 상태: proposed
- 관련: 이슈 #433, [설계](creator-growth-pipeline.md), [요청서 6](../planning/data-requests/06-creator-growth.md)(PR #426), PR #430
- 대상 환경: **local**. 운영 서버·DB·Kafka·HDFS에는 접속하지 않음
- 2026-12-29 개정: 결정 C를 리뷰에 맞춰 새 사본 표 없이 요청서 1·3·5의 표를 읽는 것으로 고침. 측정값은 그대로
- 기록 유형: 측정은 Experiment(로컬), 운영에 대한 말은 Hypothesis로 표시

## 1. 배경과 문제

- **필요:** 콘텐츠운영팀이 꾸준히 쓰는 작성자를 찾아 보상 후보로 보려 함. 좋아요 수만 보면 한 번 크게 퍼진 글의 작성자가 앞섬.
- **지금 구조의 문제 [사실]**
  - 글의 하루 표(`post_daily`)에 작성자가 없고, 회원의 하루 표(`user_daily`)는 그 회원이 한 일만 셈. 받은 반응은 어디에도 없음.
  - 노출·열람은 MariaDB에 저장하지 않음(ERD 7장). DB만으로는 반응률을 낼 수 없음.
  - 좋아요·팔로우는 DB에서 행을 지우므로 과거 상태가 남지 않음. 차단·탈퇴로 지운 팔로우는 이벤트도 없음.
  - 작성자를 아는 `post_changes`는 Silver 180일 뒤 사라지고, Spark 계정은 `tmi.posts.author_id`를 못 읽음.

## 2. 측정 조건

| 항목 | 값 |
| --- | --- |
| 원본 | 로컬 Docker `tmi-mariadb-1`(MariaDB 10.11.14, 볼륨 `tmi_mariadb-10-11-imported-data`)의 `tmi` 표 7개를 덤프 |
| 측정 DB | 덤프를 넣은 **별도 컨테이너** `mariadb:10.11.14`, CPU 2, 메모리 2GB, `innodb_buffer_pool_size=512M`. 측정 후 삭제. 공유·운영 DB에 쓰지 않음 |
| x1 (실제 로컬 데이터) | 회원 112, 글 10,052, 좋아요 60,003, 댓글 17,737, 팔로우 771, 북마크 0. 2026-06-16~12-21 |
| x10, x50 | x1을 번호만 밀어 10벌·50벌 복사(회원 +10만, 글·댓글 +100만 단위). 분포는 같고 행 수만 늘림. x50: 글 502,600, 좋아요 3,000,150, 댓글 886,850, 팔로우 38,550, 회원 5,600. 인덱스는 운영 SQL과 같음 |
| 질의 | 작성자 × 주별로 쓴 글, 받은 좋아요·댓글(자기 것 제외), 새 팔로워. 운영자 제외. 기준 주 2026-12-14~20(KST). 1주, 8주(꾸준함), 26주(전체 백필) |
| 시간 | 서버 안에서 `NOW(6)` 차이. 한 번 데운 뒤 5회(인덱스 변형은 3회)의 가운데 값 |
| Spark | 로컬 이미지 `whack-a-mole-spark`(**Spark 4.0.1**, Java 17. 운영은 3.5.8), `local[2]`, CPU 2, 메모리 2GB, `shuffle.partitions=4`. x50 표를 Parquet로 옮김 |
| 합성 노출 [가정] | [행동 이벤트 명세 6장](behavior-events.md#6-데이터량과-성능)의 하루 이용자 5,000 × 하루 100건 → 하루 50만, 주 3,499,356건(피드 3곳). 최근 60일 글에 고르게. 열람은 노출의 10% |

질의 원문은 [부록](#부록-질의)에 있습니다.

## 3. 측정 결과

### MariaDB 직접 집계 (ms, 가운데 값)

| 규모 | 1주 | 8주 | 26주 |
| --- | ---: | ---: | ---: |
| x1 | 22.6 | 41.4 | 88.6 |
| x10 | 238.1 | 592.4 | 2,261.3 |
| x50 | 1,186.0 | 4,405.3 | 12,884.0 |
| x50 + `created_at` 인덱스 4개 | 285.7 | 4,535.6 | 13,720.6 |

- **1주만 세도 시간이 전체 이력에 비례함.** x1→x50에서 행 50배, 1주 시간 52배.
- 실행 계획(x50, 1주, `ANALYZE FORMAT=JSON`): `posts` 전체 읽기 502,600행 × 3번, 그 각각으로 `post_likes` PK를 502,600번 찾아 약 300만 행을 읽고 4.1%만 남김(페이지 접근 152만). 댓글도 같은 모양(페이지 접근 162만). `post_likes`·`comments`에 `created_at`으로 시작하는 인덱스가 없고 `status <> 'ad'` 조건은 인덱스를 못 씀.
- 인덱스를 더하면 1주는 4.2배 빨라지지만 8주·26주는 그대로(범위가 표의 30%·100%라 옵티마이저가 전체 읽기를 고름). 대가: `post_likes` 인덱스 용량 증가(x50에서 데이터 191MB, 인덱스 합 181.5MB), 운영 OLTP 표 구조 변경(승인 대상), 온라인 추가에 x50 기준 1.8초.

### 서비스 질의에 주는 영향 (x50, 같은 컨테이너)

최신 피드 20개 + 글 하나의 좋아요 수 + 팔로워 수, 300회씩 두 번.

| 조건 | p50 | p95 | p99 | 최대 |
| --- | ---: | ---: | ---: | ---: |
| 혼자 | 0.26 | 0.29~0.30 | 0.36~0.39 | 0.56 |
| 26주 집계를 연달아 돌리는 중 | 0.27 | 0.31~0.32 | 0.39~0.54 | 0.87 |

**이 규모에서 분석 질의 하나가 서비스 질의를 느리게 하는 정도는 작았음.** 운영(실제 동시 요청, 다른 버퍼 크기)에서도 그런지는 재지 않았음.

### Spark (x50, 초)

| 작업 | 1회(차가움) | 2회 | 3회 |
| --- | ---: | ---: | ---: |
| 1주 Gold: 노출 350만 + 열람 + 좋아요 + 댓글 + 팔로우 + 글 사본(`post_id`, `author_id`, `status`) 결합, 본 사람 수 고유 계산, Parquet 쓰기 | 11.08 | 7.25 | 6.58 |
| 26주 백필(DB와 같은 범위: 좋아요·댓글) + 8주·4주 롤링 | 5.99 | 4.82 | 3.63 |

- Spark 세션 생성 1.7초는 따로(JVM·컨테이너 시작은 재지 않음).
- **결과 대조:** 26주 받은 좋아요 2,995,750, 댓글 652,700, 1주 좋아요 123,600이 MariaDB 결과와 같음. 작성자를 못 찾은 활동 0건(합성 데이터라 당연).

### 데이터 분포

| 값 (x1, 실제 로컬 데이터) | 결과 |
| --- | --- |
| 주당 글 | 299~427개로 26주 내내 고름 (마지막 주는 일부만) |
| 최근 8주에 글을 쓴 주 수별 작성자 | 1주 10, 3주 2, 4주 1, 5주 7, 6주 15, 7주 22, 8주 53명 (총 110) |
| 최근 8주 댓글 중 자기 글에 단 댓글 | 26.7% |
| 자기 글 좋아요 | 0건 |
| `status = 'ad'` 글, 북마크, 차단 | 0건 |

## 4. 원인과 해석

1. **DB 직접 집계는 대안이 되지 못함.** 지표 15개 중 노출, 열람, 본 사람 수, 반응률, 4주 변화는 원천이 DB에 없음. 잃은 팔로워, 그 주의 숨김·정지 상태도 행을 지우거나 덮어써 DB에 이력이 없음.
2. **비용 구조:** DB 경로는 매주 전체 이력을 읽음(1주 비용 ∝ 전체 행). Spark 경로는 그 주의 `/clean` 7일만 읽고, 8주·4주 지표는 Gold의 이전 주 행(작성자 수 × 8)에서 계산함.
3. **속도 자체는 지금 이유가 아님.** 1주 DB 범위만 보면 인덱스를 단 MariaDB(0.29초)가 Spark(6.6~11초)보다 빠름. 다만 Spark 시간의 대부분은 DB에 없는 노출 350만 건 처리임. 백필은 Spark가 빠름(3.6~6.0초 대 12.9초).
4. **서비스 영향은 이 규모에서 작음 [측정].** 운영에서 커질지는 [가설]. 그래서 "DB 부하 때문에 Spark"라고 기록하지 않음.

## 5. 대안 비교와 결정

| 대안 | 장점 | 단점 | 결정 |
| --- | --- | --- | --- |
| A. MariaDB에서 직접 집계 + `created_at` 인덱스 | 빠름(1주), 새 작업 없음 | 노출·열람 없음, 이력 없음, OLTP 구조 변경, 비용이 이력에 비례 | 버림 |
| B. 반응 이벤트에 `author_id` 추가 | 붙이기 쉬움 | 이벤트 버전 변경·배포 순서, 과거 이벤트 못 고침, 노출은 화면이 보내 작성자를 모름 | 버림 |
| C. **기존 Spark 레이크 + 요청서 1·3·5의 DB 사본(`clean.posts`, `follows`, `users`, `raw.db_moderation_actions`)** | 기존 `acts()`·사본·재처리 방식 재사용, 노출 포함, 이력 보존 | 사본 시각 오차, 운영 GRANT 필요, 주 단위 잠정 기간 | **추천** |
| D. 스트리밍 | 실시간 | 주간 지표에 불필요, 운영 복잡도 큼 | 버림 |

## 6. 한계

- 로컬 데이터는 회원 112명이고 대부분 가상 회원으로 보임 [가정]. x10·x50은 같은 분포의 복사라 실제 성장 시의 쏠림(인기 작성자, 최근 글 집중)을 반영하지 않음.
- 운영 MariaDB의 사양·버퍼·동시 부하와 YARN 클러스터의 사양으로 재지 않았음. 이 숫자를 운영 시간으로 옮기지 않음.
- Spark 버전이 운영(3.5.8)과 다름. 노출은 합성이며 분포가 고름.
- 비회원 노출, 가상 회원 반응, 늦게 온 기록의 다시 만들기는 이번 측정에 없음. Phase 4 시험에서 확인.

## 7. 다음 단계

[설계 9장](creator-growth-pipeline.md#9-phase-28-계획)의 Phase 2. 성공 기준(TBD를 담당자가 확정): 작성자를 못 찾은 활동 ≤ 1%, `follower_count`와 DB 차이 0(20명), 같은 주를 두 번 돌린 결과 같음, 1주 Gold 작업 시간은 운영에서 처음 잰 값을 기준선으로 둠.

## 부록: 질의

MariaDB(`@s`, `@e`는 UTC 경계, `@base = @s`). `__S__`는 `s1`, `s10`, `s50`.

```sql
SELECT COUNT(*) authors, SUM(posts_n), SUM(likes_n), SUM(comments_n), SUM(new_f) FROM (
 SELECT x.author_id, x.wk, SUM(k='post') posts_n, SUM(k='like') likes_n,
        SUM(k='comment') comments_n, SUM(k='follow') new_f
 FROM (
   SELECT author_id, FLOOR(TIMESTAMPDIFF(HOUR, @base, created_at)/168) wk, 'post' k FROM __S__.posts
     WHERE status<>'ad' AND created_at>=@s AND created_at<@e
   UNION ALL SELECT p.author_id, FLOOR(TIMESTAMPDIFF(HOUR, @base, l.created_at)/168), 'like'
     FROM __S__.post_likes l JOIN __S__.posts p ON p.id=l.post_id
     WHERE l.created_at>=@s AND l.created_at<@e AND l.user_id<>p.author_id AND p.status<>'ad'
   UNION ALL SELECT p.author_id, FLOOR(TIMESTAMPDIFF(HOUR, @base, c.created_at)/168), 'comment'
     FROM __S__.comments c JOIN __S__.posts p ON p.id=c.post_id
     WHERE c.created_at>=@s AND c.created_at<@e AND c.author_id<>p.author_id AND p.status<>'ad'
   UNION ALL SELECT followee_id, FLOOR(TIMESTAMPDIFF(HOUR, @base, created_at)/168), 'follow'
     FROM __S__.follows WHERE created_at>=@s AND created_at<@e
 ) x JOIN __S__.users u ON u.id=x.author_id AND u.role='member'
 GROUP BY x.author_id, x.wk) t;
```

복사본 만들기: `INSERT INTO s50.post_likes SELECT post_id + c.seq*1000000, user_id + c.seq*100000, created_at FROM tmi.post_likes JOIN seq_0_to_49 c` (다른 표도 같은 방식).

추가한 인덱스(측정용): `post_likes(created_at, post_id, user_id)`, `comments(created_at, post_id, author_id)`, `follows(created_at, followee_id)`, `posts(created_at, author_id, status)`.

Spark 1주 작업은 `acts()`와 같은 모양으로 노출·열람·반응·댓글을 합친 뒤 글 사본과 결합하고, 자기 활동을 빼고 작성자별로 `count`·`countDistinct(coalesce(user_id, session_id))`를 셈. 측정은 개정 전 정의(비회원 포함, 좋아요 건수)로 했음. 바뀐 정의(회원만, 고유 쌍)는 고유 계산이 한 번 늘어 시간이 조금 늘 수 있으나 재지 않았음.
