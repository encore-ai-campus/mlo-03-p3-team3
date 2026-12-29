-- 게시물별 하루 체류 시간 집계를 담는다(#256). 새 표만 추가하므로 앱 배포 순서와 관계없다.
CREATE TABLE IF NOT EXISTS `tmi_analytics`.`post_dwell_daily` (
    `stat_date` DATE NOT NULL COMMENT '한국 시간 날짜',
    `post_id` BIGINT UNSIGNED NOT NULL COMMENT '논리 참조 tmi.posts.id',
    `content_type` VARCHAR(20) NOT NULL COMMENT 'text/image/video',
    `exposures` INT NOT NULL COMMENT '피드에 보인 횟수',
    `viewers` INT NOT NULL COMMENT '피드에서 본 회원 수',
    `grade_skip` INT NOT NULL COMMENT '0.5초 미만',
    `grade_skim` INT NOT NULL COMMENT '0.5~2초',
    `grade_view` INT NOT NULL COMMENT '2~5초',
    `grade_interest` INT NOT NULL COMMENT '5~15초',
    `grade_high` INT NOT NULL COMMENT '15초 이상',
    `dwell_p50_ms` INT NULL COMMENT '피드 체류 시간 중앙값, 50번 미만이면 NULL',
    `expected_ms` INT NULL COMMENT '예상 소비 시간, 동영상은 NULL',
    `normalized_p50` DECIMAL(4,2) NULL COMMENT '체류 ÷ 예상의 중앙값, 최대 3',
    `detail_views` INT NOT NULL COMMENT '상세를 연 횟수',
    `detail_p50_ms` INT NULL COMMENT '상세 체류 시간 중앙값, 50번 미만이면 NULL',
    `video_plays` INT NOT NULL,
    `video_completed` INT NOT NULL COMMENT '95% 이상 본 재생',
    `video_watch_p50` DECIMAL(5,2) NULL COMMENT '본 구간 ÷ 길이(%)의 중앙값, 50번 미만이면 NULL',
    `computed_at` DATETIME(3) NOT NULL,
    PRIMARY KEY (`stat_date`, `post_id`),
    KEY `idx_post_dwell_daily_1` (`post_id`, `stat_date`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

INSERT INTO `tmi`.`data_assets` (`asset_key`, `layer`, `owner_service`, `pii_level`, `description`)
VALUES ('tmi_analytics.post_dwell_daily', 'analytics', 'insight', 'identifiable', '게시물별 하루 체류 시간')
ON DUPLICATE KEY UPDATE `asset_key` = VALUES(`asset_key`);
