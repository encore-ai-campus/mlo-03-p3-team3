-- 해시태그 (ERD §4, BE-TAG). name은 NFKC·소문자로 정규화한 값이다.
-- 되돌리기: DROP TABLE post_hashtags, hashtags;

CREATE TABLE hashtags (
    id BIGINT NOT NULL AUTO_INCREMENT,
    name VARCHAR(50) NOT NULL,
    display_name VARCHAR(50) NOT NULL,
    review_status VARCHAR(20) NOT NULL DEFAULT 'pending',
    created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    UNIQUE KEY uk_hashtags_name (name),
    CONSTRAINT ck_hashtags_review CHECK (review_status IN ('pending', 'approved', 'rejected'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

CREATE TABLE post_hashtags (
    post_id BIGINT NOT NULL,
    hashtag_id BIGINT NOT NULL,
    position TINYINT NOT NULL DEFAULT 0,
    PRIMARY KEY (post_id, hashtag_id),
    KEY ix_post_hashtags_hashtag_post (hashtag_id, post_id),
    CONSTRAINT fk_post_hashtags_post FOREIGN KEY (post_id) REFERENCES posts (id),
    CONSTRAINT fk_post_hashtags_hashtag FOREIGN KEY (hashtag_id) REFERENCES hashtags (id),
    CONSTRAINT ck_post_hashtags_position CHECK (position BETWEEN 0 AND 4)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
