# 이벤트 로그

회원이 글을 쓰거나 댓글을 달면 서버가 "무슨 일이 있었는지"를 이벤트로 남깁니다. 이 문서는 이벤트가 발생하는 조건과 한 건의 의미를 설명합니다. 현재 필드와 타입은 [JSON Schema](../../contracts/events/)와 [메시지 예제](../../contracts/events/examples/)에서 확인하세요.

- 2026-12-23에 #241·#242를 반영한 임시 MariaDB 10.11에서 API를 호출해 예시를 수집했습니다. 이후 추가된 이벤트는 각 계약 링크를 참고하세요. 회원과 글은 시험용입니다.
- 토픽, 파티션, 받는 쪽의 규칙은 [Kafka 이벤트 명세](kafka-event-spec.md), 체류 시간 측정은 [사용자 행동 이벤트 명세](behavior-events.md)에 있습니다.
- 2026-12-24에 [Python 발행기](../../data-pipelines/ingestion/kafka/README.md)를 도입했습니다. 이후 적용한 발행 경계는 [Kafka 전체 흐름](kafka-event-spec.md#1-전체-흐름)에서 확인하세요.
- 행동·댓글·채팅의 [Debezium 전환 절차](../../infra/debezium/README.md)는 기존 Kafka 키와 메시지 계약을 유지합니다.

## 1. 다른 SNS는 어떻게 남기나

이벤트 형식을 공개한 서비스를 확인했습니다. Instagram이나 X의 내부 로그 형식은 공개되어 있지 않아 비교하지 않았습니다.

| 서비스 | 만들기·고치기 | 지우기 | 순서와 중복 |
|---|---|---|---|
| [Bluesky Jetstream](https://bsky.network/docs/jetstream/) | `create`·`update`에 기록 전체를 담음 | `delete`에는 내용이 없고 번호만 있음 | 이벤트마다 번호(`seq`)가 있음. 같은 이벤트가 두 번 올 수 있으니 받는 쪽이 대비하라고 안내 |
| [Mastodon](https://docs.joinmastodon.org/methods/streaming/) | `update`(새 글)·`status.update`(수정)에 글 전체를 담음 | `delete`에 글 번호만 담음 | - |
| [Wikipedia(EventBus)](https://github.com/wikimedia/mediawiki-extensions-EventBus/blob/master/includes/Serializers/MediaWiki/PageChangeEventSerializer.php) | `create`, `edit` | `delete`, `undelete`. **숨김(`visibility_change`)은 삭제와 구분** | - |

저장과 전송을 잇는 방법은 [Debezium의 Outbox](https://debezium.io/documentation/reference/stable/transformations/outbox-event-router.html)가 대표적입니다. 이벤트 번호로 중복을 거르고, 대상 번호를 Kafka 키로 써서 순서를 지킵니다.

**TMI에 적용한 것**

| 공통된 방식 | TMI |
|---|---|
| 바뀐 뒤의 내용 전체를 담음 | `post.*`·`comment.*`의 `payload`에 제목, 본문, 태그까지 담음 |
| 지우면 내용을 보내지 않음 | `title`·`content`를 `null`로 비움. 필드는 그대로 두어 받는 쪽이 같은 방법으로 덮어씀 |
| 숨김과 삭제를 구분 | `hidden`·`restored`·`deleted`를 따로 둠 |
| 번호로 순서와 중복을 판단 | `event_seq`와 `event_id` |

## 2. 이벤트는 두 종류

| | 업무 이벤트 | 행동 이벤트 |
|---|---|---|
| 예 | 글 작성, 댓글, 좋아요, 신고 | 검색, 광고 노출, 게시물 체류 시간 |
| 남기는 곳 | MariaDB `event_outbox` | Kafka. 주소가 없으면 서버의 표준 출력 |
| 코드 | [`write_event()`](../../services/sns/backend/tmi_sns/common/outbox.py) | [`log_event()`·`publish()`](../../services/sns/backend/tmi_sns/common/event_log.py) |
| 잃어버릴 수 있나 | 없음. 글과 이벤트를 한 트랜잭션에 저장 | 있음. 응답을 늦추지 않는 것이 먼저 |

## 3. 공통 필드

| 필드 | 뜻 |
|---|---|
| `event_id` | 이벤트의 고유 번호(UUID). 두 번 받았는지 확인할 때 씀 |
| `event_seq` | `event_outbox.id`. 같은 글이나 댓글 안에서는 번호가 클수록 최신. 업무 이벤트에만 있음 |
| `event_type` | `대상.동작` |
| `schema_version` | 형식의 버전. 게시글과 댓글은 2, 나머지는 1 |
| `occurred_at` | 일어난 시각(UTC, 밀리초) |
| `received_at` | 서버가 받은 시각. 행동 이벤트에만 있음 |
| `session_id`, `device` | 화면이 보낸 행동 이벤트에만 있음 |
| `aggregate_type`, `aggregate_id` | 바뀐 대상의 종류와 번호 |
| `payload` | 이벤트마다 다른 내용 |

`event_outbox`에는 `event_seq`가 `id` 열로, 나머지는 같은 이름의 열로 들어 있습니다. 아래 업무 이벤트의 JSON은 이 행을 Kafka 메시지 모양으로 적은 것입니다.

## 4. 전체 목록

발행 서비스와 코드 위치, 소비처, 계약만 있고 발행하지 않는 항목은 [이벤트 목록](event-catalog.md)에서 기준 커밋과 함께 확인하세요.

이벤트 이름과 버전으로 `contracts/events/<event_type>.v<schema_version>.json`을 찾으세요. 토픽과 키는 발행기(#243), Debezium, 직접 발행이 공유하는 계약입니다. 예를 들어 [`post.created` v2](../../contracts/events/post.created.v2.json)는 게시글 생성 한 건이며, [`post.exposed` v1](../../contracts/events/post.exposed.v1.json)은 게시글이 화면에 보였다 사라진 한 번입니다.

| 이벤트 | 언제 | 토픽 | 키 |
|---|---|---|---|
| `post.created`·`updated`·`deleted` | 작성자가 글을 쓰고, 고치고, 지움 | `tmi.posts.changed.v1` | `post_id` |
| `post.hidden`·`restored` | 관리자가 글을 숨기고 되돌림 | `tmi.posts.changed.v1` | `post_id` |
| `comment.created`·`updated`·`deleted` | 댓글이나 대댓글을 쓰고, 고치고, 지움 | `tmi.comments.changed.v1` | `post_id` |
| `comment.hidden`·`restored` | 관리자가 댓글을 숨기고 되돌림 | `tmi.comments.changed.v1` | `post_id` |
| `message.created`·`updated`·`deleted` | 채팅을 보내고, 고치고, 전송을 취소함 | `tmi.chat.changed.v1` | `room_id` |
| `like.added`·`removed` | 좋아요를 누르고 취소 | `tmi.activity.recorded.v1` | `user_id` |
| `bookmark.added`·`removed` | 글을 저장하고 해제 | `tmi.activity.recorded.v1` | `user_id` |
| `repost.added`·`removed` | 글을 리포스트하고 취소 | `tmi.activity.recorded.v1` | `user_id` |
| `follow.created`·`removed` | 팔로우하고 취소 | `tmi.activity.recorded.v1` | `follower_id` |
| [`feed.served`](../../contracts/events/feed.served.v1.json) | 추천 피드 한 쪽 반환 | `tmi.activity.recorded.v1` | `user_id` |
| [`post.not_interested`](../../contracts/events/post.not_interested.v1.json)·[`post.interest_restored`](../../contracts/events/post.interest_restored.v1.json) | 회원이 관심 없음 표시, 해제 | `tmi.activity.recorded.v1` | `user_id` |
| [`search.completed`](../../contracts/events/search.completed.v1.json) | 검색 결과를 처음 받음 | `tmi.activity.recorded.v1` | `user_id` |
| [`search.refined`](../../contracts/events/search.refined.v1.json) | 검색 탭·정렬 변경 | `tmi.activity.recorded.v1` | `user_id` |
| [`search.served`](../../contracts/events/search.served.v1.json) | 검색 결과 한 쪽 반환 | `tmi.activity.recorded.v1` | `null` |
| [`search.result_clicked`](../../contracts/events/search.result_clicked.v1.json) | 게시글·사용자·태그 결과 클릭 | `tmi.activity.recorded.v1` | `user_id` |
| `ad.served`·`hidden` | 피드나 검색 결과에 광고를 넣음, 회원이 광고를 숨김 | `tmi.activity.recorded.v1` | `user_id` |
| `post.exposed`·`viewed`, `video.watched` | 게시물이 보였다 사라짐, 상세를 엶, 동영상을 봄 | `tmi.activity.recorded.v1` | `user_id` |
| `account.created`·`nickname_changed`·`withdrawn` | 가입, 닉네임 변경, 탈퇴 | `tmi.ops.recorded.v1` | 회원 번호 |
| `block.created`·`removed` | 회원을 차단하고 해제 | `tmi.ops.recorded.v1` | 회원 번호 |
| `report.created` | 신고 | `tmi.ops.recorded.v1` | 신고 번호 |
| `moderation.action_applied` | 관리자 조치(숨김, 복구, 경고, 정지 등) | `tmi.ops.recorded.v1` | 조치 번호 |
| `moderation.appealed` | 조치에 이의제기 | `tmi.ops.recorded.v1` | 이의제기 번호 |
| `ad.viewed`·`exposed`·`clicked` | 광고가 1초 보임, 사라짐, 광고를 누름 | `tmi.activity.recorded.v1` | `user_id` |

[`lake.py`](../../data-pipelines/transforms/lake.py)는 응답 한 쪽을 글별로 펼칩니다. `clean.feed_served`의 키는 `event_id`·`post_id`이고 `clean.search_results`의 키는 `event_id`·`rank`입니다. 서버가 반환한 글과 화면에서 실제로 보인 글을 구분하세요. 노출과 검색 클릭의 [필수 필드와 중복 처리](behavior-events.md#kafka-발행-필드와-중복-처리)를 함께 확인하세요.

초기 검토 당시 기존 글·댓글·채팅을 옮기는 `*.captured`(#247)는 형식만 정했고 발행하지 않았습니다. [최초 적재 절차](kafka-event-spec.md#12-전환-순서)는 일반 생성 이벤트와 별도로 다룹니다.

## 5. 실제 이벤트

### 5.1 게시글

글을 쓰면 이렇게 남습니다.

```json
{
  "event_id": "702c46e8-203a-4425-af0d-88c4b05caa76",
  "event_seq": 2335,
  "event_type": "post.created",
  "schema_version": 2,
  "occurred_at": "2026-12-23T03:10:17.055Z",
  "aggregate_type": "post",
  "aggregate_id": 279,
  "payload": {
    "post_id": 279,
    "author_id": 40,
    "status": "active",
    "version": 1,
    "title": "한강 야경",
    "content": "퇴근길에 찍었어요 #야경",
    "tags": [
      "한강",
      "야경"
    ],
    "created_at": "2026-12-23T03:10:17.052Z",
    "updated_at": "2026-12-23T03:10:17.052Z"
  }
}
```

| `payload` 필드 | 뜻 |
|---|---|
| `status` | `active`(공개)·`hidden`(숨김)·`deleted`(삭제) |
| `version` | 수정·숨김·복구할 때마다 1씩 커짐. 삭제할 때는 그대로라 순서 판단에는 `event_seq`를 씀 |
| `tags` | 입력한 태그와 본문의 `#태그`. 소문자로 통일, 최대 5개 |
| `updated_at` | 이 변경을 저장한 시각 |

제목만 고쳐도 본문과 태그를 모두 담습니다. 받는 쪽은 앞의 이벤트를 몰라도 됩니다.

```json
{ "event_id": "373caa9b-5f20-4a2d-af12-959dc8094012", "event_seq": 2336, "event_type": "post.updated", "schema_version": 2, "occurred_at": "2026-12-23T03:10:17.066Z",
  "aggregate_type": "post", "aggregate_id": 279,
  "payload": {"post_id": 279, "author_id": 40, "status": "active", "version": 2, "title": "한강 야경 모음", "content": "퇴근길에 찍었어요 #야경", "tags": ["한강", "야경"], "created_at": "2026-12-23T03:10:17.052Z", "updated_at": "2026-12-23T03:10:17.065Z"} }
```

숨기거나 지우면 내용을 비웁니다. 복구하면 다시 채웁니다.

```json
{ "event_id": "fcbb0001-c454-4c0a-b235-34e174ef57fd", "event_seq": 2352, "event_type": "post.hidden", "schema_version": 2, "occurred_at": "2026-12-23T03:10:17.160Z",
  "aggregate_type": "post", "aggregate_id": 279,
  "payload": {"post_id": 279, "author_id": 40, "status": "hidden", "version": 3, "title": null, "content": null, "tags": [], "created_at": "2026-12-23T03:10:17.052Z", "updated_at": "2026-12-23T03:10:17.159Z"} }
{ "event_id": "6ed6ed43-ee3b-4ef7-b946-e2afc161d999", "event_seq": 2355, "event_type": "post.restored", "schema_version": 2, "occurred_at": "2026-12-23T03:10:17.169Z",
  "aggregate_type": "post", "aggregate_id": 279,
  "payload": {"post_id": 279, "author_id": 40, "status": "active", "version": 4, "title": "한강 야경 모음", "content": "퇴근길에 찍었어요 #야경", "tags": ["한강", "야경"], "created_at": "2026-12-23T03:10:17.052Z", "updated_at": "2026-12-23T03:10:17.169Z"} }
{ "event_id": "97112db8-430f-4d53-87f8-1eab774b5a6a", "event_seq": 2357, "event_type": "post.deleted", "schema_version": 2, "occurred_at": "2026-12-23T03:10:17.215Z",
  "aggregate_type": "post", "aggregate_id": 279,
  "payload": {"post_id": 279, "author_id": 40, "status": "deleted", "version": 4, "title": null, "content": null, "tags": [], "created_at": "2026-12-23T03:10:17.052Z", "updated_at": "2026-12-23T03:10:17.214Z"} }
```

### 5.2 댓글과 대댓글

`parent_id`가 `null`이면 댓글, 번호가 있으면 대댓글입니다. 대댓글에 답글을 달아도 **항상 맨 처음 댓글의 번호**입니다. 모든 댓글 이벤트에 `post_id`가 있어 한 글의 댓글은 같은 파티션에 순서대로 들어갑니다.

```json
{ "event_id": "38021a8c-75ed-46df-ad5b-a9a2593d34f3", "event_seq": 2337, "event_type": "comment.created", "schema_version": 2, "occurred_at": "2026-12-23T03:10:17.075Z",
  "aggregate_type": "comment", "aggregate_id": 254,
  "payload": {"comment_id": 254, "post_id": 279, "parent_id": null, "author_id": 41, "status": "active", "version": 1, "content": "어디예요?", "created_at": "2026-12-23T03:10:17.074Z", "updated_at": "2026-12-23T03:10:17.074Z"} }
{ "event_id": "1ce0e34c-913f-4530-b32d-720030d77a4d", "event_seq": 2338, "event_type": "comment.created", "schema_version": 2, "occurred_at": "2026-12-23T03:10:17.088Z",
  "aggregate_type": "comment", "aggregate_id": 255,
  "payload": {"comment_id": 255, "post_id": 279, "parent_id": 254, "author_id": 40, "status": "active", "version": 1, "content": "반포대교예요", "created_at": "2026-12-23T03:10:17.087Z", "updated_at": "2026-12-23T03:10:17.087Z"} }
```

수정, 숨김, 복구, 삭제:

```json
{ "event_id": "2b765d52-cc70-48fc-89fc-0be1c0db4b11", "event_seq": 2339, "event_type": "comment.updated", "schema_version": 2, "occurred_at": "2026-12-23T03:10:17.101Z",
  "aggregate_type": "comment", "aggregate_id": 254,
  "payload": {"comment_id": 254, "post_id": 279, "parent_id": null, "author_id": 41, "status": "active", "version": 2, "content": "여기 어디예요?", "created_at": "2026-12-23T03:10:17.074Z", "updated_at": "2026-12-23T03:10:17.100Z"} }
{ "event_id": "f018d085-094a-4314-bdc1-85233f85c643", "event_seq": 2347, "event_type": "comment.hidden", "schema_version": 2, "occurred_at": "2026-12-23T03:10:17.146Z",
  "aggregate_type": "comment", "aggregate_id": 254,
  "payload": {"comment_id": 254, "post_id": 279, "parent_id": null, "author_id": 41, "status": "hidden", "version": 3, "content": null, "created_at": "2026-12-23T03:10:17.074Z", "updated_at": "2026-12-23T03:10:17.146Z"} }
{ "event_id": "f017d36a-4fd9-4ca0-b6e1-9e4bba45c1d2", "event_seq": 2349, "event_type": "comment.restored", "schema_version": 2, "occurred_at": "2026-12-23T03:10:17.151Z",
  "aggregate_type": "comment", "aggregate_id": 254,
  "payload": {"comment_id": 254, "post_id": 279, "parent_id": null, "author_id": 41, "status": "active", "version": 4, "content": "여기 어디예요?", "created_at": "2026-12-23T03:10:17.074Z", "updated_at": "2026-12-23T03:10:17.151Z"} }
{ "event_id": "c9c68bb6-8adf-4a99-a70a-ce245e00a3c0", "event_seq": 2351, "event_type": "comment.deleted", "schema_version": 2, "occurred_at": "2026-12-23T03:10:17.156Z",
  "aggregate_type": "comment", "aggregate_id": 254,
  "payload": {"comment_id": 254, "post_id": 279, "parent_id": null, "author_id": 41, "status": "deleted", "version": 4, "content": null, "created_at": "2026-12-23T03:10:17.074Z", "updated_at": "2026-12-23T03:10:17.155Z"} }
```

원댓글을 숨기거나 지워도 대댓글의 이벤트는 따로 남지 않습니다. 대댓글의 상태는 바뀌지 않기 때문입니다.

### 5.3 좋아요, 저장, 팔로우

실제로 바뀌었을 때만 남습니다. 이미 저장한 글을 다시 저장하면 이벤트가 없습니다.

```json
{ "event_id": "02c52ee8-577b-424c-a3ee-da236a11bca8", "event_seq": 2340, "event_type": "like.added", "schema_version": 1, "occurred_at": "2026-12-23T03:10:17.107Z",
  "aggregate_type": "post", "aggregate_id": 279,
  "payload": {"post_id": 279, "user_id": 41} }
{ "event_id": "0535e280-91b2-46fa-828d-1a79c3de57a9", "event_seq": 2341, "event_type": "like.removed", "schema_version": 1, "occurred_at": "2026-12-23T03:10:17.113Z",
  "aggregate_type": "post", "aggregate_id": 279,
  "payload": {"post_id": 279, "user_id": 41} }
{ "event_id": "0f382f20-2b84-45cb-96f5-39cfaaa20e24", "event_seq": 2342, "event_type": "bookmark.added", "schema_version": 1, "occurred_at": "2026-12-23T03:10:17.118Z",
  "aggregate_type": "post", "aggregate_id": 279,
  "payload": {"user_id": 41, "post_id": 279} }
{ "event_id": "40f37701-e32d-4bae-a810-5bc7d210c4e6", "event_seq": 2343, "event_type": "bookmark.removed", "schema_version": 1, "occurred_at": "2026-12-23T03:10:17.122Z",
  "aggregate_type": "post", "aggregate_id": 279,
  "payload": {"user_id": 41, "post_id": 279} }
{ "event_id": "834d99a6-2af7-4ab2-aac4-d1dfd07c0f49", "event_seq": 2344, "event_type": "follow.created", "schema_version": 1, "occurred_at": "2026-12-23T03:10:17.130Z",
  "aggregate_type": "user", "aggregate_id": 40,
  "payload": {"follower_id": 41, "followee_id": 40} }
{ "event_id": "a7998608-f5f1-4f76-b3aa-05eb15303519", "event_seq": 2345, "event_type": "follow.removed", "schema_version": 1, "occurred_at": "2026-12-23T03:10:17.136Z",
  "aggregate_type": "user", "aggregate_id": 40,
  "payload": {"follower_id": 41, "followee_id": 40} }
```

### 5.4 신고와 관리자 조치

글을 숨기면 **두 건**이 남습니다. `post.hidden`은 검색과 MongoDB의 사본을 바꾸는 데 쓰고, `moderation.action_applied`는 관리자가 한 조치의 기록입니다. 신고 내용과 조치 사유는 담지 않습니다.

```json
{ "event_id": "34cfd440-122a-4d89-921c-abf5155bcb16", "event_seq": 2346, "event_type": "report.created", "schema_version": 1, "occurred_at": "2026-12-23T03:10:17.140Z",
  "aggregate_type": "report", "aggregate_id": 1,
  "payload": {"report_id": 1, "reporter_id": 41, "target_type": "post", "target_id": 279, "reason_code": "spam"} }
{ "event_id": "0f65d103-3f7f-4b1e-a7aa-148e5abda403", "event_seq": 2353, "event_type": "moderation.action_applied", "schema_version": 1, "occurred_at": "2026-12-23T03:10:17.160Z",
  "aggregate_type": "moderation_action", "aggregate_id": 415,
  "payload": {"action_id": 415, "type": "hide", "target_id": 279} }
{ "event_id": "a7d14bbb-9377-4fd2-8dea-a4e0a1611e31", "event_seq": 2354, "event_type": "moderation.appealed", "schema_version": 1, "occurred_at": "2026-12-23T03:10:17.164Z",
  "aggregate_type": "appeal", "aggregate_id": 1,
  "payload": {"appeal_id": 1, "action_id": 415, "user_id": 40} }
```

### 5.5 계정과 차단

이메일, 아이디, 닉네임은 담지 않습니다.

```json
{ "event_id": "5f1f2acc-990b-4b6a-9c43-1adc63a49801", "event_seq": 2332, "event_type": "account.created", "schema_version": 1, "occurred_at": "2026-12-23T03:10:16.966Z",
  "aggregate_type": "user", "aggregate_id": 40,
  "payload": {"user_id": 40} }
{ "event_id": "64b1877a-c78a-40af-bf54-9d5b601b0958", "event_seq": 2360, "event_type": "account.withdrawn", "schema_version": 1, "occurred_at": "2026-12-23T03:10:17.226Z",
  "aggregate_type": "user", "aggregate_id": 41,
  "payload": {"user_id": 41} }
{ "event_id": "f5691df6-0be0-47c0-b585-412671fd103d", "event_seq": 2358, "event_type": "block.created", "schema_version": 1, "occurred_at": "2026-12-23T03:10:17.219Z",
  "aggregate_type": "user", "aggregate_id": 40,
  "payload": {"blocker_id": 41, "blocked_id": 40} }
{ "event_id": "ef761ff3-7acc-4322-a1ef-8a6b63b23e4b", "event_seq": 2359, "event_type": "block.removed", "schema_version": 1, "occurred_at": "2026-12-23T03:10:17.222Z",
  "aggregate_type": "user", "aggregate_id": 40,
  "payload": {"blocker_id": 41, "blocked_id": 40} }
```

`ACCOUNT_NICKNAME_OUTBOX_ENABLED=1`이면 회원이 닉네임을 바꿀 때 프로필과 같은 트랜잭션에 [account.nickname_changed v1](../../contracts/events/examples/account.nickname_changed.v1.json)을 남깁니다. 앞뒤 공백을 제거한 닉네임이 같거나 소개·사진만 바꾸면 남기지 않습니다. 변경 전후 이름과 프로필 내용은 전송하지 않습니다.

회원 검색 소비자는 가입·변경·탈퇴 모두 `user:<aggregate_id>` 문서에 현재 DB 상태를 반영합니다. 최초 적재 버전은 1이며, 변경 버전은 `event_seq + 1`입니다. 같은 회원의 변경과 탈퇴는 `users` 행 잠금으로 직렬화합니다. 탈퇴한 회원의 문서는 개인 정보 없이 탈퇴 표시와 버전을 유지하여 뒤늦게 온 이벤트로 다시 노출되지 않게 합니다.

`lake_daily`는 이 이벤트도 기존 `clean.account_events`에 회원 번호와 공통 필드만 저장합니다. 가입 건수 대조(`DQ-S03`)는 `account.created`만 대상으로 합니다. 이 표에서 가입·탈퇴 건수를 계산할 때는 각각 `account.created`, `account.withdrawn`만 세어야 합니다.

기본값은 0입니다. 켜기 전에 [Debezium 전체 유형 전환](../handoff/debezium-outbox-cutover.md)의 경계와 기존 발행기의 담당 범위를 확인하고, 운영 이벤트 토픽의 회원 번호 키와 새 계약을 소비자가 처리하는지 확인합니다. 회원 검색을 기존 DB로 먼저 복구한 뒤 발행을 끕니다. 발행이 끊긴 동안 바뀐 이름은 전환 전에 새 색인에 다시 적재합니다.

탈퇴하면서 지워지는 팔로우와, 차단하면서 지워지는 팔로우는 `follow.removed`를 남기지 않습니다. 팔로워 수를 이벤트로 계산하려면 `account.withdrawn`과 `block.created`도 함께 봐야 합니다.

### 5.6 검색과 광고

검색 완료와 조건 변경에는 검색어 번호(`keyword_id`)만 남깁니다. [결과 한 쪽](../../contracts/events/examples/search.served.v1.json)은 `search_id`로 연결하며 회원 번호를 넣지 않습니다.

```json
{ "event_id": "6e04a122-199e-49d9-8597-453c75c0c8e5", "event_type": "search.completed", "schema_version": 1, "occurred_at": "2026-12-23T03:10:17.187Z", "received_at": "2026-12-23T03:10:17.187Z",
  "aggregate_type": "search_keyword", "aggregate_id": 1,
  "payload": {"user_id": 40, "search_id": "b83255d1-b62d-4104-9bf4-760096d68ffd", "keyword_id": 1, "scope": "all", "result_count": 2, "latency_ms": 6} }
{ "event_id": "81e69660-9f9d-4c0a-bc83-8ea7edbc3453", "event_type": "ad.served", "schema_version": 1, "occurred_at": "2026-12-23T03:10:17.204Z", "received_at": "2026-12-23T03:10:17.204Z",
  "aggregate_type": "ad_creative", "aggregate_id": 1,
  "payload": {"user_id": 41, "impression_id": "83637de2-3a07-4fef-8318-79f60736bfe8", "creative_id": 1, "campaign_id": 1, "placement": "feed", "slot_index": 5, "match_reason": "general", "is_personalized": true} }
{ "event_id": "df2c3136-0c55-4d44-956c-5be10527ddee", "event_type": "ad.hidden", "schema_version": 1, "occurred_at": "2026-12-23T03:10:17.208Z", "received_at": "2026-12-23T03:10:17.208Z",
  "aggregate_type": "ad_creative", "aggregate_id": 1,
  "payload": {"user_id": 41, "creative_id": 1} }
```

### 5.7 화면이 보내는 행동

`POST /api/events`로 받습니다. v0.17.0부터 화면이 보냅니다(#248·#249). 아래는 API에 시험 값을 보내 받은 결과입니다.

```json
{ "event_id": "2c3ed364-1cb1-46e7-96ec-d873911e8be6", "event_type": "post.exposed", "schema_version": 1, "occurred_at": "2026-12-23T03:10:17.211Z", "received_at": "2026-12-23T03:10:17.211Z", "session_id": "b3c1d091-8c71-45fd-b2eb-5df3aaab5b82", "device": "mobile",
  "aggregate_type": "post", "aggregate_id": 279,
  "payload": {"impression_id": "5e2846d3-1f46-4a19-9abc-2ab67e26954d", "post_id": 279, "content_type": "text", "surface": "home_recommended", "position": 3, "nth": 1, "visible_ms": 5210, "max_continuous_ms": 4800, "primary_ms": 4900, "max_ratio": 0.95, "exit_reason": "scroll", "user_id": 41} }
{ "event_id": "5dc89c89-bb78-4186-8f1a-53b91b91ffe5", "event_type": "post.viewed", "schema_version": 1, "occurred_at": "2026-12-23T03:10:17.211Z", "received_at": "2026-12-23T03:10:17.211Z", "session_id": "b3c1d091-8c71-45fd-b2eb-5df3aaab5b82", "device": "mobile",
  "aggregate_type": "post", "aggregate_id": 279,
  "payload": {"impression_id": "194e2a44-86f4-4bc6-90e0-76d169436313", "post_id": 279, "user_id": 41} }
{ "event_id": "d59e1444-cb21-48c5-8cc5-c33331924973", "event_type": "video.watched", "schema_version": 1, "occurred_at": "2026-12-23T03:10:17.211Z", "received_at": "2026-12-23T03:10:17.211Z", "session_id": "b3c1d091-8c71-45fd-b2eb-5df3aaab5b82", "device": "mobile",
  "aggregate_type": "post", "aggregate_id": 279,
  "payload": {"impression_id": "c2ada86a-eefd-4385-af19-a115bf1599a8", "post_id": 279, "surface": "post_detail", "duration_ms": 31000, "watched_ms": 18200, "covered_ms": 17000, "max_progress_pct": 55, "play_count": 1, "pause_count": 1, "seek_count": 0, "replay_count": 0, "autoplay": false, "completed": false, "user_id": 41} }
```

### 5.8 채팅

보내고, 고치고, 전송을 취소할 때 한 건씩 남습니다. REST와 WebSocket 모두 같습니다.

```json
{ "event_id": "3ab5e178-4437-4205-844f-4d0982eadb8d", "event_seq": 611, "event_type": "message.created", "schema_version": 1, "occurred_at": "2026-12-23T03:56:35.253Z",
  "aggregate_type": "message", "aggregate_id": 644,
  "payload": {"message_id": 644, "room_id": 4, "seq": 1, "sender_id": 7, "message_type": "text", "body": "내일 한강 갈래? 😀", "ref_id": null, "reply_to_id": null, "created_at": "2026-12-23T03:56:35.252Z"} }
{ "event_id": "8f174b94-13a3-421a-87f1-6b58c25b3cc3", "event_seq": 612, "event_type": "message.created", "schema_version": 1, "occurred_at": "2026-12-23T03:56:35.271Z",
  "aggregate_type": "message", "aggregate_id": 645,
  "payload": {"message_id": 645, "room_id": 4, "seq": 2, "sender_id": 8, "message_type": "text", "body": "좋아!", "ref_id": null, "reply_to_id": 644, "created_at": "2026-12-23T03:56:35.270Z"} }
{ "event_id": "e6083978-0488-4407-a8d4-d2de627138a5", "event_seq": 613, "event_type": "message.updated", "schema_version": 1, "occurred_at": "2026-12-23T03:56:35.281Z",
  "aggregate_type": "message", "aggregate_id": 644,
  "payload": {"message_id": 644, "room_id": 4, "seq": 1, "sender_id": 7, "message_type": "text", "body": "내일 저녁에 한강 갈래? 😀", "ref_id": null, "reply_to_id": null, "created_at": "2026-12-23T03:56:35.252Z"} }
{ "event_id": "e51883a1-ca51-48f4-b306-f22cca0647dd", "event_seq": 615, "event_type": "message.created", "schema_version": 1, "occurred_at": "2026-12-23T03:56:35.310Z",
  "aggregate_type": "message", "aggregate_id": 646,
  "payload": {"message_id": 646, "room_id": 4, "seq": 3, "sender_id": 7, "message_type": "post_share", "body": "", "ref_id": 1, "reply_to_id": null, "created_at": "2026-12-23T03:56:35.310Z"} }
{ "event_id": "bd8dc807-941f-4e84-9b6b-651a3cc4a7fc", "event_seq": 616, "event_type": "message.created", "schema_version": 1, "occurred_at": "2026-12-23T03:56:35.347Z",
  "aggregate_type": "message", "aggregate_id": 647,
  "payload": {"message_id": 647, "room_id": 4, "seq": 4, "sender_id": 8, "message_type": "image", "body": "여기 어때", "ref_id": 1, "reply_to_id": null, "created_at": "2026-12-23T03:56:35.347Z"} }
{ "event_id": "8eecb698-455f-4696-affa-b4040aa6c083", "event_seq": 617, "event_type": "message.deleted", "schema_version": 1, "occurred_at": "2026-12-23T03:56:35.359Z",
  "aggregate_type": "message", "aggregate_id": 647,
  "payload": {"message_id": 647, "room_id": 4, "seq": 4, "sender_id": 8, "message_type": "deleted", "body": null, "ref_id": null, "reply_to_id": null, "created_at": "2026-12-23T03:56:35.347Z"} }
```

- `seq`는 방 안의 순서입니다. 화면에 보일 순서는 이 값으로 정합니다.
- `reply_to_id`는 답장한 원본 메시지의 번호입니다. 원본의 내용은 담지 않습니다.
- 사진·동영상은 `ref_id`에 파일 번호를, 공유한 글은 글 번호를 담습니다. 파일은 보내지 않습니다. 설명을 쓰지 않으면 `body`는 빈 문자열입니다.
- 전송을 취소하면 `message_type`이 `deleted`가 되고 `body`와 `ref_id`를 비웁니다. 먼저 나간 이벤트에는 본문이 남아 있으므로, 받는 쪽은 이 이벤트로 저장한 본문을 지웁니다.
- 같은 요청 번호로 다시 보내거나 이미 취소한 메시지를 또 취소하면 남지 않습니다. 공감, 읽음, 초대, 나가기도 남지 않습니다.
- **채팅 본문은 이 이벤트에만 담습니다.** 로그에는 남기지 않습니다.

## 6. 지키는 규칙

| 규칙 | 확인한 방법 |
|---|---|
| 글 저장이 취소되면 이벤트도 없고, 이벤트를 못 남기면 글도 저장하지 않음 | 자동 테스트 |
| 같은 대상 안에서는 이벤트 번호 순서가 바뀐 순서와 같음 | MariaDB에서 한 글과 댓글에 수정·숨김·복구를 동시에 보내 `version`이 빠짐없이 이어지는 것을 확인 |
| 한 방의 채팅은 이벤트 번호 순서와 `seq` 순서가 같음 | MariaDB에서 한 방에 200건을 동시에 보내고 수정·취소를 섞어 확인 |
| 채팅 본문이 로그에 남지 않음 | 저장에 실패했을 때까지 자동 테스트 |
| 제목만 고친 이벤트에도 가장 최근 태그가 들어감 | 위 시험에서 태그와 본문이 다른 이벤트 0건 |
| 형식 파일과 실제 이벤트가 같음 | 게시글, 댓글, 저장, 채팅, 화면 이벤트 18종을 JSON Schema로 검사 |
| 이메일, 비밀번호, 토큰, IP, 검색어 원문을 넣지 않음 | `check_payload()`가 막음 |

동시에 보낸 요청 중 일부는 교착 상태(MariaDB 1213)로 실패했습니다. 이 변경 전에도 같았고 #237과 같은 종류의 문제입니다. 실패한 요청은 글도 이벤트도 남기지 않습니다.

## 7. 크기와 비용

| 이벤트 | Kafka 메시지 하나 |
|---|---:|
| 게시글, 댓글 (짧은 글) | 약 390~460바이트 |
| 채팅 (짧은 말) | 약 380~410바이트 |
| 좋아요, 저장, 팔로우 | 약 240바이트 |
| 신고, 조치, 계정 | 약 230~300바이트 |
| 화면이 보내는 행동 | 약 390~590바이트 |

- 한글 2,000자를 꽉 채운 글의 `payload`는 약 6.1KB입니다. 한글을 `\uac00`처럼 바꾸지 않고 그대로 저장해 12.1KB에서 절반으로 줄였습니다. 가장 긴 채팅(1,000자)은 메시지 전체가 약 3.4KB입니다.
- 태그는 방금 계산한 값을 그대로 씁니다. DB에서 다시 읽는 것은 제목이나 배경색만 고칠 때와 복구할 때뿐입니다.
- 요청 하나의 쿼리는 글 작성·댓글 작성·본문 수정에서 그대로이고, 제목 수정과 저장에서 1개 늘었습니다. 로컬에서 잰 응답 시간은 이전과 비슷합니다(약 4~6ms).

## 8. 직접 확인하는 법

최근 업무 이벤트:

```sql
SELECT id, event_type, schema_version, aggregate_id, occurred_at, published_at, payload
FROM event_outbox
ORDER BY id DESC
LIMIT 20;
```

`published_at`이 `NULL`이면 아직 Kafka로 보내지 않은 이벤트입니다. `payload`에 글과 채팅 내용이 있으므로 운영에서 본 결과를 밖에 공유하지 않습니다.

## 9. 이벤트를 추가하거나 바꿀 때

1. `payload`를 고칩니다. 게시글과 댓글은 [`posts/events.py`](../../services/sns/backend/tmi_sns/modules/posts/events.py), 채팅은 [`chat/events.py`](../../services/sns/backend/tmi_sns/modules/chat/events.py)에 있습니다. 나머지는 남기는 곳의 값과 [`events/payloads.py`](../../services/sns/backend/tmi_sns/modules/events/payloads.py)를 함께 고칩니다. 새 이벤트는 [`events/contracts.py`](../../services/sns/backend/tmi_sns/modules/events/contracts.py)의 목록에도 넣습니다.
2. 대상 행을 **잠근 뒤** 같은 트랜잭션에서 기록합니다.
3. 필드의 뜻을 바꾸거나 없애면 `schema_version`을 올립니다. 추가만 하면 올리지 않습니다.
4. `services/sns/backend`에서 형식 파일을 다시 만들고, [`examples/`](../../contracts/events/examples)에 같은 이름의 예시를 넣습니다.

```bash
python -m tmi_sns.modules.events.contracts ../../../contracts/events
```

형식 파일은 [`contracts/events/`](../../contracts/events)에 있습니다. 다음 경우에 CI가 실패합니다.

- 형식 파일이 코드와 다르거나, 예시가 없거나 형식에 맞지 않을 때
- **어떤 테스트에서든 서버가 남긴 이벤트가 형식과 다르거나 형식 파일이 없을 때.** 모든 백엔드 테스트가 자동으로 확인합니다. 일부러 불완전한 이벤트를 쓰는 테스트에만 `@pytest.mark.any_event`를 붙입니다.

받는 쪽은 예시 파일을 시험 데이터로 쓰면 됩니다. Kafka가 없어도 컨슈머를 만들고 시험할 수 있습니다.
