-- 개발자 개인 Compose에서 seed_admin을 한 번 실행한 직후에만 쓰는 시연 자료.
-- 검색량과 전환 단계는 합성값이고 활동·리텐션은 시연 회원의 글 작성을 기준으로 한다.
DELIMITER //
BEGIN NOT ATOMIC
  DECLARE t DATETIME DEFAULT UTC_TIMESTAMP();
  DECLARE h DATETIME DEFAULT DATE_FORMAT(t,'%Y-%m-%d %H:00:00');
  DECLARE today DATE DEFAULT DATE(t + INTERVAL 9 HOUR);
  DECLARE EXIT HANDLER FOR SQLEXCEPTION
  BEGIN
    ROLLBACK;
    RESIGNAL;
  END;
  IF COALESCE(@local_console,0) <> 1 OR DATABASE() <> 'tmi'
    OR (SELECT COUNT(*) FROM tmi.users) <> 1004
    OR (SELECT COUNT(*) FROM tmi.users WHERE email LIKE '%@demo.test') <> 1004
    OR (SELECT COUNT(*) FROM tmi.posts) <> 5000
    OR NOT EXISTS (SELECT 1 FROM tmi.users WHERE email='admin@demo.test' AND role='admin')
    OR EXISTS (SELECT 1 FROM tmi.search_keywords)
    OR EXISTS (SELECT 1 FROM tmi_analytics.aggregation_freshness)
    OR EXISTS (SELECT 1 FROM tmi_analytics.activity_hourly)
    OR EXISTS (SELECT 1 FROM tmi_analytics.search_hourly)
    OR EXISTS (SELECT 1 FROM tmi_analytics.content_hourly)
    OR EXISTS (SELECT 1 FROM tmi_analytics.retention_cohort)
  THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='Local demo only. Seed first. Existing data will not be overwritten.';
  END IF;
  START TRANSACTION;
  INSERT INTO tmi_analytics.activity_hourly
    (bucket_start,metric,dimension,value,is_provisional,computed_at)
  SELECT DATE_FORMAT(created_at,'%Y-%m-%d %H:00:00'),'active_users','all',
    COUNT(DISTINCT author_id),TRUE,t FROM tmi.posts GROUP BY 1;

  INSERT INTO tmi_analytics.activity_hourly
    (bucket_start,metric,dimension,value,is_provisional,computed_at)
  SELECT h,'dau','all',COUNT(DISTINCT author_id),TRUE,t FROM tmi.posts
    WHERE created_at >= today - INTERVAL 9 HOUR
  UNION ALL SELECT h,'wau','all',COUNT(DISTINCT author_id),TRUE,t FROM tmi.posts
    WHERE created_at >= today - INTERVAL 6 DAY - INTERVAL 9 HOUR
  UNION ALL SELECT h,'mau','all',COUNT(DISTINCT author_id),TRUE,t FROM tmi.posts
    WHERE created_at >= today - INTERVAL 29 DAY - INTERVAL 9 HOUR
  UNION ALL SELECT h,'active_5m','all',COUNT(DISTINCT author_id),TRUE,t FROM tmi.posts
    WHERE created_at >= t - INTERVAL 5 MINUTE
  UNION ALL SELECT h,'funnel_signup','all',32,TRUE,t
  UNION ALL SELECT h,'funnel_view','all',27,TRUE,t
  UNION ALL SELECT h,'funnel_create','all',17,TRUE,t
  UNION ALL SELECT h,'funnel_react','all',11,TRUE,t;

  INSERT INTO tmi_analytics.content_hourly
    (bucket_start,content_type,posts_created,posts_deleted,posts_hidden,comments_created,likes_added,views)
  SELECT DATE_FORMAT(created_at,'%Y-%m-%d %H:00:00'),'text',COUNT(*),0,0,0,0,0
    FROM tmi.posts GROUP BY 1;

  INSERT INTO tmi_analytics.retention_cohort (cohort_date,day_n,cohort_size,retained,is_final)
  SELECT DATE(u.created_at + INTERVAL 9 HOUR),d.n,COUNT(DISTINCT u.id),
    COUNT(DISTINCT p.author_id),DATE(u.created_at + INTERVAL 9 HOUR)+INTERVAL d.n DAY < today
    FROM tmi.users u CROSS JOIN (SELECT 1 n UNION ALL SELECT 7 UNION ALL SELECT 30) d
    LEFT JOIN tmi.posts p ON p.author_id=u.id AND
      DATE(p.created_at + INTERVAL 9 HOUR)=DATE(u.created_at + INTERVAL 9 HOUR)+INTERVAL d.n DAY
    WHERE u.role='member'
    GROUP BY DATE(u.created_at + INTERVAL 9 HOUR),d.n;

  INSERT INTO tmi.search_keywords(normalized,review_status,reviewed_at)
    VALUES ('시연 러닝','approved',t),('시연 산책','approved',t),('시연 독서','approved',t);
  INSERT INTO tmi_analytics.search_hourly
    (bucket_start,keyword_id,searches,unique_searchers,zero_results,clicks,is_provisional)
    SELECT h,id,CASE normalized WHEN '시연 러닝' THEN 65 WHEN '시연 산책' THEN 40 ELSE 14 END,
      10,IF(normalized='시연 독서',8,3),5,TRUE FROM tmi.search_keywords
    UNION ALL SELECT h - INTERVAL 1 DAY,id,23,9,2,7,FALSE FROM tmi.search_keywords
      WHERE normalized IN ('시연 러닝','시연 산책');
  INSERT INTO tmi_analytics.aggregation_freshness(pipeline,computed_at,last_event_at,lag_seconds)
    VALUES ('local_console_demo',t,t,0);
  COMMIT;
END//
DELIMITER ;
