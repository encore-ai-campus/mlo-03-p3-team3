-- 관심 없음 API 배포 전에 적용한다. 새 백엔드는 추천 피드를 읽을 때마다 이 표를 조회한다.
-- 이미 있는 표와 행은 변경하지 않는다.
USE `tmi`;

CREATE TABLE IF NOT EXISTS `hidden_posts` (
    `user_id` BIGINT UNSIGNED NOT NULL,
    `post_id` BIGINT UNSIGNED NOT NULL,
    `created_at` DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (`user_id`, `post_id`),
    KEY `idx_hidden_posts_post_id` (`post_id`),
    CONSTRAINT `fk_hidden_posts_user_id` FOREIGN KEY (`user_id`) REFERENCES `users` (`id`),
    CONSTRAINT `fk_hidden_posts_post_id` FOREIGN KEY (`post_id`) REFERENCES `posts` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

INSERT INTO `tmi_admin`.`data_assets` (asset_key, layer, owner_service, pii_level, description)
VALUES ('tmi.hidden_posts', 'db', 'content', 'identifiable', '관심 없음을 누른 글')
ON DUPLICATE KEY UPDATE asset_key = VALUES(asset_key);
