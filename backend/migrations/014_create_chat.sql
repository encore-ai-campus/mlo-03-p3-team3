-- 대화방·멤버·메시지 (ERD §5, BE-CHAT-01–03). 002 이후에 실행한다.
-- 채팅 본문은 이벤트·로그에 남기지 않는다(ERD §5.3).
-- 되돌리기: DROP TABLE chat_messages, chat_room_members, chat_rooms;

CREATE TABLE chat_rooms (
    id BIGINT NOT NULL AUTO_INCREMENT,
    kind VARCHAR(10) NOT NULL,
    title VARCHAR(50) NULL,
    created_by BIGINT NOT NULL,
    last_seq BIGINT NOT NULL DEFAULT 0,
    created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    updated_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    KEY ix_chat_rooms_created_by (created_by),
    CONSTRAINT fk_chat_rooms_creator FOREIGN KEY (created_by) REFERENCES users (id),
    CONSTRAINT ck_chat_rooms_kind CHECK (kind IN ('direct', 'group'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE chat_room_members (
    room_id BIGINT NOT NULL,
    user_id BIGINT NOT NULL,
    state VARCHAR(10) NOT NULL,
    last_read_seq BIGINT NOT NULL DEFAULT 0,
    joined_at DATETIME(3) NULL,
    left_at DATETIME(3) NULL,
    PRIMARY KEY (room_id, user_id),
    KEY ix_chat_room_members_user_state (user_id, state),
    CONSTRAINT fk_chat_room_members_room FOREIGN KEY (room_id) REFERENCES chat_rooms (id),
    CONSTRAINT fk_chat_room_members_user FOREIGN KEY (user_id) REFERENCES users (id),
    CONSTRAINT ck_chat_room_members_state CHECK (state IN ('invited', 'joined', 'left'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE chat_messages (
    id BIGINT NOT NULL AUTO_INCREMENT,
    room_id BIGINT NOT NULL,
    seq BIGINT NOT NULL,
    sender_id BIGINT NOT NULL,
    client_request_id VARCHAR(36) NOT NULL,
    message_type VARCHAR(20) NOT NULL DEFAULT 'text',
    body VARCHAR(1000) NOT NULL DEFAULT '',
    ref_id BIGINT NULL,
    created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    UNIQUE KEY uk_chat_messages_room_seq (room_id, seq),
    UNIQUE KEY uk_chat_messages_client_request (sender_id, client_request_id),
    CONSTRAINT fk_chat_messages_room FOREIGN KEY (room_id) REFERENCES chat_rooms (id),
    CONSTRAINT fk_chat_messages_sender FOREIGN KEY (sender_id) REFERENCES users (id),
    CONSTRAINT ck_chat_messages_type CHECK (message_type IN ('text', 'post_share'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
