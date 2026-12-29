-- 두 백엔드가 question을 읽을 수 있게 배포한 뒤 새 공감 버튼을 공개한다.
ALTER TABLE `tmi`.`chat_message_reactions`
    DROP CONSTRAINT IF EXISTS `ck_chat_message_reactions_reaction`,
    ADD CONSTRAINT `ck_chat_message_reactions_reaction`
        CHECK (`reaction` IN ('heart','like','laugh','wow','sad','angry','question'));
