-- 광고의 좋아요·댓글·저장을 모으는 글(#343). posts.status에 ad를 추가한다.
-- 기존 데이터는 바뀌지 않는다. 새 SNS 백엔드를 배포하기 전에 적용한다.
-- 적용하지 않아도 광고와 피드는 그대로 나가고 광고의 반응 버튼만 보이지 않는다.
ALTER TABLE `tmi`.`posts`
    MODIFY COLUMN `status` VARCHAR(20) NOT NULL DEFAULT 'active' COMMENT 'active/deleted/hidden/ad(광고의 반응을 모으는 글)',
    DROP CONSTRAINT `ck_posts_1`,
    ADD CONSTRAINT `ck_posts_1` CHECK (`status` IN ('active','deleted','hidden','ad'));

ALTER TABLE `tmi_ads`.`ad_creatives`
    MODIFY COLUMN `landing_post_id` BIGINT UNSIGNED NULL COMMENT 'post면 연결한 글, 나머지는 반응을 모으는 광고용 글(posts.status=ad)';
