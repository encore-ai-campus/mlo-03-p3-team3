-- 광고 성과 리포트에 필요한 표를 추가한다(#259). 기존 표는 바꾸지 않는다.
-- 리포트 API를 쓰기 전에 적용한다. 적용하지 않으면 리포트만 503이고 다른 기능은 그대로다.
CREATE TABLE IF NOT EXISTS `tmi_analytics`.`ad_exposure_daily` (
    `stat_date` DATE NOT NULL COMMENT '한국 시간 날짜',
    `creative_id` BIGINT UNSIGNED NOT NULL COMMENT '논리 참조 tmi.ad_creatives.id',
    `nth` TINYINT NOT NULL COMMENT '같은 회원이 그날 몇 번째로 본 것인지, 5는 5번째 이상',
    `exposed` INT NOT NULL COMMENT '화면에 나타난 노출',
    `viewable` INT NOT NULL COMMENT '유효 노출',
    `dwell_hist` JSON NOT NULL COMMENT '보인 시간의 분포 {구간 시작(ms): 노출 수}',
    PRIMARY KEY (`stat_date`, `creative_id`, `nth`),
    KEY `idx_ad_exposure_daily_1` (`creative_id`, `stat_date`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS `tmi_analytics`.`ad_reach_daily` (
    `stat_date` DATE NOT NULL COMMENT '한국 시간 날짜',
    `creative_id` BIGINT UNSIGNED NOT NULL COMMENT '논리 참조 tmi.ad_creatives.id',
    `user_id` BIGINT UNSIGNED NOT NULL COMMENT '논리 참조 tmi.users.id, 리포트에는 사람 수만 보여 준다',
    `viewable` INT NOT NULL COMMENT '이 회원의 유효 노출',
    PRIMARY KEY (`stat_date`, `creative_id`, `user_id`),
    KEY `idx_ad_reach_daily_1` (`user_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

INSERT INTO `tmi`.`data_assets` (`asset_key`, `layer`, `owner_service`, `pii_level`, `description`)
VALUES
    ('tmi_analytics.ad_exposure_daily', 'analytics', 'insight', 'identifiable', '광고 소재별 하루 노출과 보인 시간'),
    ('tmi_analytics.ad_reach_daily', 'analytics', 'insight', 'identifiable', '광고를 본 회원')
ON DUPLICATE KEY UPDATE `asset_key` = VALUES(`asset_key`);
