-- #450 검색 품질. 기존 순위용 search_hourly의 데이터와 제약은 변경하지 않는다.
SET NAMES utf8mb4;
USE `tmi_admin`;

CREATE TABLE IF NOT EXISTS `search_quality_hourly` (
    `bucket_start` DATETIME(3) NOT NULL COMMENT '검색을 시작한 시간의 UTC 정각',
    `keyword_id` BIGINT UNSIGNED NOT NULL COMMENT '논리 참조 tmi.search_keywords.id',
    `searches` BIGINT UNSIGNED NOT NULL COMMENT '정상 검색 수',
    `zero_results` BIGINT UNSIGNED NOT NULL COMMENT '최초 결과가 0건인 검색 수',
    `clicks` BIGINT UNSIGNED NOT NULL COMMENT '10분 내 유효 클릭 횟수',
    `clicked_searches` BIGINT UNSIGNED NOT NULL COMMENT '최초 결과가 있고 클릭한 검색 수',
    `reacted_searches` BIGINT UNSIGNED NOT NULL COMMENT '클릭한 검색 중 30분 내 같은 글에 반응한 검색 수',
    `is_provisional` BOOLEAN NOT NULL COMMENT '관찰 중인 검색이 있으면 1',
    `computed_at` DATETIME(3) NOT NULL COMMENT 'UTC 계산 시각',
    PRIMARY KEY (`bucket_start`, `keyword_id`),
    CONSTRAINT `ck_search_quality_key` CHECK (keyword_id > 0 AND searches > 0),
    CONSTRAINT `ck_search_quality_results` CHECK (zero_results + clicked_searches <= searches),
    CONSTRAINT `ck_search_quality_clicks` CHECK (reacted_searches <= clicked_searches AND clicked_searches <= clicks),
    CONSTRAINT `ck_search_quality_provisional` CHECK (is_provisional IN (0, 1))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

INSERT INTO `data_assets` (asset_key, layer, owner_service, pii_level, description)
VALUES ('tmi_admin.search_quality_hourly', 'analytics', 'insight', 'identifiable', '검색 시작 시간과 검색어별 품질 집계')
ON DUPLICATE KEY UPDATE asset_key = VALUES(asset_key);
