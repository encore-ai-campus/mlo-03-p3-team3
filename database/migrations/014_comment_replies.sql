-- 답글 API 배포 전에 적용한다. 기존 댓글은 NULL(원댓글)로 남고 내용은 바뀌지 않는다.
-- 이전 버전 앱은 이 컬럼을 모르는 채로 계속 쓸 수 있다.
USE `tmi`;

ALTER TABLE `comments`
    ADD COLUMN IF NOT EXISTS `parent_id` BIGINT UNSIGNED NULL COMMENT 'NULL이면 원댓글, 답글이면 항상 원댓글의 id',
    ADD KEY IF NOT EXISTS `idx_comments_3` (`parent_id`, `created_at`, `id`);

ALTER TABLE `comments`
    ADD CONSTRAINT `fk_comments_parent_id` FOREIGN KEY IF NOT EXISTS (`parent_id`) REFERENCES `comments` (`id`);
