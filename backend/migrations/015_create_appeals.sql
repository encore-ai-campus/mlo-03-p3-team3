-- 이의제기 (ERD §6, BE-SAFE-04). 010(moderation_actions) 이후에 실행한다.
-- 되돌리기: DROP TABLE appeals;

CREATE TABLE appeals (
    id BIGINT NOT NULL AUTO_INCREMENT,
    action_id BIGINT NOT NULL,
    user_id BIGINT NOT NULL,
    reason VARCHAR(1000) NOT NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'received',
    reviewer_id BIGINT NULL,
    decision_note VARCHAR(500) NULL,
    decided_at DATETIME(3) NULL,
    created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    UNIQUE KEY uk_appeals_action (action_id),
    KEY ix_appeals_user (user_id, created_at),
    CONSTRAINT fk_appeals_action FOREIGN KEY (action_id) REFERENCES moderation_actions (id),
    CONSTRAINT fk_appeals_user FOREIGN KEY (user_id) REFERENCES users (id),
    CONSTRAINT fk_appeals_reviewer FOREIGN KEY (reviewer_id) REFERENCES users (id),
    CONSTRAINT ck_appeals_status CHECK (status IN ('received', 'in_review', 'upheld', 'reversed'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
