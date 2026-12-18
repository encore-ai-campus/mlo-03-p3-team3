-- 북마크·알림·알림 설정 (ERD §4·§5, BE-BMK-01, BE-NOTI-01–03). 003 이후에 실행한다.
-- 되돌리기: DROP TABLE notification_settings, notifications, bookmarks;

CREATE TABLE bookmarks (
    user_id BIGINT NOT NULL,
    post_id BIGINT NOT NULL,
    created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (user_id, post_id),
    KEY ix_bookmarks_user_created (user_id, created_at),
    CONSTRAINT fk_bookmarks_user FOREIGN KEY (user_id) REFERENCES users (id),
    CONSTRAINT fk_bookmarks_post FOREIGN KEY (post_id) REFERENCES posts (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE notifications (
    id BIGINT NOT NULL AUTO_INCREMENT,
    recipient_id BIGINT NOT NULL,
    actor_id BIGINT NULL,
    type VARCHAR(20) NOT NULL,
    target_type VARCHAR(20) NOT NULL,
    target_id BIGINT NOT NULL,
    group_key VARCHAR(100) NOT NULL,
    group_count INT NOT NULL DEFAULT 1,
    read_at DATETIME(3) NULL,
    created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    UNIQUE KEY uk_notifications_group (recipient_id, group_key),
    KEY ix_notifications_recipient_read (recipient_id, read_at, created_at),
    CONSTRAINT fk_notifications_recipient FOREIGN KEY (recipient_id) REFERENCES users (id),
    CONSTRAINT fk_notifications_actor FOREIGN KEY (actor_id) REFERENCES users (id),
    CONSTRAINT ck_notifications_type CHECK (type IN ('comment', 'like', 'follow', 'invite', 'moderation')),
    CONSTRAINT ck_notifications_target CHECK (target_type IN ('post', 'comment', 'user', 'room', 'action')),
    CONSTRAINT ck_notifications_count CHECK (group_count >= 1)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE notification_settings (
    user_id BIGINT NOT NULL,
    type VARCHAR(20) NOT NULL,
    enabled BOOLEAN NOT NULL DEFAULT TRUE,
    PRIMARY KEY (user_id, type),
    CONSTRAINT fk_notification_settings_user FOREIGN KEY (user_id) REFERENCES users (id),
    CONSTRAINT ck_notification_settings_type CHECK (type IN ('comment', 'like', 'follow', 'invite'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
