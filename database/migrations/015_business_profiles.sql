-- 광고용 계정 API 배포 전에 적용한다. 기존 회원은 행이 없는 상태(개인 계정)로 남는다.
-- 이전 버전 앱은 이 테이블을 모르는 채로 계속 쓸 수 있다.
USE `tmi`;

CREATE TABLE IF NOT EXISTS `business_profiles` (
    `user_id` BIGINT UNSIGNED NOT NULL,
    `type` VARCHAR(20) NOT NULL COMMENT 'business/creator',
    `category` VARCHAR(20) NOT NULL COMMENT '카테고리 코드, 허용 값은 앱에서 검사',
    `show_category` BOOLEAN NOT NULL DEFAULT 1 COMMENT '프로필에 카테고리 보이기',
    `public_email` VARCHAR(255) NULL COMMENT '공개 이메일, 로그인 이메일과 별개',
    `public_phone` VARCHAR(20) NULL COMMENT '공개 전화번호',
    `website` VARCHAR(255) NULL COMMENT 'http 또는 https',
    `show_contact` BOOLEAN NOT NULL DEFAULT 0 COMMENT '연락하기 버튼 보이기',
    `status` VARCHAR(20) NOT NULL DEFAULT 'active' COMMENT 'active/off',
    `created_at` DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    `updated_at` DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (`user_id`),
    CONSTRAINT `ck_business_profiles_1` CHECK (`type` IN ('business','creator')),
    CONSTRAINT `ck_business_profiles_2` CHECK (`status` IN ('active','off')),
    CONSTRAINT `fk_business_profiles_user_id` FOREIGN KEY (`user_id`) REFERENCES `users` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

INSERT INTO `data_assets` (`asset_key`, `layer`, `owner_service`, `pii_level`, `description`)
VALUES ('tmi.business_profiles', 'db', 'account', 'identifiable', 'ERD v0.2 · business_profiles')
ON DUPLICATE KEY UPDATE `asset_key` = VALUES(`asset_key`);
