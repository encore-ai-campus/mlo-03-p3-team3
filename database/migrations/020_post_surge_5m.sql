-- 최근 5분 관심 급증 게시물을 담는다(#261). 새 표만 추가하므로 앱 배포 순서와 관계없다.
CREATE TABLE IF NOT EXISTS `tmi_analytics`.`post_surge_5m` (
    `window_end` DATETIME(3) NOT NULL COMMENT '5분 구간의 끝(UTC), 1분마다 한 구간',
    `post_id` BIGINT UNSIGNED NOT NULL COMMENT '논리 참조 tmi.posts.id',
    `exposures` INT NOT NULL COMMENT '피드에 보인 횟수',
    `viewers` INT NOT NULL COMMENT '피드에서 본 회원 수, 5명 미만은 저장 안 함',
    `interested` INT NOT NULL COMMENT '5초 이상 본 회원 수',
    `skipped` INT NOT NULL COMMENT '0.5초 미만으로 지나친 횟수',
    `usual` DECIMAL(10,2) NOT NULL COMMENT '직전 1시간의 5분당 평균 interested',
    `is_surge` BOOLEAN NOT NULL COMMENT '평소보다 급증',
    `computed_at` DATETIME(3) NOT NULL,
    PRIMARY KEY (`window_end`, `post_id`),
    KEY `idx_post_surge_5m_1` (`is_surge`, `window_end`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

INSERT INTO `tmi`.`data_assets` (`asset_key`, `layer`, `owner_service`, `pii_level`, `description`)
VALUES ('tmi_analytics.post_surge_5m', 'analytics', 'insight', 'identifiable', '최근 5분 관심 급증 게시물')
ON DUPLICATE KEY UPDATE `asset_key` = VALUES(`asset_key`);
