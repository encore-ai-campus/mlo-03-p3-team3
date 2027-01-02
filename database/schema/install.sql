-- MariaDB 10.11.14 / ERD v0.2, 마이그레이션 012~027 및 브랜치별 검색 집계 반영. 빈 대상 전용. mariadb 배치 모드로 실행 (--force 금지).
-- 기존 설치와 병행 실행하지 않는다. DDL은 자동 커밋되므로 실패 시 README 참고.
SET NAMES utf8mb4;
SET SESSION time_zone = '+00:00';
SET SESSION sql_mode = 'STRICT_ALL_TABLES,NO_ZERO_DATE,NO_ZERO_IN_DATE,ERROR_FOR_DIVISION_BY_ZERO,NO_AUTO_VALUE_ON_ZERO,NO_ENGINE_SUBSTITUTION';
SET SESSION foreign_key_checks = 1;
SET SESSION check_constraint_checks = 1;

-- 이전 분석 DB만 남은 환경도 신규 설치 대상에서 제외한다.
DELIMITER //
BEGIN NOT ATOMIC
    IF EXISTS (SELECT 1 FROM information_schema.SCHEMATA WHERE SCHEMA_NAME IN ('tmi', 'tmi_ads', 'tmi_admin', 'tmi_analytics')) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Target database already exists. Stop.';
    END IF;
END//
DELIMITER ;

-- SNS 및 공용 업무 테이블
CREATE DATABASE tmi CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
USE tmi;

