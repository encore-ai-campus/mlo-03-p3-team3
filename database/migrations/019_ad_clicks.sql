-- CPC 광고의 클릭 비용을 한 번만 차감하려고 누른 기록을 둔다(#286).
-- 광고를 켜기 전에 적용한다. 적용하지 않으면 차감만 되지 않고 이벤트 수집은 그대로 동작한다.
USE `tmi`;

CREATE TABLE IF NOT EXISTS `ad_clicks` (
    `impression_id` CHAR(36) NOT NULL COMMENT '노출 토큰의 번호',
    `campaign_id` BIGINT UNSIGNED NOT NULL,
    `creative_id` BIGINT UNSIGNED NOT NULL,
    `user_id` BIGINT UNSIGNED NULL COMMENT '비회원이면 NULL',
    `charged` INT NOT NULL COMMENT '예산에서 뺀 금액, 무효 클릭이면 0',
    `clicked_at` DATETIME(3) NOT NULL COMMENT '마지막으로 누른 시각',
    PRIMARY KEY (`impression_id`),
    KEY `idx_ad_clicks_1` (`user_id`, `creative_id`, `clicked_at`),
    CONSTRAINT `fk_ad_clicks_campaign_id` FOREIGN KEY (`campaign_id`) REFERENCES `ad_campaigns` (`id`),
    CONSTRAINT `fk_ad_clicks_creative_id` FOREIGN KEY (`creative_id`) REFERENCES `ad_creatives` (`id`),
    CONSTRAINT `fk_ad_clicks_user_id` FOREIGN KEY (`user_id`) REFERENCES `users` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

INSERT INTO `data_assets` (`asset_key`, `layer`, `owner_service`, `pii_level`, `description`)
VALUES ('tmi.ad_clicks', 'db', 'insight', 'identifiable', 'CPC 광고를 누른 기록')
ON DUPLICATE KEY UPDATE `asset_key` = VALUES(`asset_key`);
