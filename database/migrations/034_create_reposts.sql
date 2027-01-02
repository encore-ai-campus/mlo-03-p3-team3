-- 리포스트 API 배포 전에 적용한다(#729). 새 백엔드는 글을 보여 줄 때마다 이 표를 조회한다.
-- 새 표만 추가하므로 이전 앱은 그대로 쓴다.
SET NAMES utf8mb4;
USE `tmi`;

CREATE TABLE IF NOT EXISTS `reposts` (
    `user_id` BIGINT UNSIGNED NOT NULL,
    `post_id` BIGINT UNSIGNED NOT NULL,
    `created_at` DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (`user_id`, `post_id`),
    KEY `idx_reposts_user_created` (`user_id`, `created_at`),
    KEY `idx_reposts_post_id` (`post_id`),
    CONSTRAINT `fk_reposts_user_id` FOREIGN KEY (`user_id`) REFERENCES `users` (`id`),
    CONSTRAINT `fk_reposts_post_id` FOREIGN KEY (`post_id`) REFERENCES `posts` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

INSERT INTO `tmi_admin`.`data_assets` (asset_key, layer, owner_service, pii_level, description)
VALUES ('tmi.reposts', 'db', 'content', 'identifiable', '리포스트한 글')
ON DUPLICATE KEY UPDATE asset_key = VALUES(asset_key);
