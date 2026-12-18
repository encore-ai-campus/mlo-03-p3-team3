-- 검색어 사전 (ERD §5, BE-SRCH-01). 원문 검색어·회원 ID는 저장하지 않는다.
-- normalized는 앱이 NFKC·소문자·공백 정리한 값이라 바이너리 비교(utf8mb4_bin)로 유일성을 건다.
-- 되돌리기: DROP TABLE search_keywords;

CREATE TABLE search_keywords (
    id BIGINT NOT NULL AUTO_INCREMENT,
    normalized VARCHAR(50) NOT NULL,
    review_status VARCHAR(20) NOT NULL DEFAULT 'pending',
    reviewed_by BIGINT NULL,
    reviewed_at DATETIME(3) NULL,
    first_seen_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    UNIQUE KEY uk_search_keywords_normalized (normalized),
    KEY ix_search_keywords_review (review_status),
    CONSTRAINT fk_search_keywords_reviewer FOREIGN KEY (reviewed_by) REFERENCES users (id),
    CONSTRAINT ck_search_keywords_review
        CHECK (review_status IN ('pending', 'approved', 'rejected', 'excluded'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;
