-- 채팅 답장 API 배포 전에 적용한다. 기존 메시지는 NULL(답장 아님)로 남고 내용과 공감은 바뀌지 않는다.
-- 이전 버전 앱은 이 컬럼을 모르는 채로 계속 쓸 수 있다. 다만 화남 공감이 저장된 대화는 읽지 못하므로
-- 화남 버튼은 이 SQL과 새 백엔드를 두 서버에 모두 배포한 뒤에 켠다.
USE `tmi`;

ALTER TABLE `chat_messages`
    ADD COLUMN IF NOT EXISTS `reply_to_id` BIGINT UNSIGNED NULL COMMENT '답장한 원본 메시지, 답장이 아니면 NULL',
    ADD KEY IF NOT EXISTS `idx_chat_messages_3` (`reply_to_id`);

ALTER TABLE `chat_messages`
    ADD CONSTRAINT `fk_chat_messages_reply_to_id` FOREIGN KEY IF NOT EXISTS (`reply_to_id`) REFERENCES `chat_messages` (`id`);

ALTER TABLE `chat_message_reactions`
    DROP CONSTRAINT IF EXISTS `ck_chat_message_reactions_reaction`,
    ADD CONSTRAINT `ck_chat_message_reactions_reaction` CHECK (`reaction` IN ('heart','like','laugh','wow','sad','angry'));
