-- 데이터베이스를 tmi, tmi_ads, tmi_admin 3개로 만든다(#221). 021을 먼저 적용한다.
-- 광고 표는 tmi_ads로, 운영자 표와 tmi_analytics의 통계 표는 tmi_admin으로 옮긴다.
-- 표를 옮기는 즉시 이전 코드와 Spark 작업은 옮긴 표를 찾지 못한다. 서비스를 멈춘 상태에서 실행하고
-- 이 구조를 쓰는 백엔드로 바꾼 뒤 다시 연다. 권한은 표를 따라 옮겨지지 않으므로 앱 계정에 다시 준다.
CREATE DATABASE IF NOT EXISTS `tmi_ads` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE DATABASE IF NOT EXISTS `tmi_admin` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
RENAME TABLE
    `tmi`.`advertisers` TO `tmi_ads`.`advertisers`,
    `tmi`.`ad_accounts` TO `tmi_ads`.`ad_accounts`,
    `tmi`.`ad_campaigns` TO `tmi_ads`.`ad_campaigns`,
    `tmi`.`ad_groups` TO `tmi_ads`.`ad_groups`,
    `tmi`.`ad_group_targets` TO `tmi_ads`.`ad_group_targets`,
    `tmi`.`ad_creatives` TO `tmi_ads`.`ad_creatives`,
    `tmi`.`ad_interests` TO `tmi_ads`.`ad_interests`,
    `tmi`.`ad_interest_hashtags` TO `tmi_ads`.`ad_interest_hashtags`,
    `tmi`.`ad_policies` TO `tmi_ads`.`ad_policies`,
    `tmi`.`ad_transactions` TO `tmi_ads`.`ad_transactions`,
    `tmi`.`ad_clicks` TO `tmi_ads`.`ad_clicks`,
    `tmi`.`ad_daily_delivery` TO `tmi_ads`.`ad_daily_delivery`,
    `tmi`.`ad_user_frequency` TO `tmi_ads`.`ad_user_frequency`,
    `tmi`.`ad_hidden_creatives` TO `tmi_ads`.`ad_hidden_creatives`,
    `tmi`.`admin_audit_logs` TO `tmi_admin`.`admin_audit_logs`,
    `tmi`.`detection_policies` TO `tmi_admin`.`detection_policies`,
    `tmi`.`moderation_incidents` TO `tmi_admin`.`moderation_incidents`,
    `tmi`.`moderation_actions` TO `tmi_admin`.`moderation_actions`,
    `tmi`.`experiments` TO `tmi_admin`.`experiments`,
    `tmi`.`experiment_variants` TO `tmi_admin`.`experiment_variants`,
    `tmi`.`experiment_metrics` TO `tmi_admin`.`experiment_metrics`,
    `tmi`.`metric_definitions` TO `tmi_admin`.`metric_definitions`,
    `tmi`.`data_assets` TO `tmi_admin`.`data_assets`,
    `tmi_analytics`.`activity_hourly` TO `tmi_admin`.`activity_hourly`,
    `tmi_analytics`.`search_hourly` TO `tmi_admin`.`search_hourly`,
    `tmi_analytics`.`content_hourly` TO `tmi_admin`.`content_hourly`,
    `tmi_analytics`.`post_dwell_daily` TO `tmi_admin`.`post_dwell_daily`,
    `tmi_analytics`.`post_surge_5m` TO `tmi_admin`.`post_surge_5m`,
    `tmi_analytics`.`retention_cohort` TO `tmi_admin`.`retention_cohort`,
    `tmi_analytics`.`incident_summary` TO `tmi_admin`.`incident_summary`,
    `tmi_analytics`.`aggregation_freshness` TO `tmi_admin`.`aggregation_freshness`,
    `tmi_analytics`.`trend_keywords_hourly` TO `tmi_admin`.`trend_keywords_hourly`,
    `tmi_analytics`.`trend_topics` TO `tmi_admin`.`trend_topics`,
    `tmi_analytics`.`trend_cooccurrence_daily` TO `tmi_admin`.`trend_cooccurrence_daily`,
    `tmi_analytics`.`ad_hourly` TO `tmi_admin`.`ad_hourly`,
    `tmi_analytics`.`ad_exposure_daily` TO `tmi_admin`.`ad_exposure_daily`,
    `tmi_analytics`.`ad_reach_daily` TO `tmi_admin`.`ad_reach_daily`,
    `tmi_analytics`.`experiment_results` TO `tmi_admin`.`experiment_results`,
    `tmi_analytics`.`dq_checks` TO `tmi_admin`.`dq_checks`,
    `tmi_analytics`.`dq_check_runs` TO `tmi_admin`.`dq_check_runs`,
    `tmi_analytics`.`pipeline_runs` TO `tmi_admin`.`pipeline_runs`,
    `tmi_analytics`.`external_trend_daily` TO `tmi_admin`.`external_trend_daily`;

-- 데이터 목록의 이름도 새 위치로 맞춘다.
UPDATE `tmi_admin`.`data_assets` SET `asset_key` = CASE `asset_key`
    WHEN 'tmi.advertisers' THEN 'tmi_ads.advertisers'
    WHEN 'tmi.ad_accounts' THEN 'tmi_ads.ad_accounts'
    WHEN 'tmi.ad_campaigns' THEN 'tmi_ads.ad_campaigns'
    WHEN 'tmi.ad_groups' THEN 'tmi_ads.ad_groups'
    WHEN 'tmi.ad_group_targets' THEN 'tmi_ads.ad_group_targets'
    WHEN 'tmi.ad_creatives' THEN 'tmi_ads.ad_creatives'
    WHEN 'tmi.ad_interests' THEN 'tmi_ads.ad_interests'
    WHEN 'tmi.ad_interest_hashtags' THEN 'tmi_ads.ad_interest_hashtags'
    WHEN 'tmi.ad_policies' THEN 'tmi_ads.ad_policies'
    WHEN 'tmi.ad_transactions' THEN 'tmi_ads.ad_transactions'
    WHEN 'tmi.ad_clicks' THEN 'tmi_ads.ad_clicks'
    WHEN 'tmi.ad_daily_delivery' THEN 'tmi_ads.ad_daily_delivery'
    WHEN 'tmi.ad_user_frequency' THEN 'tmi_ads.ad_user_frequency'
    WHEN 'tmi.ad_hidden_creatives' THEN 'tmi_ads.ad_hidden_creatives'
    WHEN 'tmi.admin_audit_logs' THEN 'tmi_admin.admin_audit_logs'
    WHEN 'tmi.detection_policies' THEN 'tmi_admin.detection_policies'
    WHEN 'tmi.moderation_incidents' THEN 'tmi_admin.moderation_incidents'
    WHEN 'tmi.moderation_actions' THEN 'tmi_admin.moderation_actions'
    WHEN 'tmi.experiments' THEN 'tmi_admin.experiments'
    WHEN 'tmi.experiment_variants' THEN 'tmi_admin.experiment_variants'
    WHEN 'tmi.experiment_metrics' THEN 'tmi_admin.experiment_metrics'
    WHEN 'tmi.metric_definitions' THEN 'tmi_admin.metric_definitions'
    WHEN 'tmi.data_assets' THEN 'tmi_admin.data_assets'
    ELSE `asset_key` END
WHERE `asset_key` LIKE 'tmi.%';

UPDATE `tmi_admin`.`data_assets`
SET `asset_key` = REPLACE(`asset_key`, 'tmi_analytics.', 'tmi_admin.')
WHERE `asset_key` LIKE 'tmi\_analytics.%';

-- 옛 이름은 표가 하나도 남지 않았을 때만 없앤다.
DELIMITER //
BEGIN NOT ATOMIC
    IF NOT EXISTS (SELECT 1 FROM information_schema.TABLES WHERE TABLE_SCHEMA = 'tmi_analytics') THEN
        DROP DATABASE IF EXISTS `tmi_analytics`;
    END IF;
END//
DELIMITER ;