CREATE TABLE `users` (
    `id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    `email` VARCHAR(255) NOT NULL COMMENT '255, 타인에게 비공개',
    `password_hash` VARCHAR(255) NOT NULL,
    `handle` VARCHAR(20) NOT NULL COMMENT '3-20, a-z0-9_',
    `role` VARCHAR(20) NOT NULL DEFAULT 'member' COMMENT 'member/operator/analyst/ad_manager/admin',
    `status` VARCHAR(20) NOT NULL DEFAULT 'active' COMMENT 'active/suspended/withdrawn',
    `personalized_ads` BOOLEAN NOT NULL DEFAULT 1 COMMENT '기본 true, U28',
    `suspended_until` DATETIME(3) NULL COMMENT 'NULL 가능',
    `last_active_at` DATETIME(3) NULL COMMENT 'NULL 가능',
    `withdrawn_at` DATETIME(3) NULL COMMENT 'NULL 가능',
    `created_at` DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    `updated_at` DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (`id`),
    UNIQUE KEY `uk_users_1` (`email`),
    UNIQUE KEY `uk_users_2` (`handle`),
    KEY `idx_users_3` (`status`, `created_at`),
    CONSTRAINT ck_users_1 CHECK (role IN ('member','operator','analyst','ad_manager','admin')),
    CONSTRAINT ck_users_2 CHECK (status IN ('active','suspended','withdrawn'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `profiles` (
    `user_id` BIGINT UNSIGNED NOT NULL,
    `nickname` VARCHAR(30) NOT NULL,
    `bio` VARCHAR(160) NOT NULL DEFAULT '',
    `avatar_media_id` BIGINT UNSIGNED NULL COMMENT 'NULL 가능',
    `updated_at` DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (`user_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `business_profiles` (
    `user_id` BIGINT UNSIGNED NOT NULL,
    `type` VARCHAR(20) NOT NULL COMMENT 'business/creator',
    `category` VARCHAR(20) NOT NULL COMMENT '카테고리 코드, 허용 값은 앱에서 검사',
    `show_category` BOOLEAN NOT NULL DEFAULT 1 COMMENT '프로필에 카테고리 보이기',
    `public_email` VARCHAR(255) NULL COMMENT '공개 이메일, 로그인 이메일과 별개',
    `public_phone` VARCHAR(20) NULL COMMENT '공개 전화번호',
    `website` VARCHAR(255) NULL COMMENT 'http 또는 https',
    `show_contact` BOOLEAN NOT NULL DEFAULT 0 COMMENT '연락하기 버튼 보이기',
    `status` VARCHAR(20) NOT NULL DEFAULT 'active' COMMENT 'active/off',
    `created_at` DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    `updated_at` DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (`user_id`),
    CONSTRAINT `ck_business_profiles_1` CHECK (`type` IN ('business','creator')),
    CONSTRAINT `ck_business_profiles_2` CHECK (`status` IN ('active','off'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `user_sessions` (
    `id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    `user_id` BIGINT UNSIGNED NOT NULL,
    `token_hash` CHAR(64) COLLATE utf8mb4_bin NOT NULL COMMENT 'SHA-256 hex 64',
    `expires_at` DATETIME(3) NOT NULL,
    `revoked_at` DATETIME(3) NULL COMMENT 'NULL 가능',
    `last_seen_at` DATETIME(3) NOT NULL,
    `created_at` DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (`id`),
    UNIQUE KEY `uk_user_sessions_1` (`token_hash`),
    KEY `idx_user_sessions_2` (`user_id`, `revoked_at`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `terms_agreements` (
    `id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    `user_id` BIGINT UNSIGNED NOT NULL,
    `terms_type` VARCHAR(20) NOT NULL COMMENT 'terms/privacy',
    `terms_version` VARCHAR(20) NOT NULL,
    `agreed_at` DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (`id`),
    KEY `idx_terms_agreements_1` (`user_id`, `terms_type`),
    CONSTRAINT ck_terms_agreements_1 CHECK (terms_type IN ('terms','privacy'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `follows` (
    `follower_id` BIGINT UNSIGNED NOT NULL,
    `followee_id` BIGINT UNSIGNED NOT NULL,
    `created_at` DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (`follower_id`, `followee_id`),
    KEY `idx_follows_1` (`followee_id`, `created_at`),
    CONSTRAINT ck_follows_1 CHECK (follower_id <> followee_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `blocks` (
    `blocker_id` BIGINT UNSIGNED NOT NULL,
    `blocked_id` BIGINT UNSIGNED NOT NULL,
    `created_at` DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (`blocker_id`, `blocked_id`),
    KEY `idx_blocks_1` (`blocked_id`),
    CONSTRAINT ck_blocks_1 CHECK (blocker_id <> blocked_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `posts` (
    `id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    `author_id` BIGINT UNSIGNED NOT NULL,
    `title` VARCHAR(100) NOT NULL,
    `content` TEXT NOT NULL COMMENT '2000자',
    `status` VARCHAR(20) NOT NULL DEFAULT 'active' COMMENT 'active/deleted/hidden/ad(광고의 반응을 모으는 글)',
    `version` INT NOT NULL DEFAULT 1 COMMENT '수정마다 1 증가, 탐지 버전',
    `like_count` INT NOT NULL DEFAULT 0,
    `comment_count` INT NOT NULL DEFAULT 0,
    `created_at` DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    `updated_at` DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    `deleted_at` DATETIME(3) NULL COMMENT 'NULL 가능',
    `background_color` CHAR(7) NULL COMMENT '#rrggbb, NULL이면 기본색',
    PRIMARY KEY (`id`),
    KEY `idx_posts_1` (`status`, `created_at`, `id`),
    KEY `idx_posts_2` (`author_id`, `created_at`, `id`),
    CONSTRAINT ck_posts_1 CHECK (status IN ('active','deleted','hidden','ad')),
    CONSTRAINT ck_posts_2 CHECK (like_count >= 0 AND comment_count >= 0),
    CONSTRAINT ck_posts_3 CHECK (background_color REGEXP '^#[0-9a-f]{6}$')
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `comments` (
    `id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    `post_id` BIGINT UNSIGNED NOT NULL,
    `author_id` BIGINT UNSIGNED NOT NULL,
    `content` VARCHAR(500) NOT NULL,
    `status` VARCHAR(20) NOT NULL DEFAULT 'active' COMMENT 'active/deleted/hidden',
    `version` INT NOT NULL DEFAULT 1,
    `created_at` DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    `updated_at` DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    `deleted_at` DATETIME(3) NULL COMMENT 'NULL 가능',
    `parent_id` BIGINT UNSIGNED NULL COMMENT 'NULL이면 원댓글, 답글이면 항상 원댓글의 id',
    PRIMARY KEY (`id`),
    KEY `idx_comments_1` (`post_id`, `status`, `created_at`, `id`),
    KEY `idx_comments_2` (`author_id`, `created_at`),
    KEY `idx_comments_3` (`parent_id`, `created_at`, `id`),
    CONSTRAINT ck_comments_1 CHECK (status IN ('active','deleted','hidden'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `post_likes` (
    `post_id` BIGINT UNSIGNED NOT NULL,
    `user_id` BIGINT UNSIGNED NOT NULL,
    `created_at` DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (`post_id`, `user_id`),
    KEY `idx_post_likes_1` (`user_id`, `created_at`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `hashtags` (
    `id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    `name` VARCHAR(50) NOT NULL COMMENT '50, 정규화 소문자',
    `display_name` VARCHAR(50) NOT NULL,
    `review_status` VARCHAR(20) NOT NULL DEFAULT 'pending' COMMENT 'pending/approved/rejected',
    `created_at` DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (`id`),
    UNIQUE KEY `uk_hashtags_1` (`name`),
    CONSTRAINT ck_hashtags_1 CHECK (review_status IN ('pending','approved','rejected'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

CREATE TABLE `post_hashtags` (
    `post_id` BIGINT UNSIGNED NOT NULL,
    `hashtag_id` BIGINT UNSIGNED NOT NULL,
    `position` TINYINT NOT NULL DEFAULT 0 COMMENT '0-4',
    PRIMARY KEY (`post_id`, `hashtag_id`),
    KEY `idx_post_hashtags_1` (`hashtag_id`, `post_id`),
    CONSTRAINT ck_post_hashtags_1 CHECK (position BETWEEN 0 AND 4)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `media_assets` (
    `id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    `owner_id` BIGINT UNSIGNED NOT NULL,
    `post_id` BIGINT UNSIGNED NULL COMMENT 'NULL 첨부 전',
    `kind` VARCHAR(20) NOT NULL COMMENT 'image/video',
    `storage_key` VARCHAR(255) COLLATE utf8mb4_bin NOT NULL,
    `mime_type` VARCHAR(50) NOT NULL,
    `byte_size` INT NOT NULL,
    `width` SMALLINT NOT NULL,
    `height` SMALLINT NOT NULL,
    `duration_ms` INT NULL COMMENT '영상만',
    `status` VARCHAR(20) NOT NULL COMMENT 'uploaded/attached/processing/failed/deleted',
    `sort_order` TINYINT NOT NULL DEFAULT 0,
    `created_at` DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (`id`),
    UNIQUE KEY `uk_media_assets_1` (`storage_key`),
    KEY `idx_media_assets_2` (`post_id`, `sort_order`),
    KEY `idx_media_assets_3` (`owner_id`, `status`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `bookmarks` (
    `user_id` BIGINT UNSIGNED NOT NULL,
    `post_id` BIGINT UNSIGNED NOT NULL,
    `created_at` DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (`user_id`, `post_id`),
    KEY `idx_bookmarks_1` (`user_id`, `created_at`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `reposts` (
    `user_id` BIGINT UNSIGNED NOT NULL,
    `post_id` BIGINT UNSIGNED NOT NULL,
    `created_at` DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (`user_id`, `post_id`),
    KEY `idx_reposts_user_created` (`user_id`, `created_at`),
    KEY `idx_reposts_post_id` (`post_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `hidden_posts` (
    `user_id` BIGINT UNSIGNED NOT NULL,
    `post_id` BIGINT UNSIGNED NOT NULL,
    `created_at` DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (`user_id`, `post_id`),
    KEY `idx_hidden_posts_post_id` (`post_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `search_keywords` (
    `id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    `normalized` VARCHAR(50) NOT NULL COMMENT '50, NFKC·소문자·공백정리',
    `review_status` VARCHAR(20) NOT NULL DEFAULT 'pending' COMMENT 'pending/approved/rejected/excluded',
    `reviewed_by` BIGINT UNSIGNED NULL COMMENT 'NULL 가능',
    `reviewed_at` DATETIME(3) NULL,
    `first_seen_at` DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (`id`),
    UNIQUE KEY `uk_search_keywords_1` (`normalized`),
    KEY ix_search_keywords_review (review_status),
    CONSTRAINT ck_search_keywords_1 CHECK (review_status IN ('pending','approved','rejected','excluded'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

CREATE TABLE `notifications` (
    `id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    `recipient_id` BIGINT UNSIGNED NOT NULL,
    `actor_id` BIGINT UNSIGNED NULL COMMENT 'NULL 가능',
    `type` VARCHAR(20) NOT NULL COMMENT 'comment/like/follow/invite/moderation',
    `target_type` VARCHAR(20) NOT NULL COMMENT 'post/comment/user/room/action',
    `target_id` BIGINT UNSIGNED NOT NULL,
    `group_key` VARCHAR(191) NOT NULL COMMENT '중복 묶기',
    `group_count` INT NOT NULL DEFAULT 1,
    `read_at` DATETIME(3) NULL COMMENT 'NULL 가능',
    `created_at` DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (`id`),
    KEY `idx_notifications_1` (`recipient_id`, `read_at`, `created_at`),
    UNIQUE KEY `uk_notifications_2` (`recipient_id`, `group_key`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `notification_settings` (
    `user_id` BIGINT UNSIGNED NOT NULL,
    `type` VARCHAR(20) NOT NULL,
    `enabled` BOOLEAN NOT NULL DEFAULT 1,
    PRIMARY KEY (`user_id`, `type`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `chat_rooms` (
    `id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    `kind` VARCHAR(20) NOT NULL COMMENT 'direct/group',
    `title` VARCHAR(50) NULL COMMENT '50, 그룹만',
    `created_by` BIGINT UNSIGNED NOT NULL,
    `last_seq` BIGINT UNSIGNED NOT NULL DEFAULT 0,
    `created_at` DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (`id`),
    KEY `idx_chat_rooms_1` (`created_by`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `chat_room_members` (
    `room_id` BIGINT UNSIGNED NOT NULL,
    `user_id` BIGINT UNSIGNED NOT NULL,
    `state` VARCHAR(20) NOT NULL COMMENT 'invited/joined/left',
    `last_read_seq` BIGINT UNSIGNED NOT NULL DEFAULT 0,
    `joined_at` DATETIME(3) NULL,
    `left_at` DATETIME(3) NULL,
    PRIMARY KEY (`room_id`, `user_id`),
    KEY `idx_chat_room_members_1` (`user_id`, `state`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `chat_messages` (
    `id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    `room_id` BIGINT UNSIGNED NOT NULL,
    `seq` BIGINT UNSIGNED NOT NULL COMMENT '방 안 순번',
    `sender_id` BIGINT UNSIGNED NOT NULL,
    `client_request_id` VARCHAR(36) NOT NULL COMMENT '36, 중복 방지',
    `message_type` VARCHAR(20) NOT NULL COMMENT 'text/post_share/image/video',
    `body` VARCHAR(1000) NULL,
    `ref_id` BIGINT UNSIGNED NULL COMMENT '공유 글·미디어',
    `created_at` DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    `reply_to_id` BIGINT UNSIGNED NULL COMMENT '답장한 원본 메시지, 답장이 아니면 NULL',
    PRIMARY KEY (`id`),
    UNIQUE KEY `uk_chat_messages_1` (`room_id`, `seq`),
    UNIQUE KEY `uk_chat_messages_2` (`sender_id`, `client_request_id`),
    KEY `idx_chat_messages_3` (`reply_to_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `chat_message_reactions` (
    `message_id` BIGINT UNSIGNED NOT NULL,
    `user_id` BIGINT UNSIGNED NOT NULL,
    `reaction` VARCHAR(12) NOT NULL,
    PRIMARY KEY (`message_id`, `user_id`),
    KEY `idx_chat_message_reactions_user_id` (`user_id`),
    CONSTRAINT `fk_chat_message_reactions_message_id` FOREIGN KEY (`message_id`) REFERENCES `chat_messages` (`id`),
    CONSTRAINT `fk_chat_message_reactions_user_id` FOREIGN KEY (`user_id`) REFERENCES `users` (`id`),
    CONSTRAINT `ck_chat_message_reactions_reaction` CHECK (`reaction` IN ('heart','like','laugh','wow','sad','angry','question'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `reports` (
    `id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    `reporter_id` BIGINT UNSIGNED NOT NULL,
    `target_type` VARCHAR(20) NOT NULL COMMENT 'post/comment/user',
    `target_id` BIGINT UNSIGNED NOT NULL,
    `reason_code` VARCHAR(32) NOT NULL COMMENT 'spam/abuse/hate/sexual/privacy/etc',
    `detail` VARCHAR(500) NOT NULL DEFAULT '',
    `status` VARCHAR(20) NOT NULL DEFAULT 'received' COMMENT 'received/pending/in_review/actioned/dismissed',
    `incident_id` BIGINT UNSIGNED NULL COMMENT 'NULL 가능',
    `active_marker` TINYINT AS (CASE WHEN status IN ('received','pending','in_review') THEN 1 ELSE NULL END) STORED COMMENT '생성열: 미종결 1 아니면 NULL',
    `created_at` DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    `resolved_at` DATETIME(3) NULL,
    PRIMARY KEY (`id`),
    UNIQUE KEY `uk_reports_1` (`reporter_id`, `target_type`, `target_id`, `active_marker`),
    KEY `idx_reports_2` (`status`, `created_at`),
    KEY `idx_reports_3` (`target_type`, `target_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `appeals` (
    `id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    `action_id` BIGINT UNSIGNED NOT NULL,
    `user_id` BIGINT UNSIGNED NOT NULL,
    `reason` VARCHAR(1000) NOT NULL,
    `status` VARCHAR(20) NOT NULL DEFAULT 'received' COMMENT 'received/in_review/upheld/reversed',
    `reviewer_id` BIGINT UNSIGNED NULL,
    `decision_note` VARCHAR(500) NULL,
    `decided_at` DATETIME(3) NULL,
    `created_at` DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (`id`),
    UNIQUE KEY `uk_appeals_1` (`action_id`),
    KEY ix_appeals_user (user_id, created_at),
    CONSTRAINT ck_appeals_1 CHECK (status IN ('received','in_review','upheld','reversed'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `event_outbox` (
    `id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    `event_id` CHAR(36) NOT NULL COMMENT 'UUID 36',
    `event_type` VARCHAR(80) NOT NULL COMMENT 'post.created 등 5.2',
    `schema_version` SMALLINT NOT NULL DEFAULT 1,
    `aggregate_type` VARCHAR(64) NOT NULL,
    `aggregate_id` BIGINT UNSIGNED NOT NULL,
    `payload` JSON NOT NULL COMMENT '개인정보 제외',
    `occurred_at` DATETIME(3) NOT NULL,
    `published_at` DATETIME(3) NULL COMMENT 'NULL 미발행',
    `attempts` INT NOT NULL DEFAULT 0,
    `last_error` VARCHAR(255) NULL,
    PRIMARY KEY (`id`),
    UNIQUE KEY `uk_event_outbox_1` (`event_id`),
    KEY `idx_event_outbox_2` (`published_at`, `id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 광고 테이블
CREATE DATABASE tmi_ads CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
USE tmi_ads;

CREATE TABLE `advertisers` (
    `id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    `name` VARCHAR(100) NOT NULL,
    `contact_name` VARCHAR(50) NULL COMMENT '담당자 이름',
    `contact_phone` VARCHAR(20) NULL COMMENT '담당자 전화번호',
    `profile_user_id` BIGINT UNSIGNED NOT NULL COMMENT '광고주 SNS 계정, 전환 대상',
    `status` VARCHAR(20) NOT NULL COMMENT 'active/suspended',
    `suspend_reason` VARCHAR(300) NULL COMMENT '정지 사유, 광고주에게 보인다',
    `created_by` BIGINT UNSIGNED NOT NULL,
    `created_at` DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    `updated_at` DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (`id`),
    KEY `idx_advertisers_1` (`status`),
    UNIQUE KEY `uk_advertisers_2` (`profile_user_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `ad_campaigns` (
    `id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    `advertiser_id` BIGINT UNSIGNED NOT NULL,
    `name` VARCHAR(100) NOT NULL,
    `objective` VARCHAR(20) NOT NULL COMMENT 'awareness/traffic/engagement',
    `bid_type` VARCHAR(20) NOT NULL COMMENT 'cpm/cpc',
    `bid_amount` INT NOT NULL COMMENT '가상 포인트, CPM은 1000회당',
    `daily_budget` INT NOT NULL,
    `total_budget` INT NOT NULL,
    `starts_at` DATETIME(3) NOT NULL,
    `ends_at` DATETIME(3) NOT NULL,
    `status` VARCHAR(20) NOT NULL COMMENT 'draft/review/active/paused/ended',
    `review_status` VARCHAR(20) NOT NULL DEFAULT 'draft' COMMENT 'draft/pending/approved/rejected',
    `submitted_at` DATETIME(3) NULL,
    `reviewed_by` BIGINT UNSIGNED NULL,
    `reviewed_at` DATETIME(3) NULL,
    `review_note` VARCHAR(300) NULL COMMENT '반려 사유, 광고주에게 보인다',
    `suspended_at` DATETIME(3) NULL COMMENT '강제 중단 시각, NULL이면 중단 아님',
    `suspended_by` BIGINT UNSIGNED NULL,
    `suspend_reason` VARCHAR(300) NULL,
    `created_by` BIGINT UNSIGNED NOT NULL,
    `created_at` DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    `updated_at` DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (`id`),
    KEY `idx_ad_campaigns_1` (`status`, `starts_at`, `ends_at`),
    KEY `idx_ad_campaigns_2` (`advertiser_id`),
    KEY `idx_ad_campaigns_3` (`review_status`, `submitted_at`),
    CONSTRAINT `ck_ad_campaigns_1` CHECK (`review_status` IN ('draft','pending','approved','rejected'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `ad_groups` (
    `id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    `campaign_id` BIGINT UNSIGNED NOT NULL,
    `name` VARCHAR(100) NULL COMMENT '그룹 이름',
    `placement` VARCHAR(20) NOT NULL COMMENT 'feed/search/tag',
    `frequency_cap_daily` TINYINT NOT NULL DEFAULT 3 COMMENT '기본 3',
    `use_interest` BOOLEAN NOT NULL COMMENT '관심 태그 타겟팅',
    `status` VARCHAR(20) NOT NULL COMMENT 'active/paused',
    `created_at` DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (`id`),
    KEY `idx_ad_groups_1` (`campaign_id`, `status`),
    KEY `idx_ad_groups_2` (`placement`, `status`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `ad_group_targets` (
    `id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    `ad_group_id` BIGINT UNSIGNED NOT NULL,
    `target_type` VARCHAR(20) NOT NULL COMMENT 'tag/keyword/segment',
    `target_ref` BIGINT UNSIGNED NULL COMMENT 'hashtag_id, keyword_id',
    `target_value` VARCHAR(100) NULL COMMENT 'segment 이름',
    PRIMARY KEY (`id`),
    KEY `idx_ad_group_targets_1` (`ad_group_id`),
    KEY `idx_ad_group_targets_2` (`target_type`, `target_ref`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `ad_creatives` (
    `id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    `ad_group_id` BIGINT UNSIGNED NOT NULL,
    `name` VARCHAR(100) NULL COMMENT '광고주가 붙이는 이름',
    `headline` VARCHAR(40) NOT NULL,
    `body` VARCHAR(200) NOT NULL,
    `media_id` BIGINT UNSIGNED NULL COMMENT 'NULL 가능',
    `landing_type` VARCHAR(20) NOT NULL COMMENT 'profile/post/url',
    `landing_post_id` BIGINT UNSIGNED NULL COMMENT 'post면 연결한 글, 나머지는 반응을 모으는 광고용 글(posts.status=ad)',
    `landing_url` VARCHAR(500) NULL COMMENT 'landing_type=url일 때, https만',
    `link_type` VARCHAR(20) NOT NULL DEFAULT 'site' COMMENT 'landing_type=url일 때, site/shop/recruit/event',
    `enabled` BOOLEAN NOT NULL DEFAULT 1 COMMENT '광고주가 켜고 끄는 값',
    `review_status` VARCHAR(20) NOT NULL DEFAULT 'pending' COMMENT 'draft/pending/approved/rejected/suspended',
    `reviewed_by` BIGINT UNSIGNED NULL,
    `review_note` VARCHAR(300) NULL,
    `reviewed_at` DATETIME(3) NULL,
    `version` INT NOT NULL DEFAULT 1,
    `created_at` DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    `updated_at` DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (`id`),
    KEY `idx_ad_creatives_1` (`ad_group_id`, `review_status`),
    CONSTRAINT `ck_ad_creatives_1` CHECK (`landing_url` IS NULL OR `landing_url` LIKE 'https://%'),
    CONSTRAINT `ck_ad_creatives_2` CHECK (`landing_type` <> 'url' OR `landing_url` IS NOT NULL),
    CONSTRAINT `ck_ad_creatives_3` CHECK (`link_type` IN ('site','shop','recruit','event'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `ad_daily_delivery` (
    `campaign_id` BIGINT UNSIGNED NOT NULL,
    `delivery_date` DATE NOT NULL COMMENT 'KST',
    `hour` TINYINT NOT NULL COMMENT '0-23, KST',
    `served` INT NOT NULL DEFAULT 0,
    `spend` INT NOT NULL DEFAULT 0 COMMENT '가상 포인트',
    `updated_at` DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (`campaign_id`, `delivery_date`, `hour`),
    CONSTRAINT ck_ad_daily_delivery_1 CHECK (`hour` BETWEEN 0 AND 23)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `ad_user_frequency` (
    `user_id` BIGINT UNSIGNED NOT NULL,
    `campaign_id` BIGINT UNSIGNED NOT NULL,
    `delivery_date` DATE NOT NULL,
    `served` SMALLINT NOT NULL DEFAULT 0,
    `last_counted_at` DATETIME(3) NULL COMMENT '마지막으로 served를 올린 시각',
    PRIMARY KEY (`user_id`, `campaign_id`, `delivery_date`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `ad_hidden_creatives` (
    `user_id` BIGINT UNSIGNED NOT NULL,
    `creative_id` BIGINT UNSIGNED NOT NULL,
    `created_at` DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (`user_id`, `creative_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `ad_clicks` (
    `impression_id` CHAR(36) NOT NULL COMMENT '노출 토큰의 번호',
    `campaign_id` BIGINT UNSIGNED NOT NULL,
    `creative_id` BIGINT UNSIGNED NOT NULL,
    `user_id` BIGINT UNSIGNED NULL COMMENT '비회원이면 NULL',
    `charged` INT NOT NULL COMMENT '예산에서 뺀 금액, 무효 클릭이면 0',
    `clicked_at` DATETIME(3) NOT NULL COMMENT '마지막으로 누른 시각',
    PRIMARY KEY (`impression_id`),
    KEY `idx_ad_clicks_1` (`user_id`, `creative_id`, `clicked_at`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `ad_interests` (
    `code` VARCHAR(40) NOT NULL COMMENT 'pets 등, API의 interest_id',
    `name` VARCHAR(50) NOT NULL COMMENT '화면에 보이는 이름',
    `is_active` BOOLEAN NOT NULL DEFAULT 1,
    `created_at` DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (`code`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `ad_interest_hashtags` (
    `interest_code` VARCHAR(40) NOT NULL,
    `hashtag_id` BIGINT UNSIGNED NOT NULL,
    PRIMARY KEY (`interest_code`, `hashtag_id`),
    KEY `idx_ad_interest_hashtags_1` (`hashtag_id`),
    CONSTRAINT `fk_ad_interest_hashtags_interest_code` FOREIGN KEY (`interest_code`) REFERENCES `ad_interests` (`code`),
    CONSTRAINT `fk_ad_interest_hashtags_hashtag_id` FOREIGN KEY (`hashtag_id`) REFERENCES `tmi`.`hashtags` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `ad_accounts` (
    `advertiser_id` BIGINT UNSIGNED NOT NULL,
    `balance` BIGINT NOT NULL DEFAULT 0 COMMENT '가상 원화, 원장 합계와 같아야 한다',
    `updated_at` DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (`advertiser_id`),
    CONSTRAINT `ck_ad_accounts_1` CHECK (`balance` >= 0),
    CONSTRAINT `fk_ad_accounts_advertiser_id` FOREIGN KEY (`advertiser_id`) REFERENCES `advertisers` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `ad_transactions` (
    `id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    `advertiser_id` BIGINT UNSIGNED NOT NULL,
    `type` VARCHAR(20) NOT NULL COMMENT 'virtual_credit/click_charge/click_reversal',
    `amount` BIGINT NOT NULL COMMENT '가상 원화, 지급·취소는 +, 과금은 -',
    `balance_after` BIGINT NOT NULL COMMENT '이 거래 뒤의 잔액',
    `campaign_id` BIGINT UNSIGNED NULL,
    `creative_id` BIGINT UNSIGNED NULL,
    `impression_id` CHAR(36) NULL COMMENT '과금만, ad_clicks.impression_id',
    `reverses_id` BIGINT UNSIGNED NULL COMMENT '취소만, 취소한 원거래',
    `idempotency_key` VARCHAR(64) NULL COMMENT '운영자 요청의 Idempotency-Key',
    `reason` VARCHAR(500) NULL,
    `created_by` BIGINT UNSIGNED NULL COMMENT '운영자, 클릭 과금이면 NULL',
    `created_at` DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (`id`),
    UNIQUE KEY `uk_ad_transactions_1` (`impression_id`),
    UNIQUE KEY `uk_ad_transactions_2` (`reverses_id`),
    UNIQUE KEY `uk_ad_transactions_3` (`advertiser_id`, `idempotency_key`),
    KEY `idx_ad_transactions_4` (`advertiser_id`, `created_at`),
    KEY `idx_ad_transactions_5` (`campaign_id`, `created_at`),
    CONSTRAINT `ck_ad_transactions_1` CHECK (
        (`type` = 'virtual_credit' AND `amount` > 0 AND `impression_id` IS NULL AND `reverses_id` IS NULL
            AND `created_by` IS NOT NULL AND `idempotency_key` IS NOT NULL)
        OR (`type` = 'click_charge' AND `amount` < 0 AND `impression_id` IS NOT NULL AND `reverses_id` IS NULL
            AND `campaign_id` IS NOT NULL AND `creative_id` IS NOT NULL)
        OR (`type` = 'click_reversal' AND `amount` > 0 AND `impression_id` IS NULL AND `reverses_id` IS NOT NULL
            AND `created_by` IS NOT NULL AND `idempotency_key` IS NOT NULL)
    ),
    CONSTRAINT `ck_ad_transactions_2` CHECK (`balance_after` >= 0),
    CONSTRAINT `fk_ad_transactions_advertiser_id` FOREIGN KEY (`advertiser_id`) REFERENCES `advertisers` (`id`),
    CONSTRAINT `fk_ad_transactions_campaign_id` FOREIGN KEY (`campaign_id`) REFERENCES `ad_campaigns` (`id`),
    CONSTRAINT `fk_ad_transactions_creative_id` FOREIGN KEY (`creative_id`) REFERENCES `ad_creatives` (`id`),
    CONSTRAINT `fk_ad_transactions_reverses_id` FOREIGN KEY (`reverses_id`) REFERENCES `ad_transactions` (`id`),
    CONSTRAINT `fk_ad_transactions_created_by` FOREIGN KEY (`created_by`) REFERENCES `tmi`.`users` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `ad_policies` (
    `id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    `cpc_amount` INT NOT NULL COMMENT '유효 클릭 한 번의 가상 단가(원)',
    `review_guide` TEXT NOT NULL COMMENT '심사 기준',
    `effective_from` DATETIME(3) NOT NULL COMMENT '적용 시작 시각',
    `created_by` BIGINT UNSIGNED NULL COMMENT '처음 넣는 기본 정책이면 NULL',
    `created_at` DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (`id`),
    UNIQUE KEY `uk_ad_policies_1` (`effective_from`),
    CONSTRAINT `ck_ad_policies_1` CHECK (`cpc_amount` > 0),
    CONSTRAINT `fk_ad_policies_created_by` FOREIGN KEY (`created_by`) REFERENCES `tmi`.`users` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 운영 및 집계 테이블
CREATE DATABASE tmi_admin CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
USE tmi_admin;

CREATE TABLE `detection_policies` (
    `id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    `rule_code` VARCHAR(20) NOT NULL COMMENT 'M02/M03/N01/N02/N03/N05/N07',
    `version` INT NOT NULL,
    `target` VARCHAR(20) NOT NULL COMMENT 'post/comment/user/search/report',
    `window_seconds` INT NOT NULL,
    `threshold` INT NOT NULL,
    `severity` VARCHAR(20) NOT NULL COMMENT 'low/medium/high/critical',
    `is_active` BOOLEAN NOT NULL,
    `config` JSON NOT NULL COMMENT '금칙어 목록 등',
    `created_by` BIGINT UNSIGNED NOT NULL,
    `created_at` DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (`id`),
    UNIQUE KEY `uk_detection_policies_1` (`rule_code`, `version`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 신고 기반 사건은 규칙별 근거와 임계값이 없을 수 있다.
CREATE TABLE `moderation_incidents` (
    `id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    `source` VARCHAR(20) NOT NULL DEFAULT 'report' COMMENT 'content_rule/anomaly_rule/report',
    `policy_id` BIGINT UNSIGNED NULL COMMENT 'NULL 신고만',
    `target_type` VARCHAR(20) NOT NULL COMMENT 'post/comment/user',
    `target_id` BIGINT UNSIGNED NOT NULL,
    `target_version` INT NULL,
    `severity` VARCHAR(20) NULL,
    `status` VARCHAR(20) NOT NULL DEFAULT 'open' COMMENT 'open/in_review/actioned/dismissed',
    `dedup_key` VARCHAR(191) NULL COMMENT '규칙 plus 대상 plus 창',
    `hit_count` INT NOT NULL DEFAULT 1,
    `observed_value` DECIMAL(24,10) NULL,
    `threshold_value` DECIMAL(24,10) NULL,
    `evidence` JSON NULL COMMENT '적중 규칙·근거',
    `assignee_id` BIGINT UNSIGNED NULL COMMENT 'NULL 가능',
    `first_event_at` DATETIME(3) NULL,
    `detected_at` DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    `resolved_at` DATETIME(3) NULL,
    PRIMARY KEY (`id`),
    UNIQUE KEY `uk_moderation_incidents_1` (`dedup_key`),
    KEY `idx_moderation_incidents_2` (`status`, `severity`, `detected_at`),
    KEY `idx_moderation_incidents_3` (`target_type`, `target_id`),
    KEY ix_incident_status (status, detected_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `moderation_actions` (
    `id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    `incident_id` BIGINT UNSIGNED NULL COMMENT 'NULL 가능',
    `action_type` VARCHAR(20) NOT NULL COMMENT 'warn/hide/restore/suspend/unsuspend/dismiss',
    `target_type` VARCHAR(20) NOT NULL,
    `target_id` BIGINT UNSIGNED NOT NULL,
    `reason` VARCHAR(500) NOT NULL,
    `expires_at` DATETIME(3) NULL COMMENT '정지만',
    `operator_id` BIGINT UNSIGNED NOT NULL,
    `idempotency_key` VARCHAR(36) NOT NULL,
    `reverts_action_id` BIGINT UNSIGNED NULL COMMENT '복원 대상',
    `created_at` DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (`id`),
    UNIQUE KEY `uk_moderation_actions_1` (`idempotency_key`),
    KEY `idx_moderation_actions_2` (`target_type`, `target_id`, `created_at`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 앱 계정에 INSERT, SELECT만 부여한다. 상태 값은 JSON 문자열을 포함한 유효한 JSON이어야 한다.
CREATE TABLE `admin_audit_logs` (
    `id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    `actor_id` BIGINT UNSIGNED NOT NULL,
    `action` VARCHAR(80) NOT NULL COMMENT 'action.apply/policy.update/role.change 등',
    `target_type` VARCHAR(20) NOT NULL,
    `target_id` BIGINT UNSIGNED NOT NULL,
    `before_state` JSON NOT NULL,
    `after_state` JSON NOT NULL,
    `reason` VARCHAR(500) NOT NULL,
    `request_id` VARCHAR(36) NOT NULL,
    `created_at` DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (`id`),
    KEY `idx_admin_audit_logs_1` (`created_at`),
    KEY `idx_admin_audit_logs_2` (`actor_id`, `created_at`),
    KEY `idx_admin_audit_logs_3` (`target_type`, `target_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `experiments` (
    `id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    `exp_key` VARCHAR(40) NOT NULL COMMENT '40, 해시 시드',
    `title` VARCHAR(100) NOT NULL,
    `hypothesis` VARCHAR(500) NOT NULL,
    `surface` VARCHAR(20) NOT NULL COMMENT 'feed/search/ad_creative/onboarding',
    `traffic_pct` TINYINT NOT NULL COMMENT '참여 비율 0-100',
    `status` VARCHAR(20) NOT NULL COMMENT 'draft/running/stopped/concluded',
    `started_at` DATETIME(3) NULL,
    `ended_at` DATETIME(3) NULL,
    `owner_id` BIGINT UNSIGNED NOT NULL,
    `created_at` DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (`id`),
    UNIQUE KEY `uk_experiments_1` (`exp_key`),
    KEY `idx_experiments_2` (`status`),
    CONSTRAINT ck_experiments_1 CHECK (traffic_pct BETWEEN 0 AND 100)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `experiment_variants` (
    `id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    `experiment_id` BIGINT UNSIGNED NOT NULL,
    `variant_key` VARCHAR(40) NOT NULL COMMENT 'control/treatment_a',
    `weight_pct` TINYINT NOT NULL COMMENT '합계 100',
    `config` JSON NOT NULL COMMENT '화면 플래그 값',
    PRIMARY KEY (`id`),
    UNIQUE KEY `uk_experiment_variants_1` (`experiment_id`, `variant_key`),
    CONSTRAINT ck_experiment_variants_1 CHECK (weight_pct BETWEEN 0 AND 100)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 지표 코드만 참조한다. (metric_key, version) 중 특정 버전으로 고정하지 않는다.
CREATE TABLE `experiment_metrics` (
    `experiment_id` BIGINT UNSIGNED NOT NULL,
    `metric_key` VARCHAR(64) NOT NULL COMMENT '지표 코드 참조, 버전 미지정',
    `role` VARCHAR(20) NOT NULL COMMENT 'primary/guardrail',
    `min_detectable_effect` DECIMAL(24,10) NULL,
    PRIMARY KEY (`experiment_id`, `metric_key`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `metric_definitions` (
    `metric_key` VARCHAR(64) NOT NULL COMMENT 'dau, ad_ctr 등',
    `version` INT NOT NULL,
    `title` VARCHAR(100) NOT NULL,
    `unit` VARCHAR(20) NOT NULL COMMENT 'users/count/pct/points',
    `definition_sql` TEXT NOT NULL,
    `owner_service` VARCHAR(64) NOT NULL COMMENT 'insight 등',
    `is_current` BOOLEAN NOT NULL,
    `created_at` DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (`metric_key`, `version`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `data_assets` (
    `asset_key` VARCHAR(191) NOT NULL COMMENT 'tmi.posts, mart.user_daily 등',
    `layer` VARCHAR(20) NOT NULL COMMENT 'db/raw/clean/mart/analytics',
    `owner_service` VARCHAR(20) NOT NULL COMMENT 'account/content/discovery/insight/ops',
    `pii_level` VARCHAR(20) NOT NULL COMMENT 'none/pseudonymous/identifiable',
    `retention_days` SMALLINT NULL,
    `access_roles` VARCHAR(255) NULL COMMENT 'operator,analyst 등',
    `description` VARCHAR(300) NOT NULL,
    `reviewed_at` DATETIME(3) NULL,
    PRIMARY KEY (`asset_key`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `activity_hourly` (
    `bucket_start` DATETIME(3) NOT NULL,
    `metric` VARCHAR(64) NOT NULL COMMENT 'dau/posts_created 등',
    `dimension` VARCHAR(64) NOT NULL COMMENT 'all/new/existing 등',
    `value` BIGINT UNSIGNED NOT NULL,
    `is_provisional` BOOLEAN NOT NULL,
    `computed_at` DATETIME(3) NOT NULL,
    PRIMARY KEY (`bucket_start`, `metric`, `dimension`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `search_hourly` (
    `bucket_start` DATETIME(3) NOT NULL,
    `keyword_id` BIGINT UNSIGNED NOT NULL,
    `searches` INT NOT NULL,
    `unique_searchers` INT NOT NULL,
    `zero_results` INT NOT NULL,
    `clicks` INT NOT NULL,
    `is_provisional` BOOLEAN NOT NULL,
    PRIMARY KEY (`bucket_start`, `keyword_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `search_rank_hourly` (
    `bucket_start` DATETIME(3) NOT NULL COMMENT 'UTC 정각',
    `keyword_id` BIGINT UNSIGNED NOT NULL COMMENT '논리 참조 tmi.search_keywords.id, 0은 처리 표지',
    `searches` BIGINT UNSIGNED NOT NULL COMMENT '분 단위 중복 제거 검색 수',
    `unique_searchers` BIGINT UNSIGNED NOT NULL COMMENT '시간별 고유 검색자',
    `computed_at` DATETIME(3) NOT NULL COMMENT 'UTC 계산 기준 시각',
    `is_provisional` BOOLEAN NOT NULL COMMENT '잠정 1, 확정 0',
    PRIMARY KEY (`bucket_start`, `keyword_id`),
    CONSTRAINT `ck_search_rank_counts` CHECK ((keyword_id = 0 AND unique_searchers = 0 AND searches = 0) OR (keyword_id > 0 AND unique_searchers >= 1 AND unique_searchers <= searches)),
    CONSTRAINT `ck_search_rank_provisional` CHECK (is_provisional IN (0, 1)),
    CONSTRAINT `ck_search_rank_hour` CHECK (MINUTE(bucket_start) = 0 AND SECOND(bucket_start) = 0 AND MICROSECOND(bucket_start) = 0)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `search_quality_hourly` (
    `bucket_start` DATETIME(3) NOT NULL COMMENT '검색을 시작한 시간의 UTC 정각',
    `keyword_id` BIGINT UNSIGNED NOT NULL COMMENT '논리 참조 tmi.search_keywords.id',
    `searches` BIGINT UNSIGNED NOT NULL COMMENT '정상 검색 수',
    `zero_results` BIGINT UNSIGNED NOT NULL COMMENT '최초 결과가 0건인 검색 수',
    `clicks` BIGINT UNSIGNED NOT NULL COMMENT '10분 내 유효 클릭 횟수',
    `clicked_searches` BIGINT UNSIGNED NOT NULL COMMENT '최초 결과가 있고 클릭한 검색 수',
    `reacted_searches` BIGINT UNSIGNED NOT NULL COMMENT '클릭한 검색 중 30분 내 같은 글에 반응한 검색 수',
    `is_provisional` BOOLEAN NOT NULL COMMENT '관찰 중인 검색이 있으면 1',
    `computed_at` DATETIME(3) NOT NULL COMMENT 'UTC 계산 시각',
    PRIMARY KEY (`bucket_start`, `keyword_id`),
    CONSTRAINT `ck_search_quality_key` CHECK (keyword_id > 0 AND searches > 0),
    CONSTRAINT `ck_search_quality_results` CHECK (zero_results + clicked_searches <= searches),
    CONSTRAINT `ck_search_quality_clicks` CHECK (reacted_searches <= clicked_searches AND clicked_searches <= clicks),
    CONSTRAINT `ck_search_quality_provisional` CHECK (is_provisional IN (0, 1))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `content_hourly` (
    `bucket_start` DATETIME(3) NOT NULL,
    `content_type` VARCHAR(20) NOT NULL COMMENT 'text/image/video',
    `posts_created` INT NOT NULL,
    `posts_deleted` INT NOT NULL,
    `posts_hidden` INT NOT NULL,
    `comments_created` INT NOT NULL,
    `likes_added` INT NOT NULL,
    `views` INT NOT NULL,
    PRIMARY KEY (`bucket_start`, `content_type`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `post_dwell_daily` (
    `stat_date` DATE NOT NULL COMMENT '한국 시간 날짜',
    `post_id` BIGINT UNSIGNED NOT NULL COMMENT '논리 참조 tmi.posts.id',
    `content_type` VARCHAR(20) NOT NULL COMMENT 'text/image/video',
    `exposures` INT NOT NULL COMMENT '피드에 보인 횟수',
    `viewers` INT NOT NULL COMMENT '피드에서 본 회원 수',
    `grade_skip` INT NOT NULL COMMENT '0.5초 미만',
    `grade_skim` INT NOT NULL COMMENT '0.5~2초',
    `grade_view` INT NOT NULL COMMENT '2~5초',
    `grade_interest` INT NOT NULL COMMENT '5~15초',
    `grade_high` INT NOT NULL COMMENT '15초 이상',
    `dwell_p50_ms` INT NULL COMMENT '피드 체류 시간 중앙값, 50번 미만이면 NULL',
    `expected_ms` INT NULL COMMENT '예상 소비 시간, 동영상은 NULL',
    `normalized_p50` DECIMAL(4,2) NULL COMMENT '체류 ÷ 예상의 중앙값, 최대 3',
    `detail_views` INT NOT NULL COMMENT '상세를 연 횟수',
    `detail_p50_ms` INT NULL COMMENT '상세 체류 시간 중앙값, 50번 미만이면 NULL',
    `video_plays` INT NOT NULL,
    `video_completed` INT NOT NULL COMMENT '95% 이상 본 재생',
    `video_watch_p50` DECIMAL(5,2) NULL COMMENT '본 구간 ÷ 길이(%)의 중앙값, 50번 미만이면 NULL',
    `computed_at` DATETIME(3) NOT NULL,
    PRIMARY KEY (`stat_date`, `post_id`),
    KEY `idx_post_dwell_daily_1` (`post_id`, `stat_date`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `post_surge_5m` (
    `window_end` DATETIME(3) NOT NULL COMMENT '5분 구간의 끝(UTC), 1분마다 한 구간',
    `post_id` BIGINT UNSIGNED NOT NULL COMMENT '논리 참조 tmi.posts.id',
    `exposures` INT NOT NULL COMMENT '피드에 보인 횟수',
    `viewers` INT NOT NULL COMMENT '피드에서 본 회원 수, 5명 미만은 저장 안 함',
    `interested` INT NOT NULL COMMENT '5초 이상 본 회원 수',
    `skipped` INT NOT NULL COMMENT '0.5초 미만으로 지나친 횟수',
    `usual` DECIMAL(10,2) NOT NULL COMMENT '직전 1시간의 5분당 평균 interested',
    `is_surge` BOOLEAN NOT NULL COMMENT '평소보다 급증',
    `computed_at` DATETIME(3) NOT NULL,
    PRIMARY KEY (`window_end`, `post_id`),
    KEY `idx_post_surge_5m_1` (`is_surge`, `window_end`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `user_interest_scores` (
    `user_id` BIGINT UNSIGNED NOT NULL COMMENT '논리 참조 tmi.users.id',
    `interest_type` VARCHAR(10) NOT NULL COMMENT 'tag/author/post',
    `interest_id` BIGINT UNSIGNED NOT NULL COMMENT '태그 번호, 글쓴이의 회원 번호, 글 번호',
    `impression_count` INT UNSIGNED NOT NULL COMMENT '홈 피드에서 본 수, 태그와 글쓴이는 3번 이상만',
    `interested_count` INT UNSIGNED NOT NULL COMMENT '관심을 보인 수',
    `score` DECIMAL(5,4) NOT NULL COMMENT '회원의 평소보다 관심 있으면 0보다 큼, -1~1',
    `computed_at` DATETIME(3) NOT NULL COMMENT 'UTC 계산 시각',
    PRIMARY KEY (`user_id`, `interest_type`, `interest_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `retention_cohort` (
    `cohort_date` DATE NOT NULL,
    `day_n` SMALLINT NOT NULL COMMENT '1/7/30',
    `cohort_size` INT NOT NULL,
    `retained` INT NOT NULL,
    `is_final` BOOLEAN NOT NULL,
    PRIMARY KEY (`cohort_date`, `day_n`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `incident_summary` (
    `bucket_start` DATETIME(3) NOT NULL,
    `rule_code` VARCHAR(20) NOT NULL,
    `severity` VARCHAR(20) NOT NULL,
    `new_incidents` INT NOT NULL,
    `raw_hits` INT NOT NULL,
    `confirmed` INT NOT NULL,
    `false_positive` INT NOT NULL,
    PRIMARY KEY (`bucket_start`, `rule_code`, `severity`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `aggregation_freshness` (
    `pipeline` VARCHAR(128) NOT NULL,
    `last_event_at` DATETIME(3) NULL,
    `computed_at` DATETIME(3) NOT NULL,
    `lag_seconds` INT NOT NULL,
    PRIMARY KEY (`pipeline`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `content_tag_hourly` (
    `bucket_start` DATETIME(3) NOT NULL COMMENT 'UTC 정각',
    `tag_id` BIGINT UNSIGNED NOT NULL COMMENT '논리 참조 tmi.hashtags.id, 0은 처리 표지',
    `posts` BIGINT UNSIGNED NOT NULL COMMENT '고유 게시글 수',
    `unique_authors` BIGINT UNSIGNED NOT NULL COMMENT '시간별 고유 작성자',
    `computed_at` DATETIME(3) NOT NULL COMMENT 'UTC 계산 기준 시각',
    `is_provisional` BOOLEAN NOT NULL COMMENT '잠정 1, 확정 0',
    PRIMARY KEY (`bucket_start`, `tag_id`),
    CONSTRAINT `ck_content_tag_counts` CHECK ((tag_id = 0 AND unique_authors = 0 AND posts = 0) OR (tag_id > 0 AND unique_authors >= 5 AND unique_authors <= posts)),
    CONSTRAINT `ck_content_tag_provisional` CHECK (is_provisional IN (0, 1)),
    CONSTRAINT `ck_content_tag_hour` CHECK (MINUTE(bucket_start) = 0 AND SECOND(bucket_start) = 0 AND MICROSECOND(bucket_start) = 0)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `trend_keywords_hourly` (
    `bucket_start` DATETIME(3) NOT NULL,
    `source` VARCHAR(20) NOT NULL COMMENT 'content/search',
    `term` VARCHAR(50) NOT NULL COMMENT '50, 정규화',
    `doc_count` INT NOT NULL,
    `unique_authors` INT NOT NULL COMMENT '5 미만은 저장 안 함',
    `growth_rate` DECIMAL(24,10) NULL,
    `tfidf_score` DECIMAL(24,10) NOT NULL,
    `is_provisional` BOOLEAN NOT NULL,
    PRIMARY KEY (`bucket_start`, `source`, `term`),
    CONSTRAINT ck_trend_keywords_hourly_1 CHECK (unique_authors >= 5)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `trend_topics` (
    `id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    `label` VARCHAR(50) NOT NULL,
    `period_start` DATE NOT NULL,
    `period` VARCHAR(20) NOT NULL COMMENT 'day/week',
    `keywords` JSON NOT NULL COMMENT '대표 키워드와 가중치',
    `score` DECIMAL(24,10) NOT NULL,
    `search_to_post_ratio` DECIMAL(24,10) NULL COMMENT '콘텐츠 갭',
    `review_status` VARCHAR(20) NOT NULL DEFAULT 'pending' COMMENT 'pending/approved/rejected/held',
    `reviewed_by` BIGINT UNSIGNED NULL COMMENT '업무 DB users.id',
    `reviewed_at` DATETIME(3) NULL,
    `computed_at` DATETIME(3) NOT NULL,
    PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `search_reformulations_daily` (
    `day` DATE NOT NULL COMMENT '검색 시작일 KST',
    `keyword_id` BIGINT UNSIGNED NOT NULL COMMENT '최초 검색어 tmi.search_keywords.id',
    `requery_keyword_id` BIGINT UNSIGNED NOT NULL COMMENT '다음 검색어 tmi.search_keywords.id',
    `unique_searchers` INT NOT NULL COMMENT '방향별 고유 검색자 5명 이상',
    `computed_at` DATETIME(3) NOT NULL COMMENT 'UTC 계산 시각',
    PRIMARY KEY (`day`, `keyword_id`, `requery_keyword_id`),
    CONSTRAINT `ck_search_reformulations_distinct` CHECK (keyword_id <> requery_keyword_id),
    CONSTRAINT `ck_search_reformulations_ids` CHECK (keyword_id > 0 AND requery_keyword_id > 0),
    CONSTRAINT `ck_search_reformulations_minimum` CHECK (unique_searchers >= 5)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `trend_cooccurrence_daily` (
    `day` DATE NOT NULL,
    `term_a` VARCHAR(50) NOT NULL,
    `term_b` VARCHAR(50) NOT NULL,
    `co_docs` INT NOT NULL,
    `pmi` DECIMAL(24,10) NOT NULL,
    PRIMARY KEY (`day`, `term_a`, `term_b`),
    CONSTRAINT ck_trend_cooccurrence_daily_1 CHECK (term_a < term_b)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

CREATE TABLE `ad_hourly` (
    `bucket_start` DATETIME(3) NOT NULL,
    `creative_id` BIGINT UNSIGNED NOT NULL,
    `campaign_id` BIGINT UNSIGNED NOT NULL,
    `served` INT NOT NULL DEFAULT 0,
    `viewable` INT NOT NULL,
    `clicks` INT NOT NULL,
    `invalid_clicks` INT NOT NULL,
    `conversions` INT NOT NULL,
    `reach` INT NOT NULL,
    `spend` INT NOT NULL DEFAULT 0,
    `is_provisional` BOOLEAN NOT NULL,
    PRIMARY KEY (`bucket_start`, `creative_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `ad_exposure_daily` (
    `stat_date` DATE NOT NULL COMMENT '한국 시간 날짜',
    `creative_id` BIGINT UNSIGNED NOT NULL COMMENT '논리 참조 tmi.ad_creatives.id',
    `nth` TINYINT NOT NULL COMMENT '같은 회원이 그날 몇 번째로 본 것인지, 5는 5번째 이상',
    `exposed` INT NOT NULL COMMENT '화면에 나타난 노출',
    `viewable` INT NOT NULL COMMENT '유효 노출',
    `dwell_hist` JSON NOT NULL COMMENT '보인 시간의 분포 {구간 시작(ms): 노출 수}',
    PRIMARY KEY (`stat_date`, `creative_id`, `nth`),
    KEY `idx_ad_exposure_daily_1` (`creative_id`, `stat_date`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `ad_reach_daily` (
    `stat_date` DATE NOT NULL COMMENT '한국 시간 날짜',
    `creative_id` BIGINT UNSIGNED NOT NULL COMMENT '논리 참조 tmi.ad_creatives.id',
    `user_id` BIGINT UNSIGNED NOT NULL COMMENT '논리 참조 tmi.users.id, 리포트에는 사람 수만 보여 준다',
    `viewable` INT NOT NULL COMMENT '이 회원의 유효 노출',
    PRIMARY KEY (`stat_date`, `creative_id`, `user_id`),
    KEY `idx_ad_reach_daily_1` (`user_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `experiment_results` (
    `exp_key` VARCHAR(40) NOT NULL,
    `variant_key` VARCHAR(40) NOT NULL,
    `metric_key` VARCHAR(64) NOT NULL,
    `as_of` DATE NOT NULL,
    `exposed_users` INT NOT NULL,
    `metric_value` DECIMAL(24,10) NOT NULL,
    `lift_pct` DECIMAL(24,10) NULL,
    `ci_low` DECIMAL(24,10) NULL,
    `ci_high` DECIMAL(24,10) NULL,
    `p_value` DECIMAL(24,10) NULL,
    `srm_flag` BOOLEAN NOT NULL,
    PRIMARY KEY (`exp_key`, `variant_key`, `metric_key`, `as_of`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `dq_checks` (
    `check_id` VARCHAR(80) NOT NULL COMMENT 'events_dup_rate 등',
    `dataset` VARCHAR(128) NOT NULL COMMENT 'clean.events 등',
    `rule` VARCHAR(20) NOT NULL COMMENT 'schema/not_null/unique/row_count_diff/freshness',
    `threshold` DECIMAL(24,10) NOT NULL,
    `severity` VARCHAR(20) NOT NULL COMMENT 'warning/critical',
    `affects_metrics` VARCHAR(500) NOT NULL COMMENT '관련 metric_key 목록',
    PRIMARY KEY (`check_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `dq_check_runs` (
    `id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    `check_id` VARCHAR(80) NOT NULL COMMENT '논리 참조 dq_checks.check_id',
    `partition_dt` DATE NOT NULL,
    `status` VARCHAR(20) NOT NULL COMMENT 'pass/fail/error',
    `observed` DECIMAL(24,10) NULL,
    `expected` DECIMAL(24,10) NULL,
    `run_at` DATETIME(3) NOT NULL,
    PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `pipeline_runs` (
    `id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    `job` VARCHAR(128) NOT NULL COMMENT 'mart_user_daily 등',
    `partition_dt` DATE NOT NULL,
    `is_backfill` BOOLEAN NOT NULL,
    `status` VARCHAR(20) NOT NULL COMMENT 'running/success/failed',
    `rows_written` BIGINT UNSIGNED NOT NULL,
    `started_at` DATETIME(3) NOT NULL,
    `ended_at` DATETIME(3) NULL,
    PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `external_trend_daily` (
    `day` DATE NOT NULL,
    `provider` VARCHAR(64) NOT NULL COMMENT 'naver_datalab 등',
    `term` VARCHAR(50) NOT NULL COMMENT '50, 정규화',
    `ratio` DECIMAL(24,10) NOT NULL COMMENT '기간 최댓값 100 기준 상대 지수',
    `fetched_at` DATETIME(3) NOT NULL,
    PRIMARY KEY (`day`, `provider`, `term`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `creator_weekly_publications` (
    `week_start` DATE NOT NULL,
    `publication_id` BIGINT UNSIGNED NOT NULL,
    `metric_version` VARCHAR(32) CHARACTER SET ascii NOT NULL,
    `is_final` BOOLEAN NOT NULL,
    `computed_at` DATETIME(3) NOT NULL,
    `published_at` DATETIME(3) NOT NULL,
    `row_count` BIGINT UNSIGNED NOT NULL,
    `source_fingerprint` CHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    `quality_warning` JSON NOT NULL,
    PRIMARY KEY (`week_start`),
    CONSTRAINT `ck_creator_publication_week` CHECK (WEEKDAY(week_start) = 0),
    CONSTRAINT `ck_creator_publication_id` CHECK (publication_id > 0),
    CONSTRAINT `ck_creator_publication_final` CHECK (is_final IN (0, 1)),
    CONSTRAINT `ck_creator_publication_fingerprint` CHECK (source_fingerprint REGEXP '^[0-9a-f]{64}$'),
    CONSTRAINT `ck_creator_publication_warning` CHECK (JSON_TYPE(quality_warning) = 'ARRAY')
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `creator_weekly` (
    `week_start` DATE NOT NULL,
    `author_id` BIGINT UNSIGNED NOT NULL,
    `post_count` BIGINT UNSIGNED NOT NULL,
    `hidden_post_count` BIGINT UNSIGNED NOT NULL,
    `received_exposure_count` BIGINT UNSIGNED NOT NULL,
    `received_view_count` BIGINT UNSIGNED NOT NULL,
    `viewer_count` BIGINT UNSIGNED NOT NULL,
    `received_like_count` BIGINT UNSIGNED NOT NULL,
    `received_bookmark_count` BIGINT UNSIGNED NOT NULL,
    `received_comment_count` BIGINT UNSIGNED NOT NULL,
    `received_follow_count` BIGINT UNSIGNED NOT NULL,
    `follower_count` BIGINT UNSIGNED NULL,
    `lost_follower_count` BIGINT UNSIGNED NULL,
    `follower_net` BIGINT NULL,
    `engagement_rate` DECIMAL(7,4) NULL,
    `engagement_change_ratio` DECIMAL(7,4) NULL,
    `engagement_up_streak_weeks` SMALLINT UNSIGNED NOT NULL,
    `active_week_count_8w` TINYINT UNSIGNED NOT NULL,
    `history_week_count` TINYINT UNSIGNED NOT NULL,
    `sanction_count` BIGINT UNSIGNED NULL,
    `is_suspended` BOOLEAN NULL,
    `is_virtual` BOOLEAN NULL,
    PRIMARY KEY (`week_start`, `author_id`),
    KEY `ix_creator_weekly_author` (`author_id`, `week_start`),
    KEY `ix_creator_weekly_consistency` (`week_start`, `active_week_count_8w` DESC, `engagement_up_streak_weeks` DESC, `author_id`),
    KEY `ix_creator_weekly_engagement` (`week_start`, `engagement_change_ratio` DESC, `author_id`),
    KEY `ix_creator_weekly_follower_net` (`week_start`, `follower_net` DESC, `author_id`),
    CONSTRAINT `fk_creator_weekly_publication` FOREIGN KEY (`week_start`)
        REFERENCES `creator_weekly_publications` (`week_start`) ON DELETE RESTRICT,
    CONSTRAINT `ck_creator_weekly_week` CHECK (WEEKDAY(week_start) = 0),
    CONSTRAINT `ck_creator_weekly_author` CHECK (author_id > 0),
    CONSTRAINT `ck_creator_weekly_net` CHECK (
        (lost_follower_count IS NULL AND follower_net IS NULL) OR
        (lost_follower_count IS NOT NULL AND follower_net IS NOT NULL
            AND follower_net = CAST(received_follow_count AS DECIMAL(21,0)) - lost_follower_count)
    ),
    CONSTRAINT `ck_creator_weekly_rates` CHECK (
        (engagement_rate IS NULL OR (engagement_rate >= 0 AND received_exposure_count >= 100)) AND
        (engagement_change_ratio IS NULL OR engagement_change_ratio >= 0)
    ),
    CONSTRAINT `ck_creator_weekly_history` CHECK (active_week_count_8w <= history_week_count AND history_week_count <= 8),
    CONSTRAINT `ck_creator_weekly_flags` CHECK (is_suspended IN (0, 1) AND is_virtual IN (0, 1))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `creator_reviews` (
    `id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    `author_id` BIGINT UNSIGNED NOT NULL,
    `reviewer_id` BIGINT UNSIGNED NOT NULL,
    `week_start` DATE NOT NULL,
    `decision` VARCHAR(8) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    `note` VARCHAR(500) NULL,
    `idempotency_key` VARCHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    `expected_review_id` BIGINT UNSIGNED NULL,
    `publication_id` BIGINT UNSIGNED NOT NULL,
    `metric_version` VARCHAR(32) CHARACTER SET ascii NOT NULL,
    `metric_computed_at` DATETIME(3) NOT NULL,
    `metric_snapshot` JSON NOT NULL,
    `created_at` DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (`id`),
    CONSTRAINT `uq_creator_reviews_idempotency` UNIQUE (`idempotency_key`),
    KEY `ix_creator_reviews_week_author` (`week_start`, `author_id`, `id`),
    KEY `ix_creator_reviews_week` (`week_start`, `id`),
    KEY `ix_creator_reviews_author` (`author_id`, `id`),
    KEY `ix_creator_reviews_created` (`created_at`, `id`),
    CONSTRAINT `ck_creator_reviews_week` CHECK (WEEKDAY(week_start) = 0),
    CONSTRAINT `ck_creator_reviews_ids` CHECK (
        author_id > 0 AND reviewer_id > 0 AND publication_id > 0
            AND (expected_review_id IS NULL OR expected_review_id > 0)
    ),
    CONSTRAINT `ck_creator_reviews_decision` CHECK (decision IN ('approved', 'held')),
    CONSTRAINT `ck_creator_reviews_note` CHECK (decision <> 'held' OR (note IS NOT NULL AND CHAR_LENGTH(TRIM(note)) > 0)),
    CONSTRAINT `ck_creator_reviews_key` CHECK (idempotency_key REGEXP '^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$')
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 모든 부모 테이블 생성 후 외래 키 연결

USE tmi;

ALTER TABLE `profiles`
    ADD CONSTRAINT `fk_profiles_user_id` FOREIGN KEY (`user_id`) REFERENCES `users` (`id`);
ALTER TABLE `profiles`
    ADD CONSTRAINT `fk_profiles_avatar_media_id` FOREIGN KEY (`avatar_media_id`) REFERENCES `media_assets` (`id`);
ALTER TABLE `business_profiles`
    ADD CONSTRAINT `fk_business_profiles_user_id` FOREIGN KEY (`user_id`) REFERENCES `users` (`id`);
ALTER TABLE `user_sessions`
    ADD CONSTRAINT `fk_user_sessions_user_id` FOREIGN KEY (`user_id`) REFERENCES `users` (`id`);
ALTER TABLE `terms_agreements`
    ADD CONSTRAINT `fk_terms_agreements_user_id` FOREIGN KEY (`user_id`) REFERENCES `users` (`id`);
ALTER TABLE `follows`
    ADD CONSTRAINT `fk_follows_follower_id` FOREIGN KEY (`follower_id`) REFERENCES `users` (`id`);
ALTER TABLE `follows`
    ADD CONSTRAINT `fk_follows_followee_id` FOREIGN KEY (`followee_id`) REFERENCES `users` (`id`);
ALTER TABLE `blocks`
    ADD CONSTRAINT `fk_blocks_blocker_id` FOREIGN KEY (`blocker_id`) REFERENCES `users` (`id`);
ALTER TABLE `blocks`
    ADD CONSTRAINT `fk_blocks_blocked_id` FOREIGN KEY (`blocked_id`) REFERENCES `users` (`id`);
ALTER TABLE `posts`
    ADD CONSTRAINT `fk_posts_author_id` FOREIGN KEY (`author_id`) REFERENCES `users` (`id`);
ALTER TABLE `comments`
    ADD CONSTRAINT `fk_comments_post_id` FOREIGN KEY (`post_id`) REFERENCES `posts` (`id`);
ALTER TABLE `comments`
    ADD CONSTRAINT `fk_comments_parent_id` FOREIGN KEY (`parent_id`) REFERENCES `comments` (`id`);
ALTER TABLE `comments`
    ADD CONSTRAINT `fk_comments_author_id` FOREIGN KEY (`author_id`) REFERENCES `users` (`id`);
ALTER TABLE `post_likes`
    ADD CONSTRAINT `fk_post_likes_post_id` FOREIGN KEY (`post_id`) REFERENCES `posts` (`id`);
ALTER TABLE `post_likes`
    ADD CONSTRAINT `fk_post_likes_user_id` FOREIGN KEY (`user_id`) REFERENCES `users` (`id`);
ALTER TABLE `post_hashtags`
    ADD CONSTRAINT `fk_post_hashtags_post_id` FOREIGN KEY (`post_id`) REFERENCES `posts` (`id`);
ALTER TABLE `post_hashtags`
    ADD CONSTRAINT `fk_post_hashtags_hashtag_id` FOREIGN KEY (`hashtag_id`) REFERENCES `hashtags` (`id`);
ALTER TABLE `media_assets`
    ADD CONSTRAINT `fk_media_assets_owner_id` FOREIGN KEY (`owner_id`) REFERENCES `users` (`id`);
ALTER TABLE `media_assets`
    ADD CONSTRAINT `fk_media_assets_post_id` FOREIGN KEY (`post_id`) REFERENCES `posts` (`id`);
ALTER TABLE `bookmarks`
    ADD CONSTRAINT `fk_bookmarks_user_id` FOREIGN KEY (`user_id`) REFERENCES `users` (`id`);
ALTER TABLE `bookmarks`
    ADD CONSTRAINT `fk_bookmarks_post_id` FOREIGN KEY (`post_id`) REFERENCES `posts` (`id`);
ALTER TABLE `reposts`
    ADD CONSTRAINT `fk_reposts_user_id` FOREIGN KEY (`user_id`) REFERENCES `users` (`id`);
ALTER TABLE `reposts`
    ADD CONSTRAINT `fk_reposts_post_id` FOREIGN KEY (`post_id`) REFERENCES `posts` (`id`);
ALTER TABLE `hidden_posts`
    ADD CONSTRAINT `fk_hidden_posts_user_id` FOREIGN KEY (`user_id`) REFERENCES `users` (`id`);
ALTER TABLE `hidden_posts`
    ADD CONSTRAINT `fk_hidden_posts_post_id` FOREIGN KEY (`post_id`) REFERENCES `posts` (`id`);
ALTER TABLE `search_keywords`
    ADD CONSTRAINT `fk_search_keywords_reviewed_by` FOREIGN KEY (`reviewed_by`) REFERENCES `users` (`id`);
ALTER TABLE `notifications`
    ADD CONSTRAINT `fk_notifications_recipient_id` FOREIGN KEY (`recipient_id`) REFERENCES `users` (`id`);
ALTER TABLE `notifications`
    ADD CONSTRAINT `fk_notifications_actor_id` FOREIGN KEY (`actor_id`) REFERENCES `users` (`id`);
ALTER TABLE `notification_settings`
    ADD CONSTRAINT `fk_notification_settings_user_id` FOREIGN KEY (`user_id`) REFERENCES `users` (`id`);
ALTER TABLE `chat_rooms`
    ADD CONSTRAINT `fk_chat_rooms_created_by` FOREIGN KEY (`created_by`) REFERENCES `users` (`id`);
ALTER TABLE `chat_room_members`
    ADD CONSTRAINT `fk_chat_room_members_room_id` FOREIGN KEY (`room_id`) REFERENCES `chat_rooms` (`id`);
ALTER TABLE `chat_room_members`
    ADD CONSTRAINT `fk_chat_room_members_user_id` FOREIGN KEY (`user_id`) REFERENCES `users` (`id`);
ALTER TABLE `chat_messages`
    ADD CONSTRAINT `fk_chat_messages_room_id` FOREIGN KEY (`room_id`) REFERENCES `chat_rooms` (`id`);
ALTER TABLE `chat_messages`
    ADD CONSTRAINT `fk_chat_messages_sender_id` FOREIGN KEY (`sender_id`) REFERENCES `users` (`id`);
ALTER TABLE `chat_messages`
    ADD CONSTRAINT `fk_chat_messages_reply_to_id` FOREIGN KEY (`reply_to_id`) REFERENCES `chat_messages` (`id`);
ALTER TABLE `reports`
    ADD CONSTRAINT `fk_reports_reporter_id` FOREIGN KEY (`reporter_id`) REFERENCES `users` (`id`);
ALTER TABLE `reports`
    ADD CONSTRAINT `fk_reports_incident_id` FOREIGN KEY (`incident_id`) REFERENCES `tmi_admin`.`moderation_incidents` (`id`);
ALTER TABLE `appeals`
    ADD CONSTRAINT `fk_appeals_action_id` FOREIGN KEY (`action_id`) REFERENCES `tmi_admin`.`moderation_actions` (`id`);
ALTER TABLE `appeals`
    ADD CONSTRAINT `fk_appeals_user_id` FOREIGN KEY (`user_id`) REFERENCES `users` (`id`);
ALTER TABLE `appeals`
    ADD CONSTRAINT `fk_appeals_reviewer_id` FOREIGN KEY (`reviewer_id`) REFERENCES `users` (`id`);

USE tmi_ads;

ALTER TABLE `advertisers`
    ADD CONSTRAINT `fk_advertisers_profile_user_id` FOREIGN KEY (`profile_user_id`) REFERENCES `tmi`.`users` (`id`);
ALTER TABLE `advertisers`
    ADD CONSTRAINT `fk_advertisers_created_by` FOREIGN KEY (`created_by`) REFERENCES `tmi`.`users` (`id`);
ALTER TABLE `ad_campaigns`
    ADD CONSTRAINT `fk_ad_campaigns_advertiser_id` FOREIGN KEY (`advertiser_id`) REFERENCES `advertisers` (`id`);
ALTER TABLE `ad_campaigns`
    ADD CONSTRAINT `fk_ad_campaigns_created_by` FOREIGN KEY (`created_by`) REFERENCES `tmi`.`users` (`id`);
ALTER TABLE `ad_groups`
    ADD CONSTRAINT `fk_ad_groups_campaign_id` FOREIGN KEY (`campaign_id`) REFERENCES `ad_campaigns` (`id`);
ALTER TABLE `ad_group_targets`
    ADD CONSTRAINT `fk_ad_group_targets_ad_group_id` FOREIGN KEY (`ad_group_id`) REFERENCES `ad_groups` (`id`);
ALTER TABLE `ad_creatives`
    ADD CONSTRAINT `fk_ad_creatives_ad_group_id` FOREIGN KEY (`ad_group_id`) REFERENCES `ad_groups` (`id`);
ALTER TABLE `ad_creatives`
    ADD CONSTRAINT `fk_ad_creatives_media_id` FOREIGN KEY (`media_id`) REFERENCES `tmi`.`media_assets` (`id`);
ALTER TABLE `ad_creatives`
    ADD CONSTRAINT `fk_ad_creatives_landing_post_id` FOREIGN KEY (`landing_post_id`) REFERENCES `tmi`.`posts` (`id`);
ALTER TABLE `ad_creatives`
    ADD CONSTRAINT `fk_ad_creatives_reviewed_by` FOREIGN KEY (`reviewed_by`) REFERENCES `tmi`.`users` (`id`);
ALTER TABLE `ad_daily_delivery`
    ADD CONSTRAINT `fk_ad_daily_delivery_campaign_id` FOREIGN KEY (`campaign_id`) REFERENCES `ad_campaigns` (`id`);
ALTER TABLE `ad_user_frequency`
    ADD CONSTRAINT `fk_ad_user_frequency_user_id` FOREIGN KEY (`user_id`) REFERENCES `tmi`.`users` (`id`);
ALTER TABLE `ad_user_frequency`
    ADD CONSTRAINT `fk_ad_user_frequency_campaign_id` FOREIGN KEY (`campaign_id`) REFERENCES `ad_campaigns` (`id`);
ALTER TABLE `ad_hidden_creatives`
    ADD CONSTRAINT `fk_ad_hidden_creatives_user_id` FOREIGN KEY (`user_id`) REFERENCES `tmi`.`users` (`id`);
ALTER TABLE `ad_hidden_creatives`
    ADD CONSTRAINT `fk_ad_hidden_creatives_creative_id` FOREIGN KEY (`creative_id`) REFERENCES `ad_creatives` (`id`);
ALTER TABLE `ad_clicks`
    ADD CONSTRAINT `fk_ad_clicks_campaign_id` FOREIGN KEY (`campaign_id`) REFERENCES `ad_campaigns` (`id`);
ALTER TABLE `ad_clicks`
    ADD CONSTRAINT `fk_ad_clicks_creative_id` FOREIGN KEY (`creative_id`) REFERENCES `ad_creatives` (`id`);
ALTER TABLE `ad_clicks`
    ADD CONSTRAINT `fk_ad_clicks_user_id` FOREIGN KEY (`user_id`) REFERENCES `tmi`.`users` (`id`);
ALTER TABLE `ad_campaigns`
    ADD CONSTRAINT `fk_ad_campaigns_reviewed_by` FOREIGN KEY (`reviewed_by`) REFERENCES `tmi`.`users` (`id`);
ALTER TABLE `ad_campaigns`
    ADD CONSTRAINT `fk_ad_campaigns_suspended_by` FOREIGN KEY (`suspended_by`) REFERENCES `tmi`.`users` (`id`);

USE tmi_admin;

ALTER TABLE `detection_policies`
    ADD CONSTRAINT `fk_detection_policies_created_by` FOREIGN KEY (`created_by`) REFERENCES `tmi`.`users` (`id`);
ALTER TABLE `moderation_incidents`
    ADD CONSTRAINT `fk_moderation_incidents_policy_id` FOREIGN KEY (`policy_id`) REFERENCES `detection_policies` (`id`);
ALTER TABLE `moderation_incidents`
    ADD CONSTRAINT `fk_moderation_incidents_assignee_id` FOREIGN KEY (`assignee_id`) REFERENCES `tmi`.`users` (`id`);
ALTER TABLE `moderation_actions`
    ADD CONSTRAINT `fk_moderation_actions_incident_id` FOREIGN KEY (`incident_id`) REFERENCES `moderation_incidents` (`id`);
ALTER TABLE `moderation_actions`
    ADD CONSTRAINT `fk_moderation_actions_operator_id` FOREIGN KEY (`operator_id`) REFERENCES `tmi`.`users` (`id`);
ALTER TABLE `moderation_actions`
    ADD CONSTRAINT `fk_moderation_actions_reverts_action_id` FOREIGN KEY (`reverts_action_id`) REFERENCES `moderation_actions` (`id`);
ALTER TABLE `admin_audit_logs`
    ADD CONSTRAINT `fk_admin_audit_logs_actor_id` FOREIGN KEY (`actor_id`) REFERENCES `tmi`.`users` (`id`);
ALTER TABLE `experiments`
    ADD CONSTRAINT `fk_experiments_owner_id` FOREIGN KEY (`owner_id`) REFERENCES `tmi`.`users` (`id`);
ALTER TABLE `experiment_variants`
    ADD CONSTRAINT `fk_experiment_variants_experiment_id` FOREIGN KEY (`experiment_id`) REFERENCES `experiments` (`id`);
ALTER TABLE `experiment_metrics`
    ADD CONSTRAINT `fk_experiment_metrics_experiment_id` FOREIGN KEY (`experiment_id`) REFERENCES `experiments` (`id`);
ALTER TABLE `experiment_metrics`
    ADD CONSTRAINT `fk_experiment_metrics_metric_key` FOREIGN KEY (`metric_key`) REFERENCES `metric_definitions` (`metric_key`);

-- 100원은 명세서의 예시 단가다. 적용 전에 팀이 정한다.
INSERT INTO `tmi_ads`.`ad_policies` (`cpc_amount`, `review_guide`, `effective_from`)
VALUES (100, '허위·과장 문구, 민감정보 타겟, 안전하지 않은 링크를 승인하지 않는다.', CURRENT_TIMESTAMP(3));

-- 자산 등록. 이전 설치본과 광고 P0 마이그레이션의 개인정보 분류를 유지한다.
-- reviewed_at, retention_days, access_roles는 담당자 검토 전까지 NULL로 둔다.
INSERT INTO tmi_admin.data_assets (asset_key, layer, owner_service, pii_level, description) VALUES
    ('tmi.users', 'db', 'account', 'identifiable', 'ERD v0.2 · users'),
    ('tmi.profiles', 'db', 'account', 'identifiable', 'ERD v0.2 · profiles'),
    ('tmi.business_profiles', 'db', 'account', 'identifiable', 'ERD v0.2 · business_profiles'),
    ('tmi.user_sessions', 'db', 'account', 'identifiable', 'ERD v0.2 · user_sessions'),
    ('tmi.terms_agreements', 'db', 'account', 'identifiable', 'ERD v0.2 · terms_agreements'),
    ('tmi.follows', 'db', 'account', 'identifiable', 'ERD v0.2 · follows'),
    ('tmi.blocks', 'db', 'account', 'identifiable', 'ERD v0.2 · blocks'),
    ('tmi.posts', 'db', 'content', 'identifiable', 'ERD v0.2 · posts'),
    ('tmi.comments', 'db', 'content', 'identifiable', 'ERD v0.2 · comments'),
    ('tmi.post_likes', 'db', 'content', 'identifiable', 'ERD v0.2 · post_likes'),
    ('tmi.hashtags', 'db', 'content', 'identifiable', 'ERD v0.2 · hashtags'),
    ('tmi.post_hashtags', 'db', 'content', 'identifiable', 'ERD v0.2 · post_hashtags'),
    ('tmi.media_assets', 'db', 'content', 'identifiable', 'ERD v0.2 · media_assets'),
    ('tmi.bookmarks', 'db', 'content', 'identifiable', 'ERD v0.2 · bookmarks'),
    ('tmi.reposts', 'db', 'content', 'identifiable', '리포스트한 글'),
    ('tmi.hidden_posts', 'db', 'content', 'identifiable', '관심 없음을 누른 글'),
    ('tmi.search_keywords', 'db', 'discovery', 'identifiable', 'ERD v0.2 · search_keywords'),
    ('tmi.notifications', 'db', 'discovery', 'identifiable', 'ERD v0.2 · notifications'),
    ('tmi.notification_settings', 'db', 'discovery', 'identifiable', 'ERD v0.2 · notification_settings'),
    ('tmi.chat_rooms', 'db', 'discovery', 'identifiable', 'ERD v0.2 · chat_rooms'),
    ('tmi.chat_room_members', 'db', 'discovery', 'identifiable', 'ERD v0.2 · chat_room_members'),
    ('tmi.chat_messages', 'db', 'discovery', 'identifiable', 'ERD v0.2 · chat_messages'),
    ('tmi.chat_message_reactions', 'db', 'discovery', 'identifiable', '채팅 메시지 공감'),
    ('tmi.reports', 'db', 'ops', 'identifiable', 'ERD v0.2 · reports'),
    ('tmi_admin.detection_policies', 'db', 'ops', 'identifiable', 'ERD v0.2 · detection_policies'),
    ('tmi_admin.moderation_incidents', 'db', 'ops', 'identifiable', 'ERD v0.2 · moderation_incidents'),
    ('tmi_admin.moderation_actions', 'db', 'ops', 'identifiable', 'ERD v0.2 · moderation_actions'),
    ('tmi.appeals', 'db', 'ops', 'identifiable', 'ERD v0.2 · appeals'),
    ('tmi_admin.admin_audit_logs', 'db', 'ops', 'identifiable', 'ERD v0.2 · admin_audit_logs'),
    ('tmi.event_outbox', 'db', 'insight', 'identifiable', 'ERD v0.2 · event_outbox'),
    ('tmi_admin.activity_hourly', 'analytics', 'insight', 'identifiable', 'ERD v0.2 · activity_hourly'),
    ('tmi_admin.search_hourly', 'analytics', 'insight', 'identifiable', 'ERD v0.2 · search_hourly'),
    ('tmi_admin.search_rank_hourly', 'analytics', 'insight', 'identifiable', '시간별 분 단위 중복 제거 검색 순위'),
    ('tmi_admin.search_quality_hourly', 'analytics', 'insight', 'identifiable', '검색 시작 시간과 검색어별 품질 집계'),
    ('tmi_admin.content_hourly', 'analytics', 'insight', 'identifiable', 'ERD v0.2 · content_hourly'),
    ('tmi_admin.post_dwell_daily', 'analytics', 'insight', 'identifiable', '게시물별 하루 체류 시간'),
    ('tmi_admin.post_surge_5m', 'analytics', 'insight', 'identifiable', '최근 5분 관심 급증 게시물'),
    ('tmi_admin.user_interest_scores', 'analytics', 'insight', 'identifiable', '회원의 지금 관심 태그와 글쓴이, 최근 본 글'),
    ('tmi_admin.retention_cohort', 'analytics', 'insight', 'identifiable', 'ERD v0.2 · retention_cohort'),
    ('tmi_admin.incident_summary', 'analytics', 'insight', 'identifiable', 'ERD v0.2 · incident_summary'),
    ('tmi_admin.aggregation_freshness', 'analytics', 'insight', 'identifiable', 'ERD v0.2 · aggregation_freshness'),
    ('tmi_ads.advertisers', 'db', 'insight', 'identifiable', 'ERD v0.2 · advertisers'),
    ('tmi_ads.ad_campaigns', 'db', 'insight', 'identifiable', 'ERD v0.2 · ad_campaigns'),
    ('tmi_ads.ad_groups', 'db', 'insight', 'identifiable', 'ERD v0.2 · ad_groups'),
    ('tmi_ads.ad_group_targets', 'db', 'insight', 'identifiable', 'ERD v0.2 · ad_group_targets'),
    ('tmi_ads.ad_creatives', 'db', 'insight', 'identifiable', 'ERD v0.2 · ad_creatives'),
    ('tmi_ads.ad_daily_delivery', 'db', 'insight', 'identifiable', 'ERD v0.2 · ad_daily_delivery'),
    ('tmi_ads.ad_user_frequency', 'db', 'insight', 'identifiable', 'ERD v0.2 · ad_user_frequency'),
    ('tmi_ads.ad_hidden_creatives', 'db', 'insight', 'identifiable', 'ERD v0.2 · ad_hidden_creatives'),
    ('tmi_ads.ad_clicks', 'db', 'insight', 'identifiable', 'CPC 광고를 누른 기록'),
    ('tmi_admin.experiments', 'db', 'insight', 'identifiable', 'ERD v0.2 · experiments'),
    ('tmi_admin.experiment_variants', 'db', 'insight', 'identifiable', 'ERD v0.2 · experiment_variants'),
    ('tmi_admin.experiment_metrics', 'db', 'insight', 'identifiable', 'ERD v0.2 · experiment_metrics'),
    ('tmi_admin.metric_definitions', 'db', 'insight', 'identifiable', 'ERD v0.2 · metric_definitions'),
    ('tmi_admin.content_tag_hourly', 'analytics', 'insight', 'identifiable', '시간별 공개 태그 게시글과 고유 작성자'),
    ('tmi_admin.trend_keywords_hourly', 'analytics', 'insight', 'identifiable', 'ERD v0.2 · trend_keywords_hourly'),
    ('tmi_admin.trend_topics', 'analytics', 'insight', 'identifiable', 'ERD v0.2 · trend_topics'),
    ('tmi_admin.search_reformulations_daily', 'analytics', 'insight', 'identifiable', '한국 날짜별 5분 내 재검색 방향과 고유 검색자'),
    ('tmi_admin.trend_cooccurrence_daily', 'analytics', 'insight', 'identifiable', 'ERD v0.2 · trend_cooccurrence_daily'),
    ('tmi_admin.ad_hourly', 'analytics', 'insight', 'identifiable', 'ERD v0.2 · ad_hourly'),
    ('tmi_admin.ad_exposure_daily', 'analytics', 'insight', 'identifiable', '광고 소재별 하루 노출과 보인 시간'),
    ('tmi_admin.ad_reach_daily', 'analytics', 'insight', 'identifiable', '광고를 본 회원'),
    ('tmi_admin.experiment_results', 'analytics', 'insight', 'identifiable', 'ERD v0.2 · experiment_results'),
    ('tmi_admin.dq_checks', 'analytics', 'insight', 'identifiable', 'ERD v0.2 · dq_checks'),
    ('tmi_admin.dq_check_runs', 'analytics', 'insight', 'identifiable', 'ERD v0.2 · dq_check_runs'),
    ('tmi_admin.pipeline_runs', 'analytics', 'insight', 'identifiable', 'ERD v0.2 · pipeline_runs'),
    ('tmi_admin.external_trend_daily', 'analytics', 'insight', 'identifiable', 'ERD v0.2 · external_trend_daily'),
    ('tmi_admin.data_assets', 'db', 'insight', 'identifiable', 'ERD v0.2 · data_assets'),
    ('tmi_ads.ad_interests', 'db', 'insight', 'none', '광고 관심사 목록'),
    ('tmi_ads.ad_interest_hashtags', 'db', 'insight', 'none', '광고 관심사에 속한 해시태그'),
    ('tmi_ads.ad_accounts', 'db', 'insight', 'identifiable', '광고주 가상 잔액'),
    ('tmi_ads.ad_transactions', 'db', 'insight', 'identifiable', '가상 광고비 원장'),
    ('tmi_ads.ad_policies', 'db', 'insight', 'none', '광고 단가와 심사 정책');

INSERT INTO tmi_admin.data_assets
    (asset_key, layer, owner_service, pii_level, retention_days, access_roles, description)
VALUES
    ('tmi_admin.creator_weekly', 'analytics', 'insight', 'pseudonymous', 365, 'admin,operator,analyst', '작성자 주간 지표. 작성자 ID는 회원의 논리 참조'),
    ('tmi_admin.creator_reviews', 'analytics', 'ops', 'identifiable', 730, 'admin,operator', '심사 이력과 근거. 분석가는 API에서 메모·심사자 제거 후 조회'),
    ('tmi_admin.creator_weekly_publications', 'analytics', 'insight', 'none', 365, 'admin,operator,analyst', '주별 게시 상태와 품질 검증 정보');

INSERT INTO tmi_admin.metric_definitions
    (metric_key, version, title, unit, definition_sql, owner_service, is_current)
VALUES
    ('creator_engagement_rate', 1, '작성자 주간 반응률', 'ratio', 'CASE WHEN received_exposure_count >= 100 THEN (received_like_count + received_bookmark_count + received_comment_count) / received_exposure_count END', 'insight', 1),
    ('creator_engagement_change_ratio', 1, '직전 4주 대비 반응률 변화 배수', 'ratio', 'CASE WHEN baseline_weeks = 4 AND baseline_exposures >= 100 AND received_exposure_count >= 100 AND current_reactions > 0 THEN (current_reactions / received_exposure_count) / NULLIF(baseline_reactions / baseline_exposures, 0) END', 'insight', 1),
    ('creator_active_weeks_8w', 1, '최근 8주 중 글을 쓴 주 수', 'weeks', 'COUNT(CASE WHEN post_count > 0 THEN 1 END) /* 최근 8개 달력 주 */', 'insight', 1),
    ('creator_follower_net', 1, '주간 팔로워 순증', 'count', 'CAST(received_follow_count AS SIGNED) - lost_follower_count', 'insight', 1);

INSERT INTO tmi_admin.dq_checks (check_id, dataset, rule, threshold, severity, affects_metrics)
VALUES
    ('DQ-CR01', 'mart.fact_creator_week', 'unique', 0, 'critical', 'creator_growth'),
    ('DQ-CR02', 'mart.fact_creator_week', 'row_count_diff', 0, 'critical', 'creator_growth'),
    ('DQ-CR03', 'mart.fact_creator_week', 'reference', 0.01, 'warning', 'creator_growth'),
    ('DQ-CR04', 'mart.fact_creator_week', 'consistency', 0, 'warning', 'creator_growth');
