-- 로컬 관리자 프로토타입. 002 적용 후 실행한다. 기존 테이블은 변경하지 않는다.
CREATE TABLE moderation_incidents (
    id BIGINT AUTO_INCREMENT PRIMARY KEY,
    target_type VARCHAR(20) NOT NULL,
    target_id BIGINT NOT NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'open',
    assignee_id BIGINT NULL,
    detected_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    resolved_at DATETIME(3) NULL,
    FOREIGN KEY (assignee_id) REFERENCES users(id),
    KEY ix_incident_status (status, detected_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE reports (
    id BIGINT AUTO_INCREMENT PRIMARY KEY,
    reporter_id BIGINT NOT NULL,
    target_type VARCHAR(20) NOT NULL,
    target_id BIGINT NOT NULL,
    reason_code VARCHAR(32) NOT NULL,
    detail VARCHAR(500) NOT NULL DEFAULT '',
    status VARCHAR(20) NOT NULL DEFAULT 'received',
    incident_id BIGINT NULL,
    created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    resolved_at DATETIME(3) NULL,
    FOREIGN KEY (reporter_id) REFERENCES users(id),
    FOREIGN KEY (incident_id) REFERENCES moderation_incidents(id),
    KEY ix_report_status (status, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE moderation_actions (
    id BIGINT AUTO_INCREMENT PRIMARY KEY,
    incident_id BIGINT NULL,
    operator_id BIGINT NOT NULL,
    action_type VARCHAR(20) NOT NULL,
    target_type VARCHAR(20) NOT NULL,
    target_id BIGINT NOT NULL,
    reason VARCHAR(500) NOT NULL,
    idempotency_key VARCHAR(36) NOT NULL UNIQUE,
    expires_at DATETIME(3) NULL,
    created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    FOREIGN KEY (incident_id) REFERENCES moderation_incidents(id),
    FOREIGN KEY (operator_id) REFERENCES users(id),
    KEY ix_action_target (target_type, target_id, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE admin_audit_logs (
    id BIGINT AUTO_INCREMENT PRIMARY KEY,
    actor_id BIGINT NOT NULL,
    action VARCHAR(32) NOT NULL,
    target_type VARCHAR(20) NOT NULL,
    target_id BIGINT NOT NULL,
    before_state VARCHAR(32) NOT NULL,
    after_state VARCHAR(32) NOT NULL,
    reason VARCHAR(500) NOT NULL,
    request_id VARCHAR(64) NOT NULL,
    created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    FOREIGN KEY (actor_id) REFERENCES users(id),
    KEY ix_audit_actor (actor_id, created_at),
    KEY ix_audit_time (created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
