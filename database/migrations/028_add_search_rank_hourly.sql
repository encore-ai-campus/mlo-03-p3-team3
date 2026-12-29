-- #455 시간별 분 단위 중복 제거 검색 순위. 번호는 팀 예약 전 임시 사용.
SET NAMES utf8mb4;
USE `tmi_admin`;

CREATE TABLE IF NOT EXISTS `search_rank_hourly` (
    `bucket_start` DATETIME(3) NOT NULL COMMENT 'UTC 정각',
    `keyword_id` BIGINT UNSIGNED NOT NULL COMMENT '논리 참조 tmi.search_keywords.id, 0은 처리 표지',
    `searches` BIGINT UNSIGNED NOT NULL COMMENT '분 단위 중복 제거 검색 수',
    `unique_searchers` BIGINT UNSIGNED NOT NULL COMMENT '시간별 고유 검색자',
    `computed_at` DATETIME(3) NOT NULL COMMENT 'UTC 계산 기준 시각',
    `is_provisional` BOOLEAN NOT NULL COMMENT '잠정 1, 확정 0',
    PRIMARY KEY (`bucket_start`, `keyword_id`),
    CONSTRAINT `ck_search_rank_counts` CHECK ((keyword_id = 0 AND unique_searchers = 0 AND searches = 0) OR (keyword_id > 0 AND unique_searchers >= 1 AND unique_searchers <= searches)),
    CONSTRAINT `ck_search_rank_provisional` CHECK (is_provisional IN (0, 1)),
    CONSTRAINT `ck_search_rank_hour` CHECK (MINUTE(bucket_start) = 0 AND SECOND(bucket_start) = 0 AND MICROSECOND(bucket_start) = 0)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

INSERT INTO `data_assets` (asset_key, layer, owner_service, pii_level, description)
VALUES ('tmi_admin.search_rank_hourly', 'analytics', 'insight', 'identifiable', '시간별 분 단위 중복 제거 검색 순위')
ON DUPLICATE KEY UPDATE asset_key = VALUES(asset_key);
