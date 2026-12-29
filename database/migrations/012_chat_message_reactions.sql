-- 공감 API 배포 전에 적용한다. 이미 있는 메시지·회원 행은 변경하지 않는다.
USE `tmi`;

CREATE TABLE IF NOT EXISTS `chat_message_reactions` (
    `message_id` BIGINT UNSIGNED NOT NULL,
    `user_id` BIGINT UNSIGNED NOT NULL,
    `reaction` VARCHAR(12) NOT NULL,
    PRIMARY KEY (`message_id`, `user_id`),
    KEY `idx_chat_message_reactions_user_id` (`user_id`),
    CONSTRAINT `fk_chat_message_reactions_message_id` FOREIGN KEY (`message_id`) REFERENCES `chat_messages` (`id`),
    CONSTRAINT `fk_chat_message_reactions_user_id` FOREIGN KEY (`user_id`) REFERENCES `users` (`id`),
    CONSTRAINT `ck_chat_message_reactions_reaction` CHECK (`reaction` IN ('heart','like','laugh','wow','sad'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

INSERT INTO data_assets (asset_key, layer, owner_service, pii_level, description)
VALUES ('tmi.chat_message_reactions', 'db', 'discovery', 'identifiable', '채팅 메시지 공감')
ON DUPLICATE KEY UPDATE asset_key = VALUES(asset_key);
