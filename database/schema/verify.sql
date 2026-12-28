-- 신규 설치 후 읽기 전용 점검. 결과가 README의 기대값과 다르면 전환을 중단한다.
SELECT VERSION() AS server_version,
       VERSION() LIKE '10.11.14-MariaDB%' AS matches_production,
       @@session.time_zone AS session_time_zone;

SELECT SCHEMA_NAME, DEFAULT_CHARACTER_SET_NAME, DEFAULT_COLLATION_NAME
FROM information_schema.SCHEMATA
WHERE SCHEMA_NAME IN ('tmi', 'tmi_ads', 'tmi_admin', 'tmi_analytics')
ORDER BY SCHEMA_NAME;

SELECT TABLE_SCHEMA, COUNT(DISTINCT TABLE_NAME) AS tables_total, COUNT(*) AS columns_total,
       COUNT(DISTINCT CASE WHEN COLUMN_KEY = 'PRI' THEN TABLE_NAME END) AS tables_with_pk
FROM information_schema.COLUMNS
WHERE TABLE_SCHEMA IN ('tmi', 'tmi_ads', 'tmi_admin')
GROUP BY TABLE_SCHEMA
ORDER BY TABLE_SCHEMA;

SELECT CONSTRAINT_SCHEMA, COUNT(*) AS foreign_keys
FROM information_schema.REFERENTIAL_CONSTRAINTS
WHERE CONSTRAINT_SCHEMA IN ('tmi', 'tmi_ads', 'tmi_admin')
GROUP BY CONSTRAINT_SCHEMA
ORDER BY CONSTRAINT_SCHEMA;

-- 아래 세 조회는 각각 0행이어야 한다.
SELECT t.TABLE_SCHEMA, t.TABLE_NAME
FROM information_schema.TABLES AS t
LEFT JOIN tmi_admin.data_assets AS a ON a.asset_key = CONCAT(t.TABLE_SCHEMA, '.', t.TABLE_NAME)
WHERE t.TABLE_SCHEMA IN ('tmi', 'tmi_ads', 'tmi_admin')
  AND (a.asset_key IS NULL OR t.ENGINE <> 'InnoDB' OR t.TABLE_COLLATION NOT LIKE 'utf8mb4%');

SELECT p.id FROM tmi.posts AS p LEFT JOIN tmi.users AS u ON u.id = p.author_id
WHERE u.id IS NULL LIMIT 1;

SELECT id FROM tmi_admin.admin_audit_logs
WHERE NOT JSON_VALID(before_state) OR NOT JSON_VALID(after_state) LIMIT 1;
