-- #456 시간별 공개 태그 게시글과 고유 작성자. 번호는 팀 예약 전 임시 사용.
SET NAMES utf8mb4;
USE `tmi_admin`;

CREATE TABLE IF NOT EXISTS `content_tag_hourly` (
    `bucket_start` DATETIME(3) NOT NULL COMMENT 'UTC 정각',
    `tag_id` BIGINT UNSIGNED NOT NULL COMMENT '논리 참조 tmi.hashtags.id, 0은 처리 표지',
    `posts` BIGINT UNSIGNED NOT NULL COMMENT '고유 게시글 수',
    `unique_authors` BIGINT UNSIGNED NOT NULL COMMENT '시간별 고유 작성자',
    `computed_at` DATETIME(3) NOT NULL COMMENT 'UTC 계산 기준 시각',
    `is_provisional` BOOLEAN NOT NULL COMMENT '잠정 1, 확정 0',
    PRIMARY KEY (`bucket_start`, `tag_id`),
    CONSTRAINT `ck_content_tag_counts` CHECK ((tag_id = 0 AND unique_authors = 0 AND posts = 0) OR (tag_id > 0 AND unique_authors >= 5 AND unique_authors <= posts)),
    CONSTRAINT `ck_content_tag_provisional` CHECK (is_provisional IN (0, 1)),
    CONSTRAINT `ck_content_tag_hour` CHECK (MINUTE(bucket_start) = 0 AND SECOND(bucket_start) = 0 AND MICROSECOND(bucket_start) = 0)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

INSERT INTO `data_assets` (asset_key, layer, owner_service, pii_level, description)
VALUES ('tmi_admin.content_tag_hourly', 'analytics', 'insight', 'identifiable', '시간별 공개 태그 게시글과 고유 작성자')
ON DUPLICATE KEY UPDATE asset_key = VALUES(asset_key);
