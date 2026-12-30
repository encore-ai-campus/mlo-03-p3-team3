-- 격리 로컬 DB 전용. 별도로 생성한 테스트 게시 계정에만 부여한다.
GRANT SELECT, INSERT, UPDATE, DELETE ON tmi_admin.creator_weekly_publications TO 'creator_weekly_loader'@'%';
GRANT SELECT, INSERT, DELETE ON tmi_admin.creator_weekly TO 'creator_weekly_loader'@'%';
GRANT SELECT, INSERT, UPDATE, DELETE ON tmi_admin.aggregation_freshness TO 'creator_weekly_loader'@'%';
GRANT SELECT, INSERT, DELETE ON tmi_admin.dq_checks TO 'creator_weekly_loader'@'%';
GRANT SELECT, INSERT, DELETE ON tmi_admin.dq_check_runs TO 'creator_weekly_loader'@'%';
GRANT INSERT, UPDATE ON tmi_admin.pipeline_runs TO 'creator_weekly_loader'@'%';
GRANT SELECT (id) ON tmi_admin.pipeline_runs TO 'creator_weekly_loader'@'%';
