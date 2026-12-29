-- 배경색 API 배포 전에 적용한다. 기존 글은 NULL(기본색)로 남고 내용은 바뀌지 않는다.
-- 이전 버전 앱은 이 컬럼을 모르는 채로 계속 쓸 수 있다.
USE `tmi`;

ALTER TABLE `posts`
    ADD COLUMN IF NOT EXISTS `background_color` CHAR(7) NULL COMMENT '#rrggbb, NULL이면 기본색',
    ADD CONSTRAINT IF NOT EXISTS `ck_posts_3` CHECK (`background_color` REGEXP '^#[0-9a-f]{6}$');
