-- 회원의 지금 관심도를 담는다(#429). 새 표만 추가하므로 이전 앱은 그대로 쓴다.
-- 스트리밍 작업(user_interest_live)을 켜기 전에 적용한다. 이 표가 없어도 추천 피드는 지금처럼 나온다.
SET NAMES utf8mb4;
CREATE TABLE `tmi_admin`.`user_interest_scores` (
    `user_id` BIGINT UNSIGNED NOT NULL COMMENT '논리 참조 tmi.users.id',
    `interest_type` VARCHAR(10) NOT NULL COMMENT 'tag/author/post',
    `interest_id` BIGINT UNSIGNED NOT NULL COMMENT '태그 번호, 글쓴이의 회원 번호, 글 번호',
    `impression_count` INT UNSIGNED NOT NULL COMMENT '홈 피드에서 본 수, 태그와 글쓴이는 3번 이상만',
    `interested_count` INT UNSIGNED NOT NULL COMMENT '관심을 보인 수',
    `score` DECIMAL(5,4) NOT NULL COMMENT '회원의 평소보다 관심 있으면 0보다 큼, -1~1',
    `computed_at` DATETIME(3) NOT NULL COMMENT 'UTC 계산 시각',
    PRIMARY KEY (`user_id`, `interest_type`, `interest_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

INSERT INTO `tmi_admin`.`data_assets` (`asset_key`, `layer`, `owner_service`, `pii_level`, `description`)
VALUES ('tmi_admin.user_interest_scores', 'analytics', 'insight', 'identifiable', '회원의 지금 관심 태그와 글쓴이, 최근 본 글')
ON DUPLICATE KEY UPDATE `asset_key` = VALUES(`asset_key`);
