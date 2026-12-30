-- 로컬 전용. 이미지가 생성한 앱 계정에는 스키마 변경 권한을 주지 않는다.
GRANT SELECT, INSERT ON tmi.* TO 'sns_user'@'%';
GRANT SELECT, INSERT ON `tmi\_ads`.* TO 'sns_user'@'%';
GRANT SELECT ON `tmi\_admin`.* TO 'sns_user'@'%';
GRANT INSERT ON tmi_admin.admin_audit_logs TO 'sns_user'@'%';
GRANT INSERT ON tmi_admin.creator_reviews TO 'sns_user'@'%';

-- 통계 표는 읽기만, 감사 로그와 광고비 원장은 추가만 허용한다.
DELIMITER //
BEGIN NOT ATOMIC
    FOR t IN (SELECT TABLE_SCHEMA AS db, TABLE_NAME AS tbl FROM information_schema.TABLES
              WHERE TABLE_NAME NOT IN ('admin_audit_logs', 'ad_transactions')
                AND (TABLE_SCHEMA IN ('tmi', 'tmi_ads')
                     OR (TABLE_SCHEMA = 'tmi_admin' AND TABLE_NAME IN (
                         'detection_policies', 'moderation_incidents', 'moderation_actions',
                         'experiments', 'experiment_variants', 'experiment_metrics',
                         'metric_definitions', 'data_assets'))))
    DO
        EXECUTE IMMEDIATE CONCAT('GRANT INSERT, UPDATE, DELETE ON `', t.db, '`.`', t.tbl, '` TO ''sns_user''@''%''');
    END FOR;
END//
DELIMITER ;
