-- 광고 P0(#221): 광고주 정지 사유, 캠페인 심사, 외부 링크, 관심사, 가상 잔액과 과금 원장.
-- 컬럼과 표를 추가만 한다. 새 백엔드를 배포하기 전에 적용한다.
-- P0: 광고주 정보, 직접 광고 만들기, 캠페인 심사, 가상 과금
ALTER TABLE `tmi`.`advertisers`
    ADD COLUMN `contact_name` VARCHAR(50) NULL COMMENT '담당자 이름' AFTER `name`,
    ADD COLUMN `contact_phone` VARCHAR(20) NULL COMMENT '담당자 전화번호' AFTER `contact_name`,
    ADD COLUMN `suspend_reason` VARCHAR(300) NULL COMMENT '정지 사유, 광고주에게 보인다' AFTER `status`;

ALTER TABLE `tmi`.`ad_campaigns`
    ADD COLUMN `review_status` VARCHAR(20) NOT NULL DEFAULT 'draft' COMMENT 'draft/pending/approved/rejected' AFTER `status`,
    ADD COLUMN `submitted_at` DATETIME(3) NULL AFTER `review_status`,
    ADD COLUMN `reviewed_by` BIGINT UNSIGNED NULL AFTER `submitted_at`,
    ADD COLUMN `reviewed_at` DATETIME(3) NULL AFTER `reviewed_by`,
    ADD COLUMN `review_note` VARCHAR(300) NULL COMMENT '반려 사유, 광고주에게 보인다' AFTER `reviewed_at`,
    ADD COLUMN `suspended_at` DATETIME(3) NULL COMMENT '강제 중단 시각, NULL이면 중단 아님' AFTER `review_note`,
    ADD COLUMN `suspended_by` BIGINT UNSIGNED NULL AFTER `suspended_at`,
    ADD COLUMN `suspend_reason` VARCHAR(300) NULL AFTER `suspended_by`,
    ADD KEY `idx_ad_campaigns_3` (`review_status`, `submitted_at`),
    ADD CONSTRAINT `ck_ad_campaigns_1` CHECK (`review_status` IN ('draft','pending','approved','rejected')),
    ADD CONSTRAINT `fk_ad_campaigns_reviewed_by` FOREIGN KEY (`reviewed_by`) REFERENCES `tmi`.`users` (`id`),
    ADD CONSTRAINT `fk_ad_campaigns_suspended_by` FOREIGN KEY (`suspended_by`) REFERENCES `tmi`.`users` (`id`);

-- 이미 시작했던 캠페인은 승인된 것으로 본다. 시작 전 캠페인은 draft로 남는다.
UPDATE `tmi`.`ad_campaigns` SET `review_status` = 'approved'
WHERE `status` IN ('active', 'paused', 'ended') AND `review_status` = 'draft';

ALTER TABLE `tmi`.`ad_groups`
    ADD COLUMN `name` VARCHAR(100) NULL COMMENT '그룹 이름' AFTER `campaign_id`;

ALTER TABLE `tmi`.`ad_creatives`
    MODIFY COLUMN `landing_type` VARCHAR(20) NOT NULL COMMENT 'profile/post/url',
    MODIFY COLUMN `review_status` VARCHAR(20) NOT NULL DEFAULT 'pending' COMMENT 'draft/pending/approved/rejected/suspended',
    ADD COLUMN `name` VARCHAR(100) NULL COMMENT '광고주가 붙이는 이름' AFTER `ad_group_id`,
    ADD COLUMN `landing_url` VARCHAR(500) NULL COMMENT 'landing_type=url일 때, https만' AFTER `landing_post_id`,
    ADD COLUMN `enabled` BOOLEAN NOT NULL DEFAULT 1 COMMENT '광고주가 켜고 끄는 값' AFTER `landing_url`,
    ADD CONSTRAINT `ck_ad_creatives_1` CHECK (`landing_url` IS NULL OR `landing_url` LIKE 'https://%'),
    ADD CONSTRAINT `ck_ad_creatives_2` CHECK (`landing_type` <> 'url' OR `landing_url` IS NOT NULL);

CREATE TABLE `tmi`.`ad_interests` (
    `code` VARCHAR(40) NOT NULL COMMENT 'pets 등, API의 interest_id',
    `name` VARCHAR(50) NOT NULL COMMENT '화면에 보이는 이름',
    `is_active` BOOLEAN NOT NULL DEFAULT 1,
    `created_at` DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (`code`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `tmi`.`ad_interest_hashtags` (
    `interest_code` VARCHAR(40) NOT NULL,
    `hashtag_id` BIGINT UNSIGNED NOT NULL,
    PRIMARY KEY (`interest_code`, `hashtag_id`),
    KEY `idx_ad_interest_hashtags_1` (`hashtag_id`),
    CONSTRAINT `fk_ad_interest_hashtags_interest_code` FOREIGN KEY (`interest_code`) REFERENCES `tmi`.`ad_interests` (`code`),
    CONSTRAINT `fk_ad_interest_hashtags_hashtag_id` FOREIGN KEY (`hashtag_id`) REFERENCES `tmi`.`hashtags` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `tmi`.`ad_accounts` (
    `advertiser_id` BIGINT UNSIGNED NOT NULL,
    `balance` BIGINT NOT NULL DEFAULT 0 COMMENT '가상 원화, 원장 합계와 같아야 한다',
    `updated_at` DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (`advertiser_id`),
    CONSTRAINT `ck_ad_accounts_1` CHECK (`balance` >= 0),
    CONSTRAINT `fk_ad_accounts_advertiser_id` FOREIGN KEY (`advertiser_id`) REFERENCES `tmi`.`advertisers` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

INSERT INTO `tmi`.`ad_accounts` (`advertiser_id`) SELECT `id` FROM `tmi`.`advertisers`;

CREATE TABLE `tmi`.`ad_transactions` (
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
    CONSTRAINT `fk_ad_transactions_advertiser_id` FOREIGN KEY (`advertiser_id`) REFERENCES `tmi`.`advertisers` (`id`),
    CONSTRAINT `fk_ad_transactions_campaign_id` FOREIGN KEY (`campaign_id`) REFERENCES `tmi`.`ad_campaigns` (`id`),
    CONSTRAINT `fk_ad_transactions_creative_id` FOREIGN KEY (`creative_id`) REFERENCES `tmi`.`ad_creatives` (`id`),
    CONSTRAINT `fk_ad_transactions_reverses_id` FOREIGN KEY (`reverses_id`) REFERENCES `tmi`.`ad_transactions` (`id`),
    CONSTRAINT `fk_ad_transactions_created_by` FOREIGN KEY (`created_by`) REFERENCES `tmi`.`users` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `tmi`.`ad_policies` (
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

-- 100원은 명세서의 예시 단가다. 적용 전에 팀이 정한다.
INSERT INTO `tmi`.`ad_policies` (`cpc_amount`, `review_guide`, `effective_from`)
VALUES (100, '허위·과장 문구, 민감정보 타겟, 안전하지 않은 링크를 승인하지 않는다.', CURRENT_TIMESTAMP(3));

INSERT INTO `tmi`.`data_assets` (`asset_key`, `layer`, `owner_service`, `pii_level`, `description`)
VALUES
    ('tmi.ad_interests', 'db', 'insight', 'none', '광고 관심사 목록'),
    ('tmi.ad_interest_hashtags', 'db', 'insight', 'none', '광고 관심사에 속한 해시태그'),
    ('tmi.ad_accounts', 'db', 'insight', 'identifiable', '광고주 가상 잔액'),
    ('tmi.ad_transactions', 'db', 'insight', 'identifiable', '가상 광고비 원장'),
    ('tmi.ad_policies', 'db', 'insight', 'none', '광고 단가와 심사 정책');
