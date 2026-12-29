-- 외부 링크 광고의 유형(#221). 유형에 따라 피드 광고의 버튼 글자가 바뀐다.
-- 이미 있는 광고는 site가 되어 지금처럼 '자세히 보기'로 보인다.
-- 새 SNS·관리자·광고주 백엔드를 배포하기 전에 적용한다. 이전 백엔드는 이 칸을 쓰지 않아 먼저 적용해도 된다.
ALTER TABLE `tmi_ads`.`ad_creatives`
    ADD COLUMN `link_type` VARCHAR(20) NOT NULL DEFAULT 'site' COMMENT 'landing_type=url일 때, site/shop/recruit/event' AFTER `landing_url`,
    ADD CONSTRAINT `ck_ad_creatives_3` CHECK (`link_type` IN ('site','shop','recruit','event'));
