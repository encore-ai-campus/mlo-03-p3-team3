-- 진행 중인 중복 신고 방지 (ERD §6 reports, BE-SAFE-01). 010 이후에 실행한다.
-- active_marker는 미종결 신고에서만 1, 종결되면 NULL인 STORED 생성 열이다.
-- NULL끼리는 유일 제약에서 겹치지 않으므로, 종결 뒤 같은 대상을 다시 신고하는 것은 허용된다.
-- 적용 전 확인: 같은 (reporter_id, target_type, target_id)에 미종결 신고가 2건 이상이면 실패한다.
--   SELECT reporter_id, target_type, target_id, COUNT(*) FROM reports
--   WHERE status IN ('received', 'pending', 'in_review')
--   GROUP BY reporter_id, target_type, target_id HAVING COUNT(*) > 1;
-- 되돌리기: ALTER TABLE reports DROP INDEX uk_reports_active, DROP COLUMN active_marker;

ALTER TABLE reports
    ADD COLUMN active_marker TINYINT
        AS (CASE WHEN status IN ('received', 'pending', 'in_review') THEN 1 ELSE NULL END) STORED,
    ADD UNIQUE KEY uk_reports_active (reporter_id, target_type, target_id, active_marker);
