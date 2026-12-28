-- 로컬 전용. 이미지가 생성한 앱 계정에는 스키마 변경 권한을 주지 않는다.
GRANT SELECT, INSERT ON tmi.* TO 'sns_user'@'%';
GRANT SELECT, INSERT ON `tmi\_ads`.* TO 'sns_user'@'%';
GRANT SELECT, INSERT ON `tmi\_admin`.* TO 'sns_user'@'%';
GRANT SELECT ON `tmi\_analytics`.* TO 'sns_user'@'%';

-- 감사 로그와 광고비 원장은 추가만 허용한다.
DELIMITER //
BEGIN NOT ATOMIC
    FOR t IN (SELECT TABLE_SCHEMA AS db, TABLE_NAME AS tbl FROM information_schema.TABLES
              WHERE TABLE_SCHEMA IN ('tmi', 'tmi_ads', 'tmi_admin')
                AND TABLE_NAME NOT IN ('admin_audit_logs', 'ad_transactions'))
    DO
        EXECUTE IMMEDIATE CONCAT('GRANT UPDATE, DELETE ON `', t.db, '`.`', t.tbl, '` TO ''sns_user''@''%''');
    END FOR;
END//
DELIMITER ;
