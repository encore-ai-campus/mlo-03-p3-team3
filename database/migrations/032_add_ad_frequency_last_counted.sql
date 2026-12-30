-- 광고 하루 횟수를 마지막으로 센 시각(#224). 같은 회원에게 같은 광고를 30분 안에 다시 실으면 세지 않는다.
-- 기존 행은 NULL로 남고 새 백엔드는 이를 30분이 지난 것으로 본다. 이전 백엔드는 이 칸을 쓰지 않아 먼저 적용해도 된다.
-- 새 SNS 백엔드를 배포하기 전에 적용한다. 적용하지 않고 배포하면 피드 광고만 나오지 않고 피드는 그대로다.
SET NAMES utf8mb4;
ALTER TABLE `tmi_ads`.`ad_user_frequency`
    ADD COLUMN `last_counted_at` DATETIME(3) NULL COMMENT '마지막으로 served를 올린 시각' AFTER `served`;
