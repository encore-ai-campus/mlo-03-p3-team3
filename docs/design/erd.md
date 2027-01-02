# TMI ERD (v0.2)

> 상태: **확정 설계 기준**. §11의 미결 사항은 별도 결정한다. [MariaDB 신규 설치 및 검증 절차](../../database/schema/README.md)를 참고한다.
> 근거: [기능 기획서 v0.6](../planning/tmi-service-spec.md) §3(U01–U29), §4.7–4.16, §5.2–5.8, [팀 가이드라인 §3](../team/guideline.md#3-db마이그레이션-규칙).
> API 계약은 [API 명세서 공통 규칙](api-spec.md), [사용자 서비스 API](api-spec-user.md), [관리자 API](api-spec-admin.md)를 본다.
>
> v0.2: 채용 공고 기반 추가 요구사항에 따라 광고(§8), 실험(§9), 트렌드·데이터 품질·지표 정의(§10)를 추가하고 `users`에 `ad_manager` 역할과 맞춤형 광고 설정을 넣었다.

## 설계와 설치본 대조

v0.2는 확정 당시의 설계입니다. 실제 컬럼·기본값·제약은 [신규 설치 SQL](../../database/schema/install.sql)과 [기존 DB의 변경 이력](../../database/schema/README.md#027032-변경-이력)을 기준으로 확인하세요. 이전 마이그레이션의 `tmi_analytics`는 분리 전 분석 DB 이름입니다.

| 스키마 | 설치본과 후속 변경 | 코드에서 확인할 내용 |
| --- | --- | --- |
| `tmi` | SNS·공용 테이블 25개. `posts.author_id`는 필수이며 `users.id`를 참조합니다. | [게시물 ORM](../../services/sns/backend/tmi_sns/modules/posts/models.py)은 `author_id`를 필수 정수와 외래 키로 매핑합니다. |
| `tmi_ads` | 광고 테이블 14개. [032](../../database/migrations/032_add_ad_frequency_last_counted.sql)에서 `ad_user_frequency.last_counted_at DATETIME(3) NULL`을 추가했습니다. | [SNS](../../services/sns/backend/tmi_sns/modules/ads/models.py)와 [관리자](../../services/admin/backend/tmi_admin/modules/ads/models.py) ORM은 이 열을 선택적 UTC 시각으로 매핑합니다. |
| `tmi_admin` | 관리자·집계 테이블 35개. 027~030은 검색·태그 집계, [031](../../database/migrations/031_create_creator_admin_tables.sql)은 계정 성장 분석 표 3개를 추가했습니다. | [관리자 ORM](../../services/admin/backend/tmi_admin/modules/admin/creators/models.py)과 [주간 게시 조건](creator-growth-admin-serving.md#구현과-게시-조건)을 대조하세요. |

ORM 매핑만으로 기존 DB가 갱신되지는 않습니다. 신규 설치와 기존 DB 업그레이드의 순서는 [설치 안내](../../database/schema/README.md)에서 확인하세요.

## 0. 기술 스택 확인 (2026-12-18)

| 항목 | 확인 내용 | 근거 |
|---|---|---|
| DB | **MariaDB 10.11.14**, InnoDB, `utf8mb4` | `AGENTS.md` "데이터베이스는 MariaDB", `services/sns/backend/.env.example`의 `mysql+pymysql://…/tmi?charset=utf8mb4`, `database/schema/install.sql` |
| 백엔드 | **FastAPI** 0.168 + SQLAlchemy 2.1 + PyMySQL 1.2 | `services/sns/backend/requirements.txt`, `services/sns/backend/tmi_sns/main.py` |
| 마이그레이션 | 번호 붙인 SQL 파일(`database/migrations/NNN_*.sql`). `alembic`은 의존성에만 있고 쓰지 않음 | 가이드라인 §3 |
| 테스트 DB | 임시 SQLite 파일(`tests/backend/tests/conftest.py`) | MariaDB 전용 문법은 로컬 MariaDB에서 따로 확인 |

**맞지 않는 점**: 공유 스킬 `api-developer`의 설명이 "SQLite"로 적혀 있습니다. 운영 DB는 MariaDB이고 SQLite는 테스트 전용입니다. 스킬 설명을 고칠지 팀에서 정합니다.

## 1. 설계 원칙

- **키**: `id BIGINT UNSIGNED AUTO_INCREMENT`. 관계 테이블(팔로우·좋아요 등)은 두 외래 키를 묶어 복합 PK로 둡니다. 같은 관계가 두 번 생기지 않습니다(U05·U11).
- **시각**: `DATETIME(3)`, UTC로 저장합니다. 모든 테이블에 `created_at`을 두고, 수정되는 테이블에는 `updated_at`도 둡니다. KST 변환은 화면과 집계에서 합니다.
- **삭제**: 사용자 콘텐츠는 지우지 않고 `status`로 표시합니다. 값은 `active`·`deleted`(본인 삭제)·`hidden`(운영 숨김)입니다. 영구 삭제는 보존 정책(A06)에 따른 정기 작업만 합니다.
- **ENUM**: MariaDB `ENUM` 대신 `VARCHAR(20)`과 앱 상수(Pydantic `Literal`)를 씁니다. 그래야 값을 추가할 때 Blue/Green 중인 구버전 코드가 깨지지 않습니다. 허용 값은 아래 표에 적습니다.
- **JSON**: MariaDB의 `JSON`은 `LONGTEXT`의 별칭이므로 `CHECK (JSON_VALID(col))`을 함께 겁니다. 근거·설정처럼 조회 조건으로 쓰지 않는 값에만 씁니다.
- **카운터**: `posts.like_count`·`comment_count`는 목록 화면을 빠르게 하려는 비정규화 값입니다. 원장은 `post_likes`·`comments`입니다. 같은 트랜잭션에서 증감하고, 대조 작업으로 차이를 확인합니다.
- **스키마 분리**: SNS와 공용 업무 원장은 `tmi`, 광고는 `tmi_ads`, 관제와 분석 서빙은 `tmi_admin`입니다. 같은 MariaDB 안에서 나눕니다([022_split_databases.sql](../../database/migrations/022_split_databases.sql)). 표마다 정확한 위치는 [install.sql](../../database/schema/install.sql)이 기준입니다. 분석 테이블에는 외래 키를 걸지 않습니다.
- **개인정보**: 이메일·비밀번호 해시는 `users`에만 둡니다. 원시 검색어를 사용자와 묶어 저장하지 않습니다(§4.6). 비밀번호는 해시만 저장합니다(argon2 또는 bcrypt, 팀 결정).

## 2. 전체 관계 개요

도메인 경계만 보여 주는 그림입니다. 테이블별 컬럼은 §3–§7에 있습니다.

```mermaid
flowchart LR
  subgraph account["계정·관계 (account)"]
    users --- profiles
    users --- user_sessions
    users --- follows
    users --- blocks
  end
  subgraph content["콘텐츠 (content)"]
    posts --- comments
    posts --- post_likes
    posts --- post_hashtags --- hashtags
    posts --- media_assets
  end
  subgraph discovery["탐색·소통 (discovery)"]
    search_keywords
    notifications
    chat_rooms --- chat_messages --- chat_message_reactions
  end
  subgraph ops["안전·운영 (ops)"]
    reports --- moderation_incidents --- moderation_actions --- appeals
    detection_policies --- moderation_incidents
    admin_audit_logs
  end
  subgraph insight["데이터·통계 (insight)"]
    event_outbox
    analytics[("tmi_admin.*")]
    lake[("HDFS raw·clean·mart")]
  end
  subgraph ads["광고 (v0.2)"]
    advertisers --- ad_campaigns --- ad_groups --- ad_creatives
  end
  subgraph exp["실험 (v0.2)"]
    experiments --- experiment_variants
  end
  users --> posts
  users --> reports
  posts --> event_outbox
  event_outbox -. Kafka .-> lake
  lake -. Spark .-> analytics
  ad_creatives -. 심사 .-> moderation_incidents
  advertisers --> users
```

## 3. 계정·관계 (account)

```mermaid
erDiagram
  users ||--|| profiles : "has"
  users ||--o| business_profiles : "광고용 계정"
  users ||--o{ user_sessions : "logs in"
  users ||--o{ terms_agreements : "agrees"
  users ||--o{ follows : "follower"
  users ||--o{ follows : "followee"
  users ||--o{ blocks : "blocker"
  users ||--o{ blocks : "blocked"

  users {
    bigint id PK
    varchar email UK "255, 타인에게 비공개"
    varchar password_hash "255"
    varchar handle UK "3-20, a-z0-9_"
    varchar role "member/operator/analyst/ad_manager/admin"
    varchar status "active/suspended/withdrawn"
    boolean personalized_ads "기본 true, U28"
    datetime suspended_until "NULL 가능"
    datetime last_active_at "NULL 가능"
    datetime withdrawn_at "NULL 가능"
    datetime created_at
    datetime updated_at
  }
  profiles {
    bigint user_id PK,FK
    varchar nickname "30"
    varchar bio "160"
    bigint avatar_media_id FK "NULL 가능"
    datetime updated_at
  }
  business_profiles {
    bigint user_id PK,FK
    varchar type "business/creator"
    varchar category "카테고리 코드"
    boolean show_category "기본 true"
    varchar public_email "NULL 가능, 로그인 이메일과 별개"
    varchar public_phone "NULL 가능"
    varchar website "NULL 가능, http/https"
    boolean show_contact "기본 false"
    varchar status "active/off"
    datetime created_at
    datetime updated_at
  }
  user_sessions {
    bigint id PK
    bigint user_id FK
    char token_hash UK "SHA-256 hex 64"
    datetime expires_at
    datetime revoked_at "NULL 가능"
    datetime last_seen_at
    datetime created_at
  }
  terms_agreements {
    bigint id PK
    bigint user_id FK
    varchar terms_type "terms/privacy"
    varchar terms_version "20"
    datetime agreed_at
  }
  follows {
    bigint follower_id PK,FK
    bigint followee_id PK,FK
    datetime created_at
  }
  blocks {
    bigint blocker_id PK,FK
    bigint blocked_id PK,FK
    datetime created_at
  }
```

| 테이블 | 기능 | 제약·인덱스 | 비고 |
|---|---|---|---|
| users | U01·U02·U03·U28·A01·A02 | UK(email), UK(handle), IDX(status, created_at) | `ad_manager`는 광고 메뉴만 씁니다(기획서 §4.12). `personalized_ads=false`면 관심 태그 타겟팅에서 빠집니다. `role`은 관리자 페이지 권한입니다. 인프라 담당자는 Grafana 권한만 받으므로 역할을 두지 않습니다(§4.12). 탈퇴하면 email·handle을 익명화합니다(A06 확정 후). |
| profiles | U04 | PK(user_id) | 사용자와 1:1입니다. 가입 트랜잭션에서 같이 만듭니다. |
| business_profiles | #219 | PK(user_id), CHECK(type, status) | 회원당 최대 1행입니다. 행이 없거나 `status=off`면 개인 계정입니다. 전환해도 `advertisers` 행은 만들지 않습니다. 탈퇴하면 공개 이메일·전화번호·웹사이트를 지웁니다. |
| user_sessions | U02·U03 | UK(token_hash), IDX(user_id, revoked_at) | 원문 토큰은 쿠키에만 있고, DB에는 해시만 저장합니다. 정지(R03)되면 `revoked_at`을 채워 기존 세션을 끊습니다. |
| terms_agreements | U01 | IDX(user_id, terms_type) | 약관 버전별 동의 기록입니다. |
| follows | U05 | PK(follower_id, followee_id), IDX(followee_id, created_at), CHECK(follower_id <> followee_id) | 팔로워 목록은 두 번째 인덱스를 씁니다. |
| blocks | U16 | PK(blocker_id, blocked_id), IDX(blocked_id), CHECK(blocker_id <> blocked_id) | 차단 트랜잭션에서 양방향 `follows`를 함께 지웁니다. |

## 4. 콘텐츠 (content)

```mermaid
erDiagram
  users ||--o{ posts : "writes"
  posts ||--o{ comments : "has"
  comments |o--o{ comments : "replies"
  users ||--o{ comments : "writes"
  posts ||--o{ post_likes : "liked"
  users ||--o{ post_likes : "likes"
  posts ||--o{ post_hashtags : "tagged"
  hashtags ||--o{ post_hashtags : "used"
  users ||--o{ media_assets : "uploads"
  posts ||--o{ media_assets : "attaches"
  users ||--o{ bookmarks : "saves"
  posts ||--o{ bookmarks : "saved"
  users ||--o{ reposts : "reposts"
  posts ||--o{ reposts : "reposted"
  users ||--o{ hidden_posts : "hides"
  posts ||--o{ hidden_posts : "hidden by"

  posts {
    bigint id PK
    bigint author_id FK
    varchar title "100"
    text content "2000자"
    varchar status "active/deleted/hidden"
    int version "수정마다 1 증가, 탐지 버전"
    int like_count
    int comment_count
    datetime created_at
    datetime updated_at
    datetime deleted_at "NULL 가능"
    char background_color "#rrggbb, NULL이면 기본색"
  }
  comments {
    bigint id PK
    bigint post_id FK
    bigint author_id FK
    varchar content "500"
    varchar status "active/deleted/hidden"
    int version
    datetime created_at
    datetime updated_at
    datetime deleted_at "NULL 가능"
    bigint parent_id FK "NULL이면 원댓글, 답글은 원댓글의 id"
  }
  post_likes {
    bigint post_id PK,FK
    bigint user_id PK,FK
    datetime created_at
  }
  hashtags {
    bigint id PK
    varchar name UK "50, 정규화 소문자"
    varchar display_name "50"
    varchar review_status "pending/approved/rejected"
    datetime created_at
  }
  post_hashtags {
    bigint post_id PK,FK
    bigint hashtag_id PK,FK
    tinyint position "0-4"
  }
  media_assets {
    bigint id PK
    bigint owner_id FK
    bigint post_id FK "NULL 첨부 전"
    varchar kind "image/video"
    varchar storage_key UK "255"
    varchar mime_type "50"
    int byte_size
    smallint width
    smallint height
    int duration_ms "영상만"
    varchar status "uploaded/attached/processing/failed/deleted"
    tinyint sort_order
    datetime created_at
  }
  bookmarks {
    bigint user_id PK,FK
    bigint post_id PK,FK
    datetime created_at
  }
  reposts {
    bigint user_id PK,FK
    bigint post_id PK,FK
    datetime created_at
  }
  hidden_posts {
    bigint user_id PK,FK
    bigint post_id PK,FK
    datetime created_at
  }
```

| 테이블 | 기능 | 제약·인덱스 | 비고 |
|---|---|---|---|
| posts | U06·U07·U09 | IDX(status, created_at, id), IDX(author_id, created_at, id) | 피드 커서는 `(created_at, id)`로 정렬합니다. `hidden`은 작성자에게만 사유와 함께 보입니다(R04). `background_color`는 사진 없는 글의 카드 배경색이고, 글자색은 화면이 밝기로 정합니다. |
| comments | U10 | IDX(post_id, status, created_at, id), IDX(author_id, created_at), IDX(parent_id, created_at, id) | 게시물이 `active`가 아니면 새 댓글을 거부합니다(앱 검사). 답글은 한 단계만 두고 `parent_id`는 항상 원댓글을 가리킵니다(앱 검사). |
| post_likes | U11 | PK(post_id, user_id), IDX(user_id, created_at) | 좋아요는 PUT, 취소는 DELETE입니다. 반복 요청에도 행은 1개뿐입니다. |
| hashtags | U12·U15 | UK(name) | `review_status=rejected`인 태그는 공개 인기 태그에 나오지 않습니다(U15). |
| post_hashtags | U12 | PK(post_id, hashtag_id), IDX(hashtag_id, post_id) | 글을 수정하면 이 행들을 다시 계산합니다. 한 글에 최대 5개입니다. |
| media_assets | U08·U22 | UK(storage_key), IDX(post_id, sort_order), IDX(owner_id, status) | 파일은 공유 저장소(NFS 또는 객체 저장소)에 두고 DB에는 키만 저장합니다. 한 글에 이미지 최대 4장입니다(앱 검사). |
| bookmarks | U21 (P1) | PK(user_id, post_id), IDX(user_id, created_at) | 본인만 조회합니다. |
| reposts | 추천 피드(#729) | PK(user_id, post_id), IDX(user_id, created_at), IDX(post_id) | 남의 글을 내 팔로워에게 다시 보여 줍니다. 내 글과 광고 글은 안 됩니다. 취소하면 행을 지웁니다. |
| hidden_posts | 추천 피드 | PK(user_id, post_id), IDX(post_id) | 회원이 관심 없음을 누른 글입니다. 그 회원의 추천에서만 빼고, 취소하면 행을 지웁니다. 운영자가 숨긴 글(`posts.status = 'hidden'`)과 다릅니다. |

신규 설치 시 `posts.author_id`는 필수이며 `users.id`를 참조한다. 작성자 없는 게시글은 저장할 수 없다.

## 5. 탐색·소통 (discovery)

```mermaid
erDiagram
  users ||--o{ notifications : "receives"
  users ||--o{ notification_settings : "sets"
  users ||--o{ chat_rooms : "creates"
  chat_rooms ||--o{ chat_room_members : "has"
  users ||--o{ chat_room_members : "joins"
  chat_rooms ||--o{ chat_messages : "contains"
  users ||--o{ chat_messages : "sends"
  chat_messages ||--o{ chat_message_reactions : "receives"
  chat_messages |o--o{ chat_messages : "replies"
  users ||--o{ chat_message_reactions : "reacts"

  search_keywords {
    bigint id PK
    varchar normalized UK "50, NFKC·소문자·공백정리"
    varchar review_status "pending/approved/rejected/excluded"
    bigint reviewed_by FK "NULL 가능"
    datetime reviewed_at
    datetime first_seen_at
  }
  notifications {
    bigint id PK
    bigint recipient_id FK
    bigint actor_id FK "NULL 가능"
    varchar type "comment/like/follow/invite/moderation"
    varchar target_type "post/comment/user/room/action"
    bigint target_id
    varchar group_key "중복 묶기"
    int group_count
    datetime read_at "NULL 가능"
    datetime created_at
  }
  notification_settings {
    bigint user_id PK,FK
    varchar type PK
    boolean enabled
  }
  chat_rooms {
    bigint id PK
    varchar kind "direct/group"
    varchar title "50, 그룹만"
    bigint created_by FK
    bigint last_seq
    datetime created_at
  }
  chat_room_members {
    bigint room_id PK,FK
    bigint user_id PK,FK
    varchar state "invited/joined/left"
    bigint last_read_seq
    datetime joined_at
    datetime left_at
  }
  chat_messages {
    bigint id PK
    bigint room_id FK
    bigint seq "방 안 순번"
    bigint sender_id FK
    varchar client_request_id "36, 중복 방지"
    varchar message_type "text/post_share/image/video"
    varchar body "1000"
    bigint ref_id "공유 글·미디어"
    bigint reply_to_id FK "NULL 가능, 답장한 원본"
    datetime created_at
  }
  chat_message_reactions {
    bigint message_id PK, FK
    bigint user_id PK, FK
    varchar reaction "12, heart/like/laugh/wow/sad/angry/question"
  }
```

| 테이블 | 기능 | 제약·인덱스 | 비고 |
|---|---|---|---|
| search_keywords | U13·U15·S10·S11 | UK(normalized) | 검색어 사전입니다. 사용자와 연결하지 않습니다. 전체 검색량은 `tmi_admin.search_hourly`에, 분 단위 중복을 제거한 순위는 `tmi_admin.search_rank_hourly`에 저장합니다. |
| notifications | U20 (P1) | IDX(recipient_id, read_at, created_at), UK(recipient_id, group_key) | 자기 행동은 알림을 만들지 않습니다. 같은 `group_key`가 오면 `group_count`를 올립니다. |
| notification_settings | U25 (P1) | PK(user_id, type) | 행이 없으면 기본값 `enabled=true`입니다. |
| chat_rooms | U23 (P1) | IDX(created_by) | 그룹방은 최대 20명입니다(앱 검사). |
| chat_room_members | U23 | PK(room_id, user_id), IDX(user_id, state) | 읽지 않은 수는 `chat_rooms.last_seq - last_read_seq`로 계산합니다. |
| chat_messages | U23·U24 | UK(room_id, seq), UK(sender_id, client_request_id) | 다시 접속하면 `seq > 마지막 seq`인 메시지를 받아 누락분을 복구합니다. 채팅 본문은 로그에 남기지 않고, 이벤트는 채팅 전용 토픽에만 담습니다(기획서 §5.3, 2026-12-23 변경). `reply_to_id`는 같은 방의 메시지만 가리킵니다(앱 검사). |
| chat_message_reactions | U23 | PK(message_id, user_id), IDX(user_id), CK(reaction) | 참여 회원은 메시지당 공감 하나를 선택·변경·취소할 수 있습니다. |

검색 결과 자체는 MariaDB `FULLTEXT`(ngram 파서 없음 → `LIKE` 접두 검색 또는 별도 색인) 중에서 정합니다. 결정 사항 D-3을 봅니다.

## 6. 안전·운영 (ops)

```mermaid
erDiagram
  users ||--o{ reports : "reports"
  moderation_incidents ||--o{ reports : "groups"
  detection_policies ||--o{ moderation_incidents : "detects"
  users ||--o{ moderation_incidents : "assigned"
  moderation_incidents ||--o{ moderation_actions : "resolved by"
  users ||--o{ moderation_actions : "operator"
  moderation_actions ||--o| appeals : "appealed"
  users ||--o{ appeals : "files"
  users ||--o{ admin_audit_logs : "acts"

  reports {
    bigint id PK
    bigint reporter_id FK
    varchar target_type "post/comment/user"
    bigint target_id
    varchar reason_code "spam/abuse/hate/sexual/privacy/etc"
    varchar detail "500"
    varchar status "received/pending/in_review/actioned/dismissed"
    bigint incident_id FK "NULL 가능"
    tinyint active_marker "생성열: 미종결 1 아니면 NULL"
    datetime created_at
    datetime resolved_at
  }
  detection_policies {
    bigint id PK
    varchar rule_code "M02/M03/N01/N02/N03/N05/N07"
    int version
    varchar target "post/comment/user/search/report"
    int window_seconds
    int threshold
    varchar severity "low/medium/high/critical"
    boolean is_active
    json config "금칙어 목록 등"
    bigint created_by FK
    datetime created_at
  }
  moderation_incidents {
    bigint id PK
    varchar source "content_rule/anomaly_rule/report"
    bigint policy_id FK "NULL 신고만"
    varchar target_type "post/comment/user"
    bigint target_id
    int target_version
    varchar severity
    varchar status "open/in_review/actioned/dismissed"
    varchar dedup_key UK "규칙 plus 대상 plus 창"
    int hit_count
    decimal observed_value
    decimal threshold_value
    json evidence "적중 규칙·근거"
    bigint assignee_id FK "NULL 가능"
    datetime first_event_at
    datetime detected_at
    datetime resolved_at
  }
  moderation_actions {
    bigint id PK
    bigint incident_id FK "NULL 가능"
    varchar action_type "warn/hide/restore/suspend/unsuspend/dismiss"
    varchar target_type
    bigint target_id
    varchar reason "500"
    datetime expires_at "정지만"
    bigint operator_id FK
    varchar idempotency_key UK "36"
    bigint reverts_action_id FK "복원 대상"
    datetime created_at
  }
  appeals {
    bigint id PK
    bigint action_id FK,UK
    bigint user_id FK
    varchar reason "1000"
    varchar status "received/in_review/upheld/reversed"
    bigint reviewer_id FK
    varchar decision_note "500"
    datetime decided_at
    datetime created_at
  }
  admin_audit_logs {
    bigint id PK
    bigint actor_id FK
    varchar action "action.apply/policy.update/role.change 등"
    varchar target_type
    bigint target_id
    json before_state
    json after_state
    varchar reason "500"
    varchar request_id "36"
    datetime created_at
  }
```

| 테이블 | 기능 | 제약·인덱스 | 비고 |
|---|---|---|---|
| reports | U17·R01·S15 | UK(reporter_id, target_type, target_id, active_marker), IDX(status, created_at), IDX(target_type, target_id) | `active_marker`는 `STORED` 생성 열입니다. 미종결 신고에서만 1이고, 종결되면 NULL입니다. 그래서 진행 중인 중복 신고만 막고, 종결 뒤 다시 신고하는 것은 허용합니다. SQLite 테스트에서는 앱 검사로 같은 규칙을 확인합니다. |
| detection_policies | A03·M02·N01–N07 | UK(rule_code, version) | 정책을 바꾸면 행을 고치지 않고 새 버전 행을 추가합니다. 사건에는 적용한 정책 버전이 남습니다. 초기값은 설정 파일로 시드합니다. |
| moderation_incidents | M01·M05·M06·N01–N05·R02 | UK(dedup_key), IDX(status, severity, detected_at), IDX(target_type, target_id) | 탐지 결과(Spark·규칙 모듈)는 이 테이블에 upsert합니다. 같은 사건이면 `hit_count`를 올립니다. N06(API 트래픽)은 Grafana에서만 다루므로 여기에 넣지 않습니다. |
| moderation_actions | R03·R06·S15 | UK(idempotency_key), IDX(target_type, target_id, created_at) | 조치를 적용하면 대상 상태(`posts.status`·`users.status`·`suspended_until`)와 감사 로그를 같은 트랜잭션에서 바꿉니다. |
| appeals | U19·R05 | UK(action_id) | 조치 하나에 이의제기는 한 번만 받습니다. `reversed`가 되면 `restore`·`unsuspend` 조치를 새로 기록합니다. |
| admin_audit_logs | A05·O06 | IDX(created_at), IDX(actor_id, created_at), IDX(target_type, target_id) | 추가만 합니다. 앱 DB 계정에서 이 테이블의 UPDATE·DELETE 권한을 뺍니다(DB 관리자 작업). |

## 7. 이벤트·분석 (insight)

```mermaid
erDiagram
  event_outbox {
    bigint id PK
    char event_id UK "UUID 36"
    varchar event_type "post.created 등 5.2"
    smallint schema_version
    varchar aggregate_type
    bigint aggregate_id
    json payload "개인정보 제외"
    datetime occurred_at
    datetime published_at "NULL 미발행"
    int attempts
    varchar last_error "255"
  }
  activity_hourly {
    datetime bucket_start PK
    varchar metric PK "dau/posts_created 등"
    varchar dimension PK "all/new/existing 등"
    bigint value
    boolean is_provisional
    datetime computed_at
  }
  search_hourly {
    datetime bucket_start PK
    bigint keyword_id PK
    int searches
    int unique_searchers
    int zero_results
    int clicks
    boolean is_provisional
  }
  search_rank_hourly {
    datetime bucket_start PK "UTC 정각"
    bigint keyword_id PK "논리 참조 tmi.search_keywords.id, 0은 처리 표지"
    bigint searches "분 단위 중복 제거 검색 수"
    bigint unique_searchers "시간별 고유 검색자"
    datetime computed_at "UTC 계산 기준 시각"
    boolean is_provisional "잠정 1, 확정 0"
  }
  search_quality_hourly {
    datetime bucket_start PK "검색 시작 시각을 UTC 정각으로 내림"
    bigint keyword_id PK "검색어 번호"
    bigint searches "중복 제거한 검색"
    bigint zero_results "최초 결과가 없는 검색"
    bigint clicks "유효한 클릭 횟수"
    bigint clicked_searches "결과가 있고 클릭한 검색"
    bigint reacted_searches "클릭한 글에 반응한 검색"
    boolean is_provisional "관찰 중인 검색이 있으면 1"
    datetime computed_at "계산 시각 UTC"
  }
  content_hourly {
    datetime bucket_start PK
    varchar content_type PK "text/image/video"
    int posts_created
    int posts_deleted
    int posts_hidden
    int comments_created
    int likes_added
    int views
  }
  post_dwell_daily {
    date stat_date PK "KST"
    bigint post_id PK
    varchar content_type "text/image/video"
    int exposures "피드 노출"
    int viewers
    int grade_skip "0.5초 미만"
    int grade_skim
    int grade_view
    int grade_interest
    int grade_high "15초 이상"
    int dwell_p50_ms "50번 미만이면 NULL"
    int expected_ms
    decimal normalized_p50 "최대 3"
    int detail_views
    int detail_p50_ms
    int video_plays
    int video_completed
    decimal video_watch_p50
    datetime computed_at
  }
  post_surge_5m {
    datetime window_end PK "5분 구간의 끝"
    bigint post_id PK
    int exposures
    int viewers "5명 미만은 저장 안 함"
    int interested "5초 이상 본 회원"
    int skipped
    decimal usual "직전 1시간의 5분 평균"
    boolean is_surge
    datetime computed_at
  }
  user_interest_scores {
    bigint user_id PK
    varchar interest_type PK "tag/author/post"
    bigint interest_id PK
    int impression_count "태그와 글쓴이는 3번 이상만"
    int interested_count
    decimal score "-1~1, 0이면 평소와 같음"
    datetime computed_at
  }
  retention_cohort {
    date cohort_date PK
    smallint day_n PK "1/7/30"
    int cohort_size
    int retained
    boolean is_final
  }
  incident_summary {
    datetime bucket_start PK
    varchar rule_code PK
    varchar severity PK
    int new_incidents
    int raw_hits
    int confirmed
    int false_positive
  }
  aggregation_freshness {
    varchar pipeline PK
    datetime last_event_at
    datetime computed_at
    int lag_seconds
  }
```

| 테이블 | 스키마 | 기능 | 비고 |
|---|---|---|---|
| event_outbox | tmi | §5.3 | 업무 데이터 변경과 같은 트랜잭션에서 씁니다. 발행기가 `published_at IS NULL`인 행을 Kafka로 보내고, 다시 보낼 때도 같은 `event_id`를 씁니다. `id`는 받는 쪽이 최신 여부를 판단하는 `event_seq`로 씁니다([Kafka 이벤트 명세](kafka-event-spec.md)). IDX(published_at, id). |
| activity_hourly 외 5개 | tmi_admin | O01–O05·S01–S15·C06 | Spark가 `occurred_at` 기준으로 upsert합니다. KST 일별 값은 시간 버킷을 다시 묶어서 계산합니다. 단, DAU·WAU·MAU 같은 고유 수는 합산하지 않고 따로 계산합니다(§4.5). |
| search_rank_hourly | tmi_admin | S10 | 시간별 분 단위 중복 제거 검색 순위. 처리 표지는 0번으로 둡니다. 소수 인원은 내부 비교에만 사용하고 공개 시 고유 검색자 5명 이상을 요구합니다. |
| search_quality_hourly | tmi_admin | S11 | `mart.fact_search`에서 검색 시작 시간과 검색어별로 집계합니다. `search_hourly`는 기존 검색량과 공개 조건에 사용하며 순위 집계 미가동 시 기존 검색량을 제공합니다. 두 표는 동일한 시간과 검색어 번호로 연결합니다. 검색어 원문·회원 번호·검색 번호는 저장하지 않습니다. |
| post_dwell_daily | tmi_admin | S09 | 게시물별 하루 체류 시간입니다. [집계 배치](../../data-pipelines/transforms/post_dwell.py)가 그날 행을 통째로 바꿉니다. 노출이 50번보다 적으면 중앙값이 NULL입니다(#256). |
| post_surge_5m | tmi_admin | S09 | 최근 5분 동안 관심이 급증한 게시물입니다. [Spark 작업](../../data-pipelines/transforms/POST_SURGE.md)이 1분마다 같은 구간의 행을 바꿉니다. 7일 뒤 지웁니다(#261). |
| user_interest_scores | tmi_admin | U26 | 회원의 지금 관심도입니다. [Spark 작업](../../data-pipelines/transforms/user_interest_live.py)만 씁니다. 골드 `mart.user_interest_daily`에 그 뒤의 행동을 더해 회원마다 태그와 글쓴이를 20개까지, 최근 7일에 본 글을 모두 둡니다. 추천 API는 로그인한 회원의 행만 읽습니다(#429, 033). |
| aggregation_freshness | tmi_admin | C06·O05 | 관리자 화면에 "마지막 집계 시각·지연·잠정" 정보를 줍니다. |

검색 품질의 무결과율은 무결과 검색 수를 전체 검색 수로, 클릭률은 클릭한 검색 수를 결과가 있는 검색 수로, 반응률은 반응한 검색 수를 클릭한 검색 수로 나눕니다. 모두 기간 합계로 계산하며 한 검색의 여러 클릭은 클릭 횟수에만 모두 포함합니다. 최초 결과가 0건이던 검색은 탭 전환 뒤 클릭해도 클릭률과 반응률의 대상에서 제외합니다. 각 비율의 분모가 없으면 NULL이며, 집계되지 않은 시간의 수치를 0으로 간주하지 않습니다.

열람·검색·클릭 이벤트(`POST /api/events`)는 MariaDB에 저장하지 않고 Kafka로 바로 보냅니다. 원본 이벤트는 Kafka 보존 기간과 격리 영역에만 남습니다.

## 8. 광고 (ads, v0.2)

가상 예산 자체 광고입니다(기획서 §4.15·§4.16). 실제 결제·과금 테이블은 두지 않습니다. 노출·클릭 원본은 MariaDB가 아니라 Kafka → 레이크로 가고, 서빙에 꼭 필요한 카운터만 MariaDB에 둡니다.

```mermaid
erDiagram
  users ||--o| advertisers : "광고주 프로필 계정"
  advertisers ||--o{ ad_campaigns : "owns"
  ad_campaigns ||--o{ ad_groups : "has"
  ad_groups ||--o{ ad_group_targets : "targets"
  ad_groups ||--o{ ad_creatives : "has"
  ad_creatives }o--o| posts : "연결 게시물"
  ad_creatives }o--o| media_assets : "이미지"
  ad_campaigns ||--o{ ad_daily_delivery : "pacing"
  users ||--o{ ad_user_frequency : "capped"
  users ||--o{ ad_clicks : "clicks"
  ad_creatives ||--o{ ad_clicks : "clicked"
  users ||--o{ ad_hidden_creatives : "hides"
  ad_creatives ||--o{ ad_hidden_creatives : "hidden"

  advertisers {
    bigint id PK
    varchar name "100"
    bigint profile_user_id FK "광고주 SNS 계정, 전환 대상"
    varchar status "active/suspended"
    bigint created_by FK
    datetime created_at
    datetime updated_at
  }
  ad_campaigns {
    bigint id PK
    bigint advertiser_id FK
    varchar name "100"
    varchar objective "awareness/traffic/engagement"
    varchar bid_type "cpm/cpc"
    int bid_amount "가상 포인트, CPM은 1000회당"
    int daily_budget
    int total_budget
    datetime starts_at
    datetime ends_at
    varchar status "draft/review/active/paused/ended"
    bigint created_by FK
    datetime created_at
    datetime updated_at
  }
  ad_groups {
    bigint id PK
    bigint campaign_id FK
    varchar placement "feed/search/tag"
    tinyint frequency_cap_daily "기본 3"
    boolean use_interest "관심 태그 타겟팅"
    varchar status "active/paused"
    datetime created_at
  }
  ad_group_targets {
    bigint id PK
    bigint ad_group_id FK
    varchar target_type "tag/keyword/segment"
    bigint target_ref "hashtag_id, keyword_id"
    varchar target_value "segment 이름"
  }
  ad_creatives {
    bigint id PK
    bigint ad_group_id FK
    varchar headline "40"
    varchar body "200"
    bigint media_id FK "NULL 가능"
    varchar landing_type "profile/post/url"
    bigint landing_post_id FK "NULL 가능"
    varchar landing_url "500, https만"
    varchar link_type "site/shop/recruit/event"
    varchar review_status "pending/approved/rejected/suspended"
    bigint reviewed_by FK
    varchar review_note "300"
    datetime reviewed_at
    int version
    datetime created_at
    datetime updated_at
  }
  ad_daily_delivery {
    bigint campaign_id PK,FK
    date delivery_date PK "KST"
    tinyint hour PK "0-23, KST"
    int served
    int spend "가상 포인트"
    datetime updated_at
  }
  ad_user_frequency {
    bigint user_id PK,FK
    bigint campaign_id PK,FK
    date delivery_date PK
    smallint served
    datetime last_counted_at "마지막으로 센 시각, 30분 안 재노출은 세지 않음"
  }
  ad_clicks {
    char impression_id PK "노출 토큰의 번호"
    bigint campaign_id FK
    bigint creative_id FK
    bigint user_id FK "비회원이면 NULL"
    int charged "예산에서 뺀 금액"
    datetime clicked_at "마지막으로 누른 시각"
  }
  ad_hidden_creatives {
    bigint user_id PK,FK
    bigint creative_id PK,FK
    datetime created_at
  }
```

| 테이블 | 기능 | 제약·인덱스 | 비고 |
|---|---|---|---|
| advertisers | AD01 | IDX(status) | `profile_user_id`는 광고주 SNS 계정입니다. 그 계정을 팔로우하는 행동이 전환입니다(AD05). 그 계정을 차단한 회원에게는 광고를 내보내지 않습니다. |
| ad_campaigns | AD01 | IDX(status, starts_at, ends_at), IDX(advertiser_id) | 상태 전이: `draft → review → active ↔ paused → ended`. 소재가 하나도 승인되지 않으면 `active`가 될 수 없습니다(앱 검사). |
| ad_groups | AD01·AD03 | IDX(campaign_id, status), IDX(placement, status) | 서빙은 `placement`와 상태로 후보를 고릅니다. |
| ad_group_targets | AD03 | IDX(ad_group_id), IDX(target_type, target_ref) | 관심 태그는 `hashtags.id`, 문맥 검색어는 `search_keywords.id`를 가리킵니다. 나이·성별·위치 타겟은 두지 않습니다. |
| ad_creatives | AD01·AD02 | IDX(ad_group_id, review_status) | 등록·수정되면 `review_status=pending`과 `version+1`로 바뀌고, 콘텐츠 탐지가 돌아갑니다. 결과는 `moderation_incidents`(`target_type=ad_creative`)에 남습니다. |
| ad_daily_delivery | AD03 페이싱 | PK(campaign_id, delivery_date, hour) | 서빙 때 `UPDATE … SET served=served+1, spend=spend+?` 원자 증가로 예산 초과를 막습니다. CPC 지출은 누를 때 `POST /api/events`가 바로 반영합니다(#286). 확정 지출은 `tmi_admin.ad_hourly` 기준입니다. |
| ad_user_frequency | AD03 빈도 제한 | PK(user_id, campaign_id, delivery_date) | 같은 광고를 30분 안에 다시 실으면 `served`를 올리지 않습니다(`last_counted_at`, #224, 032). 7일 지난 행은 정기 작업으로 지웁니다. 서버 2대의 공유 카운터를 Redis로 옮길지는 API Q-3과 함께 정합니다. |
| ad_clicks | AD03 페이싱 | PK(impression_id) | CPC 광고를 누른 기록입니다. 노출 하나에 비용을 한 번만 뺍니다(#286). |
| ad_hidden_creatives | AD08 | PK(user_id, creative_id) | 숨긴 소재는 다시 내보내지 않습니다. |

`moderation_incidents.target_type`과 `moderation_actions.target_type`에 `ad_creative`를 허용 값으로 추가합니다. 소재 심사도 기존 대기열(M05)에서 처리하기 위해서입니다.

## 9. 실험 (experiments, v0.2)

```mermaid
erDiagram
  experiments ||--o{ experiment_variants : "has"
  experiments ||--o{ experiment_metrics : "measures"
  metric_definitions ||--o{ experiment_metrics : "uses"
  users ||--o{ experiments : "owner"

  experiments {
    bigint id PK
    varchar exp_key UK "40, 해시 시드"
    varchar title "100"
    varchar hypothesis "500"
    varchar surface "feed/search/ad_creative/onboarding"
    tinyint traffic_pct "참여 비율 0-100"
    varchar status "draft/running/stopped/concluded"
    datetime started_at
    datetime ended_at
    bigint owner_id FK
    datetime created_at
  }
  experiment_variants {
    bigint id PK
    bigint experiment_id FK
    varchar variant_key "control/treatment_a"
    tinyint weight_pct "합계 100"
    json config "화면 플래그 값"
  }
  experiment_metrics {
    bigint experiment_id PK,FK
    varchar metric_key PK,FK
    varchar role "primary/guardrail"
    decimal min_detectable_effect
  }
```

| 테이블 | 기능 | 제약·인덱스 | 비고 |
|---|---|---|---|
| experiments | BA04 | UK(exp_key), IDX(status) | `running`이 된 뒤에는 `traffic_pct`·변형 비율·지표를 바꿀 수 없습니다(앱 검사). 바꾸려면 새 실험을 만듭니다. |
| experiment_variants | BA04 | UK(experiment_id, variant_key) | 배정은 `hash(user_id, exp_key) mod 100`으로 계산하므로 회원별 배정 테이블이 없습니다. 노출은 `experiment.exposed` 이벤트로 레이크에 남습니다. |
| experiment_metrics | BA04 | PK(experiment_id, metric_key) | 주요 지표는 실험당 1개입니다(앱 검사). |

## 10. 트렌드·데이터 품질·지표 정의 (insight, v0.2)

모두 `tmi_admin`에 둡니다. 레이크(HDFS) 테이블은 §10.2에 목록만 적습니다.

```mermaid
erDiagram
  metric_definitions {
    varchar metric_key PK "dau, ad_ctr 등"
    int version PK
    varchar title "100"
    varchar unit "users/count/pct/points"
    text definition_sql
    varchar owner_service "insight 등"
    boolean is_current
    datetime created_at
  }
  content_tag_hourly {
    datetime bucket_start PK "UTC 정각"
    bigint tag_id PK "논리 참조 tmi.hashtags.id, 0은 처리 표지"
    bigint posts "고유 게시글 수"
    bigint unique_authors "시간별 고유 작성자"
    datetime computed_at "UTC 계산 기준 시각"
    boolean is_provisional "잠정 1, 확정 0"
  }
  trend_keywords_hourly {
    datetime bucket_start PK
    varchar source PK "content/search"
    varchar term PK "50, 정규화"
    int doc_count
    int unique_authors "5 미만은 저장 안 함"
    decimal growth_rate
    decimal tfidf_score
    boolean is_provisional
  }
  trend_topics {
    bigint id PK
    varchar label "50"
    date period_start
    varchar period "day/week"
    json keywords "대표 키워드와 가중치"
    decimal score
    decimal search_to_post_ratio "콘텐츠 갭"
    varchar review_status "pending/approved/rejected/held"
    bigint reviewed_by "업무 DB users.id"
    datetime reviewed_at
    datetime computed_at
  }
  search_reformulations_daily {
    date day PK "검색 시작일 KST"
    bigint keyword_id PK "최초 검색어 tmi.search_keywords.id"
    bigint requery_keyword_id PK "다음 검색어 tmi.search_keywords.id"
    int unique_searchers "방향별 고유 검색자 5명 이상"
    datetime computed_at "UTC 계산 시각"
  }
  trend_cooccurrence_daily {
    date day PK
    varchar term_a PK
    varchar term_b PK
    int co_docs
    decimal pmi
  }
  ad_exposure_daily {
    date stat_date PK "KST"
    bigint creative_id PK
    tinyint nth PK "그날 몇 번째로 봤는지, 5는 5번째 이상"
    int exposed
    int viewable
    json dwell_hist "보인 시간 분포"
  }
  ad_reach_daily {
    date stat_date PK "KST"
    bigint creative_id PK
    bigint user_id PK
    int viewable
  }
  ad_hourly {
    datetime bucket_start PK
    bigint creative_id PK
    bigint campaign_id
    int served
    int viewable
    int clicks
    int invalid_clicks
    int conversions
    int reach
    int spend
    boolean is_provisional
  }
  experiment_results {
    varchar exp_key PK
    varchar variant_key PK
    varchar metric_key PK
    date as_of PK
    int exposed_users
    decimal metric_value
    decimal lift_pct
    decimal ci_low
    decimal ci_high
    decimal p_value
    boolean srm_flag
  }
  dq_checks {
    varchar check_id PK "events_dup_rate 등"
    varchar dataset "clean.events 등"
    varchar rule "schema/not_null/unique/row_count_diff/freshness"
    decimal threshold
    varchar severity "warning/critical"
    varchar affects_metrics "관련 metric_key 목록"
  }
  dq_check_runs {
    bigint id PK
    varchar check_id FK
    date partition_dt
    varchar status "pass/fail/error"
    decimal observed
    decimal expected
    datetime run_at
  }
  pipeline_runs {
    bigint id PK
    varchar job "mart_user_daily 등"
    date partition_dt
    boolean is_backfill
    varchar status "running/success/failed"
    bigint rows_written
    datetime started_at
    datetime ended_at
  }
  external_trend_daily {
    date day PK
    varchar provider PK "naver_datalab 등"
    varchar term PK "50, 정규화"
    decimal ratio "기간 최댓값 100 기준 상대 지수"
    datetime fetched_at
  }
  data_assets {
    varchar asset_key PK "tmi.posts, mart.user_daily 등"
    varchar layer "db/raw/clean/mart/analytics"
    varchar owner_service "account/content/discovery/insight/ops"
    varchar pii_level "none/pseudonymous/identifiable"
    smallint retention_days
    varchar access_roles "operator,analyst 등"
    varchar description "300"
    datetime reviewed_at
  }
  dq_checks ||--o{ dq_check_runs : "runs"
```

### 10.1 테이블 설명

| 테이블 | 스키마 | 기능 | 비고 |
|---|---|---|---|
| metric_definitions | tmi_admin | DE06·AD06 | 지표 사전의 단일 기준입니다. 통계 API는 `is_current=true` 버전을 응답에 함께 줍니다(`metric_version`). 정의를 바꾸면 새 버전 행을 추가합니다. |
| content_tag_hourly | tmi_admin | TR02 | 시간별 공개 태그 게시글과 고유 작성자. 처리 표지는 0번으로 둡니다. 고유 작성자 5명 미만은 저장하지 않습니다. 기존 일별 표와 합산하지 않습니다. |
| trend_keywords_hourly | tmi_admin | TR02·TR06 | 고유 작성자 5명 미만인 키워드는 Spark 단계에서 버리고 저장하지 않습니다. 원문 검색어 대신 정규화 키워드만 둡니다. |
| trend_topics | tmi_admin | TR03·TR04·TR06·TR07·U29 | 심사 상태는 운영자가 API로 바꿉니다. 분석 DB에 쓰기 권한이 필요하므로, 심사 결과를 업무 DB의 별도 테이블(`trend_topic_reviews`)에 둘지는 D-7에서 정합니다. |
| search_reformulations_daily | tmi_admin | U15 | 한국 날짜별 5분 내 재검색 방향과 고유 검색자. 양방향을 분리합니다. 검색어 사전의 두 항목 모두 승인 상태여야 제안합니다. 사용자·세션·원문은 저장하지 않습니다. |
| trend_cooccurrence_daily | tmi_admin | TR03 | 연관어입니다. `term_a < term_b`로 한 쌍만 저장합니다. |
| ad_exposure_daily | tmi_admin | AD06 | 소재별 하루 노출과 보인 시간의 분포입니다. 중앙값은 더할 수 없지만 분포는 더할 수 있어, 어느 기간이든 중앙값을 구합니다(#259). |
| ad_reach_daily | tmi_admin | AD06 | 광고를 본 회원입니다. 며칠 동안 본 사람을 한 명으로 세려고 둡니다. 리포트에는 사람 수만 나갑니다. |
| ad_hourly | tmi_admin | AD05–AD07 | 확정 광고 지표입니다. 무효 클릭은 `clicks`에서 빼고 `invalid_clicks`에 따로 셉니다. 전환은 일 배치에서 7일 귀속으로 다시 계산하므로 7일 동안은 `is_provisional=true`입니다. |
| experiment_results | tmi_admin | BA04 | 일 배치 결과입니다. `srm_flag`는 실제 노출 비율이 설정과 크게 다를 때(카이제곱 p < 0.001) 켜집니다. |
| dq_checks·dq_check_runs | tmi_admin | DE05 | 실패 결과는 Grafana 경보로 나가고, 통계 API는 `affects_metrics`에 걸린 지표에 `quality_warning`을 붙입니다. |
| external_trend_daily | tmi_admin | DE09·TR08 | 외부 공식 API에서 받은 상대 지수입니다. 절대량이 아니므로 TMI 건수와 같은 축에 그리지 않고 상관·선행 비교에만 씁니다. 원본 응답은 `raw.external_<provider>`에 남깁니다. |
| data_assets | tmi_admin | DE08·DE10 | 데이터 카탈로그이자 거버넌스 등록부입니다. 새 마이그레이션이 테이블을 만들면 같은 PR에서 등록해야 하고, CI가 이를 확인합니다. `pii_level=identifiable`인 자산은 레이크 clean 계층으로 내려가지 않습니다. |
| pipeline_runs | tmi_admin | DE04·DE07 | 배치·백필 실행 기록입니다. 같은 `job`·`partition_dt`를 다시 돌리면 파티션을 덮어씁니다. |

### 10.2 데이터 레이크 테이블 (HDFS, Parquet)

| 계층 | 테이블 | 파티션 | 내용 |
|---|---|---|---|
| raw | `raw.events`, `raw.cdc_<table>` | `dt`(수신일, KST), `event_type` | Kafka 메시지 원본. CDC는 DE03(P1) |
| clean | `clean.events` | `dt`(발생일 `occurred_at`, KST) | `event_id` 중복 제거, 스키마 검증, 개인정보 필드 제거 |
| clean | `clean.post_exposures` 등 주제별 표 12개 | `dt` | `clean.events`의 payload를 표로 편 것. 본문은 글자 수만. 목록은 [lake.py](../../data-pipelines/transforms/lake.py) |
| clean | `clean.excluded_rows`, `clean.value_issues` | `dt` | 제외한 행의 위치와 이유, DB에 없는 글 |
| clean | `clean.posts_text` | `dt` | 공개 글의 형태소 분석 결과(TR01). 숨김·삭제 글은 다음 배치에서 빠짐 |
| mart | `mart.user_daily`, `mart.post_daily`, `mart.session` | `dt` | BA02 분석 마트 |
| mart | `mart.ad_events`, `mart.ad_attribution` | `dt` | 광고 노출·클릭·전환 귀속(AD05) |
| mart | `mart.experiment_exposure` | `dt` | 회원·실험별 첫 노출(BA04) |
| raw | `raw.external_<provider>` | `dt`(수집일) | 외부 공식 API 원본 응답(DE09) |

raw·clean·mart는 레이크하우스의 bronze·silver·gold와 같은 뜻입니다.

### 10.3 계정 성장 분석 제공 표

소유자가 승인한 CRG-F2/F3의 `tmi_admin` 제공 표 설계입니다. [Phase 5 제공 표](creator-growth-admin-serving.md#2-mariadb-스키마)에 전체 열·타입·제약·인덱스와 보존 기준을 기록합니다. [Phase 6 API](creator-growth-admin-api.md)에서 심사 권한과 판단 근거 변경 표시를 정의합니다.

```mermaid
erDiagram
  creator_weekly_publications {
    date week_start PK
    bigint publication_id
    varchar metric_version
    boolean is_final
    datetime computed_at
    datetime published_at
    bigint row_count
    char source_fingerprint
    json quality_warning
  }
  creator_weekly {
    date week_start PK, FK
    bigint author_id PK "tmi.users 논리 참조"
    bigint post_count
    bigint hidden_post_count
    bigint received_exposure_count
    bigint received_view_count
    bigint viewer_count
    bigint received_like_count
    bigint received_bookmark_count
    bigint received_comment_count
    bigint received_follow_count
    bigint lost_follower_count
    bigint follower_count
    bigint follower_net
    decimal engagement_rate "7,4"
    decimal engagement_change_ratio "7,4"
    smallint engagement_up_streak_weeks
    tinyint active_week_count_8w
    tinyint history_week_count
    bigint sanction_count
    boolean is_suspended
    boolean is_virtual
  }
  creator_reviews {
    bigint id PK
    date week_start
    bigint author_id "tmi.users 논리 참조"
    varchar decision
    varchar note
    bigint reviewer_id "tmi.users 논리 참조"
    varchar idempotency_key UK
    bigint expected_review_id
    bigint publication_id
    varchar metric_version
    datetime metric_computed_at
    json metric_snapshot
    datetime created_at
  }
  creator_weekly_publications ||--o{ creator_weekly : "week_start"
  creator_weekly o|..o{ creator_reviews : "week_start, author_id 논리 참조"
```

| 표 | 행과 키 | 작성 주체 |
| --- | --- | --- |
| `tmi_admin.creator_weekly` | 작성자 한 명의 한 주. PK `(week_start, author_id)`, 상세 `(author_id, week_start)`, 주별 정렬 인덱스 3개. | Spark 게시 작업 |
| `tmi_admin.creator_reviews` | 승인·보류 한 건. PK `id`, UK `idempotency_key`, 주·계정별 최신/이력 인덱스. 판단 당시 지표·버전과 함께 추가한다. | 관리자 API. 기존 `admin_audit_logs`와 함께 커밋. |
| `tmi_admin.creator_weekly_publications` | 게시된 주 하나, 빈 주도 포함. PK `week_start`. 지표 행과 같은 트랜잭션으로 공개. | Spark 게시 작업 |

세 표의 설치본은 [031번 추가형 마이그레이션](../../database/migrations/031_create_creator_admin_tables.sql)과 일치한다. MariaDB 10.11에서는 AUTO_INCREMENT 열이 CHECK에 들어갈 수 없어 심사 ID는 UNSIGNED 자동 발급으로 양수를 보장한다. 심사와 감사는 업무 계정에 추가 권한만 부여한다.

심사에서 주 지표, 게시 판본, 작성자·심사자 연결은 논리 참조입니다. 지표의 재게시·만료 뒤에도 심사 이력에서 당시 판본을 확인할 수 있습니다. 주별 제공 표에서 게시 상태 표를 참조하는 물리 FK에 DELETE RESTRICT를 사용합니다. 마이그레이션은 별도 구현 PR에서 작성하며 운영 적용은 소유자에게 별도로 승인받습니다.

## 11. 결정이 필요한 사항

| ID | 내용 | 제안 |
|---|---|---|
| D-1 | MariaDB 버전 | 운영 기준은 10.11.14로 확정했습니다. 로컬 Compose도 동일한 버전을 사용합니다. |
| D-2 | 비밀번호 해시 | argon2id(`argon2-cffi`) 또는 bcrypt 중에서 정합니다. 의존성 추가 PR이 필요합니다. |
| D-3 | 검색 구현 | 처음에는 `LIKE`와 해시태그·핸들 접두 일치로 시작합니다. 한국어 부분 일치가 필요하면 InnoDB FULLTEXT(ngram) 지원 여부를 확인하거나 별도 색인을 씁니다. |
| D-4 | 분석 스키마 | 같은 서버의 별도 DB `tmi_admin`으로 정했습니다. 앱 계정은 분석 DB를 읽기만 하고, Spark 계정만 씁니다. |
| D-5 | 탈퇴 처리 | 익명화 범위(email·handle·profile)와 콘텐츠 처리(유지·숨김) 보존 기간을 A06과 함께 정합니다. |
| D-6 | 비회원 읽기 | 기획서 §3.2 결정에 따라 피드·상세 API의 인증 요구가 달라집니다. |
| D-7 | 트렌드 심사 결과 위치 | 앱 계정에 분석 DB 쓰기 권한을 주지 않으려면 업무 DB에 `trend_topic_reviews(topic_id, status, reviewed_by)`를 두고 Spark가 읽게 합니다. |
| D-8 | 광고 서빙 카운터 | `ad_daily_delivery`·`ad_user_frequency`를 MariaDB에 둘지 Redis로 옮길지 정합니다. 부하 측정 후 결정합니다. |
| D-9 | 레이크 보존 기간 | raw 30일, clean 180일, mart 1년(제안). 실습 HDFS 용량을 확인합니다. |
| D-10 | 외부 API 대상 | 네이버 데이터랩 검색어 트렌드(공식 API, 키 필요)를 1순위로 제안합니다. 키는 Jenkins 자격 증명·환경 변수로만 다룹니다. |
