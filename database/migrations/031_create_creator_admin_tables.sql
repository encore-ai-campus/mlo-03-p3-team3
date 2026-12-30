-- #515 작성자 주간 지표, 심사·감사 연결과 게시 상태.
SET NAMES utf8mb4;
USE `tmi_admin`;

CREATE TABLE `creator_weekly_publications` (
    `week_start` DATE NOT NULL,
    `publication_id` BIGINT UNSIGNED NOT NULL,
    `metric_version` VARCHAR(32) CHARACTER SET ascii NOT NULL,
    `is_final` BOOLEAN NOT NULL,
    `computed_at` DATETIME(3) NOT NULL,
    `published_at` DATETIME(3) NOT NULL,
    `row_count` BIGINT UNSIGNED NOT NULL,
    `source_fingerprint` CHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    `quality_warning` JSON NOT NULL,
    PRIMARY KEY (`week_start`),
    CONSTRAINT `ck_creator_publication_week` CHECK (WEEKDAY(week_start) = 0),
    CONSTRAINT `ck_creator_publication_id` CHECK (publication_id > 0),
    CONSTRAINT `ck_creator_publication_final` CHECK (is_final IN (0, 1)),
    CONSTRAINT `ck_creator_publication_fingerprint` CHECK (source_fingerprint REGEXP '^[0-9a-f]{64}$'),
    CONSTRAINT `ck_creator_publication_warning` CHECK (JSON_TYPE(quality_warning) = 'ARRAY')
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `creator_weekly` (
    `week_start` DATE NOT NULL,
    `author_id` BIGINT UNSIGNED NOT NULL,
    `post_count` BIGINT UNSIGNED NOT NULL,
    `hidden_post_count` BIGINT UNSIGNED NOT NULL,
    `received_exposure_count` BIGINT UNSIGNED NOT NULL,
    `received_view_count` BIGINT UNSIGNED NOT NULL,
    `viewer_count` BIGINT UNSIGNED NOT NULL,
    `received_like_count` BIGINT UNSIGNED NOT NULL,
    `received_bookmark_count` BIGINT UNSIGNED NOT NULL,
    `received_comment_count` BIGINT UNSIGNED NOT NULL,
    `received_follow_count` BIGINT UNSIGNED NOT NULL,
    `follower_count` BIGINT UNSIGNED NULL,
    `lost_follower_count` BIGINT UNSIGNED NULL,
    `follower_net` BIGINT NULL,
    `engagement_rate` DECIMAL(7,4) NULL,
    `engagement_change_ratio` DECIMAL(7,4) NULL,
    `engagement_up_streak_weeks` SMALLINT UNSIGNED NOT NULL,
    `active_week_count_8w` TINYINT UNSIGNED NOT NULL,
    `history_week_count` TINYINT UNSIGNED NOT NULL,
    `sanction_count` BIGINT UNSIGNED NULL,
    `is_suspended` BOOLEAN NULL,
    `is_virtual` BOOLEAN NULL,
    PRIMARY KEY (`week_start`, `author_id`),
    KEY `ix_creator_weekly_author` (`author_id`, `week_start`),
    KEY `ix_creator_weekly_consistency` (`week_start`, `active_week_count_8w` DESC, `engagement_up_streak_weeks` DESC, `author_id`),
    KEY `ix_creator_weekly_engagement` (`week_start`, `engagement_change_ratio` DESC, `author_id`),
    KEY `ix_creator_weekly_follower_net` (`week_start`, `follower_net` DESC, `author_id`),
    CONSTRAINT `fk_creator_weekly_publication` FOREIGN KEY (`week_start`)
        REFERENCES `creator_weekly_publications` (`week_start`) ON DELETE RESTRICT,
    CONSTRAINT `ck_creator_weekly_week` CHECK (WEEKDAY(week_start) = 0),
    CONSTRAINT `ck_creator_weekly_author` CHECK (author_id > 0),
    CONSTRAINT `ck_creator_weekly_net` CHECK (
        (lost_follower_count IS NULL AND follower_net IS NULL) OR
        (lost_follower_count IS NOT NULL AND follower_net IS NOT NULL
            AND follower_net = CAST(received_follow_count AS DECIMAL(21,0)) - lost_follower_count)
    ),
    CONSTRAINT `ck_creator_weekly_rates` CHECK (
        (engagement_rate IS NULL OR (engagement_rate >= 0 AND received_exposure_count >= 100)) AND
        (engagement_change_ratio IS NULL OR engagement_change_ratio >= 0)
    ),
    CONSTRAINT `ck_creator_weekly_history` CHECK (active_week_count_8w <= history_week_count AND history_week_count <= 8),
    CONSTRAINT `ck_creator_weekly_flags` CHECK (is_suspended IN (0, 1) AND is_virtual IN (0, 1))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `creator_reviews` (
    `id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    `author_id` BIGINT UNSIGNED NOT NULL,
    `reviewer_id` BIGINT UNSIGNED NOT NULL,
    `week_start` DATE NOT NULL,
    `decision` VARCHAR(8) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    `note` VARCHAR(500) NULL,
    `idempotency_key` VARCHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    `expected_review_id` BIGINT UNSIGNED NULL,
    `publication_id` BIGINT UNSIGNED NOT NULL,
    `metric_version` VARCHAR(32) CHARACTER SET ascii NOT NULL,
    `metric_computed_at` DATETIME(3) NOT NULL,
    `metric_snapshot` JSON NOT NULL,
    `created_at` DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (`id`),
    CONSTRAINT `uq_creator_reviews_idempotency` UNIQUE (`idempotency_key`),
    KEY `ix_creator_reviews_week_author` (`week_start`, `author_id`, `id`),
    KEY `ix_creator_reviews_week` (`week_start`, `id`),
    KEY `ix_creator_reviews_author` (`author_id`, `id`),
    KEY `ix_creator_reviews_created` (`created_at`, `id`),
    CONSTRAINT `ck_creator_reviews_week` CHECK (WEEKDAY(week_start) = 0),
    CONSTRAINT `ck_creator_reviews_ids` CHECK (
        author_id > 0 AND reviewer_id > 0 AND publication_id > 0
            AND (expected_review_id IS NULL OR expected_review_id > 0)
    ),
    CONSTRAINT `ck_creator_reviews_decision` CHECK (decision IN ('approved', 'held')),
    CONSTRAINT `ck_creator_reviews_note` CHECK (decision <> 'held' OR (note IS NOT NULL AND CHAR_LENGTH(TRIM(note)) > 0)),
    CONSTRAINT `ck_creator_reviews_key` CHECK (idempotency_key REGEXP '^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$')
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

INSERT INTO tmi_admin.data_assets
    (asset_key, layer, owner_service, pii_level, retention_days, access_roles, description)
VALUES
    ('tmi_admin.creator_weekly', 'analytics', 'insight', 'pseudonymous', 365, 'admin,operator,analyst', '작성자 주간 지표. 작성자 ID는 회원의 논리 참조'),
    ('tmi_admin.creator_reviews', 'analytics', 'ops', 'identifiable', 730, 'admin,operator', '심사 이력과 근거. 분석가는 API에서 메모·심사자 제거 후 조회'),
    ('tmi_admin.creator_weekly_publications', 'analytics', 'insight', 'none', 365, 'admin,operator,analyst', '주별 게시 상태와 품질 검증 정보');

INSERT INTO tmi_admin.metric_definitions
    (metric_key, version, title, unit, definition_sql, owner_service, is_current)
VALUES
    ('creator_engagement_rate', 1, '작성자 주간 반응률', 'ratio', 'CASE WHEN received_exposure_count >= 100 THEN (received_like_count + received_bookmark_count + received_comment_count) / received_exposure_count END', 'insight', 1),
    ('creator_engagement_change_ratio', 1, '직전 4주 대비 반응률 변화 배수', 'ratio', 'CASE WHEN baseline_weeks = 4 AND baseline_exposures >= 100 AND received_exposure_count >= 100 AND current_reactions > 0 THEN (current_reactions / received_exposure_count) / NULLIF(baseline_reactions / baseline_exposures, 0) END', 'insight', 1),
    ('creator_active_weeks_8w', 1, '최근 8주 중 글을 쓴 주 수', 'weeks', 'COUNT(CASE WHEN post_count > 0 THEN 1 END) /* 최근 8개 달력 주 */', 'insight', 1),
    ('creator_follower_net', 1, '주간 팔로워 순증', 'count', 'CAST(received_follow_count AS SIGNED) - lost_follower_count', 'insight', 1);

-- Gold 작업(lake_daily.save_checks)이 먼저 같은 정의를 등록했을 수 있어 같은 값으로 덮어쓴다.
REPLACE INTO tmi_admin.dq_checks (check_id, dataset, rule, threshold, severity, affects_metrics)
VALUES
    ('DQ-CR01', 'mart.fact_creator_week', 'unique', 0, 'critical', 'creator_growth'),
    ('DQ-CR02', 'mart.fact_creator_week', 'row_count_diff', 0, 'critical', 'creator_growth'),
    ('DQ-CR03', 'mart.fact_creator_week', 'reference', 0.01, 'warning', 'creator_growth'),
    ('DQ-CR04', 'mart.fact_creator_week', 'consistency', 0, 'warning', 'creator_growth');
