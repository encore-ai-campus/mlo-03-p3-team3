-- 회원·프로필·세션·약관 동의 (ERD §3, BE-ACC)
-- 되돌리기: DROP TABLE terms_agreements, user_sessions, profiles, users;

CREATE TABLE users (
    id BIGINT NOT NULL AUTO_INCREMENT,
    email VARCHAR(255) NOT NULL,
    password_hash VARCHAR(255) NOT NULL,
    handle VARCHAR(20) NOT NULL,
    role VARCHAR(20) NOT NULL DEFAULT 'member',
    status VARCHAR(20) NOT NULL DEFAULT 'active',
    personalized_ads TINYINT(1) NOT NULL DEFAULT 1,
    suspended_until DATETIME(3) NULL,
    last_active_at DATETIME(3) NULL,
    withdrawn_at DATETIME(3) NULL,
    created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    updated_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    UNIQUE KEY uk_users_email (email),
    UNIQUE KEY uk_users_handle (handle),
    KEY ix_users_status_created (status, created_at),
    CONSTRAINT ck_users_role CHECK (role IN ('member', 'operator', 'analyst', 'ad_manager', 'admin')),
    CONSTRAINT ck_users_status CHECK (status IN ('active', 'suspended', 'withdrawn'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE profiles (
    user_id BIGINT NOT NULL,
    nickname VARCHAR(30) NOT NULL,
    bio VARCHAR(160) NOT NULL DEFAULT '',
    updated_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (user_id),
    CONSTRAINT fk_profiles_user FOREIGN KEY (user_id) REFERENCES users (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE user_sessions (
    id BIGINT NOT NULL AUTO_INCREMENT,
    user_id BIGINT NOT NULL,
    token_hash CHAR(64) NOT NULL,
    expires_at DATETIME(3) NOT NULL,
    revoked_at DATETIME(3) NULL,
    last_seen_at DATETIME(3) NOT NULL,
    created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    UNIQUE KEY uk_user_sessions_token (token_hash),
    KEY ix_user_sessions_user (user_id, revoked_at),
    CONSTRAINT fk_user_sessions_user FOREIGN KEY (user_id) REFERENCES users (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE terms_agreements (
    id BIGINT NOT NULL AUTO_INCREMENT,
    user_id BIGINT NOT NULL,
    terms_type VARCHAR(20) NOT NULL,
    terms_version VARCHAR(20) NOT NULL,
    agreed_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    KEY ix_terms_agreements_user (user_id),
    CONSTRAINT fk_terms_agreements_user FOREIGN KEY (user_id) REFERENCES users (id),
    CONSTRAINT ck_terms_agreements_type CHECK (terms_type IN ('terms', 'privacy'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
