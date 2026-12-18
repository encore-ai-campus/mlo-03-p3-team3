-- 게시물 작성자·상태·카운터·시각 추가 (ERD §4 이전 단계 2, BE-POST-01)
-- Blue/Green: 모든 새 컬럼이 NULL 허용이거나 기본값이 있어서, 구버전 코드(id·title·content만 INSERT)도 그대로 동작한다.
-- author_id NOT NULL과 FK는 기존 글 보완(011)과 구버전 종료 뒤 012에서 건다.
-- created_at 기본값은 DB 세션 시간대를 따르므로 MariaDB time_zone이 UTC('+00:00')인지 먼저 확인한다.
-- 되돌리기:
--   ALTER TABLE posts DROP INDEX ix_posts_status_created, DROP INDEX ix_posts_author_created,
--     DROP CONSTRAINT ck_posts_status, DROP COLUMN author_id, DROP COLUMN status, DROP COLUMN version,
--     DROP COLUMN like_count, DROP COLUMN comment_count, DROP COLUMN created_at,
--     DROP COLUMN updated_at, DROP COLUMN deleted_at;

ALTER TABLE posts
    MODIFY id BIGINT NOT NULL AUTO_INCREMENT,
    ADD COLUMN author_id BIGINT NULL AFTER id,
    ADD COLUMN status VARCHAR(20) NOT NULL DEFAULT 'active',
    ADD COLUMN version INT NOT NULL DEFAULT 1,
    ADD COLUMN like_count INT NOT NULL DEFAULT 0,
    ADD COLUMN comment_count INT NOT NULL DEFAULT 0,
    ADD COLUMN created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    ADD COLUMN updated_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    ADD COLUMN deleted_at DATETIME(3) NULL,
    ADD CONSTRAINT ck_posts_status CHECK (status IN ('active', 'deleted', 'hidden')),
    ADD KEY ix_posts_status_created (status, created_at, id),
    ADD KEY ix_posts_author_created (author_id, created_at, id);
