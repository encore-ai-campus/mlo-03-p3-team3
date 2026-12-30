-- #458 한국 날짜별 5분 내 재검색 방향과 고유 검색자. 번호는 팀 예약 전 임시 사용.
SET NAMES utf8mb4;
USE `tmi_admin`;

CREATE TABLE IF NOT EXISTS `search_reformulations_daily` (
    `day` DATE NOT NULL COMMENT '검색 시작일 KST',
    `keyword_id` BIGINT UNSIGNED NOT NULL COMMENT '최초 검색어 tmi.search_keywords.id',
    `requery_keyword_id` BIGINT UNSIGNED NOT NULL COMMENT '다음 검색어 tmi.search_keywords.id',
    `unique_searchers` INT NOT NULL COMMENT '방향별 고유 검색자 5명 이상',
    `computed_at` DATETIME(3) NOT NULL COMMENT 'UTC 계산 시각',
    PRIMARY KEY (`day`, `keyword_id`, `requery_keyword_id`),
    CONSTRAINT `ck_search_reformulations_distinct` CHECK (keyword_id <> requery_keyword_id),
    CONSTRAINT `ck_search_reformulations_ids` CHECK (keyword_id > 0 AND requery_keyword_id > 0),
    CONSTRAINT `ck_search_reformulations_minimum` CHECK (unique_searchers >= 5)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

INSERT INTO `data_assets` (asset_key, layer, owner_service, pii_level, description)
VALUES ('tmi_admin.search_reformulations_daily', 'analytics', 'insight', 'identifiable', '한국 날짜별 5분 내 재검색 방향과 고유 검색자')
ON DUPLICATE KEY UPDATE asset_key = VALUES(asset_key);
