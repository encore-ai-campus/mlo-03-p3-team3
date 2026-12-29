-- 읽기 전용 계정으로 mariadb --batch --raw < scripts/media_inventory.sql
-- 숨김 글은 복원에 대비해 보관하되 공개 경로에서는 차단한다.
SELECT m.storage_key, m.mime_type, m.byte_size,
    CASE
      WHEN m.status IN ('deleted','failed','processing') THEN m.status
      WHEN m.status = 'uploaded' AND m.post_id IS NULL AND m.kind='image'
           AND m.storage_key NOT LIKE 'chat/%' THEN 'pending'
      WHEN m.status <> 'attached' THEN 'invalid'
      WHEN m.storage_key LIKE 'chat/%' THEN
        CASE WHEN m.post_id IS NULL AND EXISTS(
          SELECT 1 FROM tmi.chat_messages c WHERE c.ref_id=m.id
            AND c.message_type=m.kind AND c.sender_id=m.owner_id
        ) THEN 'chat' ELSE 'detached' END
      WHEN m.post_id IS NOT NULL THEN
        CASE WHEN p.author_id=m.owner_id AND p.status='active' THEN 'post'
             WHEN p.author_id=m.owner_id AND p.status='hidden' THEN 'hidden'
             WHEN p.status='deleted' AND EXISTS(
                SELECT 1 FROM tmi_ads.ad_creatives a WHERE a.media_id=m.id
             ) THEN 'hidden'
             WHEN p.status='deleted' THEN 'deleted' ELSE 'invalid' END
      WHEN m.kind='image' AND EXISTS(
        SELECT 1 FROM tmi.profiles a WHERE a.avatar_media_id=m.id AND a.user_id=m.owner_id
      ) THEN 'profile'
      WHEN m.kind='image' AND EXISTS(
        SELECT 1 FROM tmi_ads.ad_creatives a WHERE a.media_id=m.id
      ) THEN 'ad'
      ELSE 'detached'
    END AS state
FROM tmi.media_assets m LEFT JOIN tmi.posts p ON p.id=m.post_id
ORDER BY m.id;
